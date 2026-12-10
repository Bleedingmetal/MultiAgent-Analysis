"""A saved configuration acting as one side of a multi-turn, tool-using conversation.

Both τ-bench generations drive the loop themselves (their environment executes the
tools, their simulator plays the customer). What they need from us is a function
"given the conversation so far and the tool schemas, what does the agent say or
call next?". `ConversationAgent.respond` is that function. What it does is read from
the configuration's nodes (as the pipeline engine does), not from the run's mode:

- one agent: it answers every turn
- a Router and 2+ agents: the router picks one specialist from the customer's opening
  message, and that specialist handles the conversation
- a Parallel Controller or Aggregator and 2+ agents: every agent proposes the next step
  each turn (the controller, if any, first gives each a focus); the aggregator picks the
  one that is carried out (no aggregator: the most common proposal)
- 2+ agents otherwise (prompt chain): earlier agents write private notes each turn; the
  last one speaks
- an Evaluator, with any of the above: before a message reaches the customer or a tool
  call changes the store, the evaluator works out the right next step itself, compares,
  and sends the proposal back with feedback until it agrees or its rounds run out.
  Read-only lookups go through unchecked.

Until 2026-12-10 parallel and evaluator setups ran here as their first agent alone (the
runner only knew routing and chains); app.batches labels those old runs single-agent.

Every model call is one `TraceStep` so the Runs page can show who spoke when, and
tool results are written back onto the step that requested them.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from typing import Any

from app.config import settings
from app.llm import default_model_for, default_provider, infer_provider
from app.llm_turn import TurnToolCall, chat_turn
from app.schemas import AgentConfiguration, ConfigurationNode, TraceStep
from app.spend_guard import RunMeter

AGENT_INSTRUCTION = (
    "You are a customer service agent that helps the user according to the <policy> "
    "provided below. In each turn you can either send a message to the user or make "
    "tool calls, not both. Follow the policy exactly; never invent order, product or "
    "user details: look them up with the tools."
)
NOTES_HEADING = "Notes from your colleagues on this conversation so far:"
NOTE_TASK = (
    "You do not talk to the customer. Write 2-4 short numbered notes for the agent who will: "
    "what the customer needs, what the policy requires, what to check or do next."
)
# Solve first, then compare: an evaluator shown only the proposal tends to agree with it
# (on FinQA it accepted 26 of 40 wrong answers on first look, with empty feedback).
REVIEW_SYSTEM = (
    "You review a customer-service agent's proposed next step before it is carried out. "
    "First, from the <policy> and the conversation alone, work out the correct next step "
    "yourself: which policy rule applies, what must be verified or confirmed with the customer "
    "first, and which action with which arguments, or what to tell the customer. Only then "
    "compare the proposal with yours. Accept if it does what the policy requires (wording may "
    "differ). Otherwise revise, naming the rule and the exact difference.\n"
    'Reply with ONLY JSON: {"own_step": "<what you would do>", "verdict": "accept" | "revise", '
    '"feedback": "<the specific fix, or empty>"}'
)
CONTROLLER_SYSTEM = (
    "You coordinate several customer-service agents who will each propose the next step of "
    "this conversation. From the customer's opening message, give each agent a focus that "
    "makes their proposals usefully different (for example policy checks vs order lookups).\n"
    'Reply with ONLY JSON: {"assignments": {"<agent id>": "<one-sentence focus>"}}'
)
AGGREGATOR_TASK = (
    "Several agents proposed the next step of this customer-service conversation. Choose the "
    "one that best follows the <policy>: verifications done before any change, the right "
    "action and arguments, nothing invented. Judge them against the policy, not by how many agree.\n"
    'Reply with ONLY JSON: {"choose": <proposal number>, "reason": "<one sentence>"}'
)
# Tools that only read: their calls skip review (they change nothing and cost a lookup)
READ_ONLY_PREFIXES = ("get_", "find_", "list_", "calculate", "think")
# Reviewers and aggregators see tool results whole, as the agent did: cut at 1,500
# characters, the evaluator rejected a correct price three times as "not in the tool
# result" (it was, past the cut). This only guards against a pathological result.
TOOL_RESULT_CHARS = 60_000


@dataclass
class TurnSpec:
    node: ConfigurationNode
    provider: str
    model: str
    temperature: float
    system_prompt: str
    role: str
    instructions: str


@dataclass
class Reply:
    text: str
    tool_calls: list[TurnToolCall]
    step: TraceStep


@dataclass
class Draft:
    """One agent's proposed next step, recorded but not yet carried out."""
    spec: TurnSpec
    text: str
    tool_calls: list[TurnToolCall]
    step: TraceStep

    def describe(self) -> str:
        if self.tool_calls:
            return "Call " + "; ".join(f"{c.name}({json.dumps(c.arguments, sort_keys=True)})" for c in self.tool_calls)
        return f"Tell the customer: {self.text}"

    def signature(self) -> str:
        if self.tool_calls:
            return json.dumps(sorted((c.name, json.dumps(c.arguments, sort_keys=True)) for c in self.tool_calls))
        return " ".join(self.text.lower().split())

    def needs_review(self) -> bool:
        """A message to the customer or a call that can change the store."""
        return not self.tool_calls or any(not c.name.startswith(READ_ONLY_PREFIXES) for c in self.tool_calls)


@dataclass
class Trace:
    steps: list[TraceStep] = field(default_factory=list)
    pending: dict[str, TraceStep] = field(default_factory=dict)

    def record(self, step: TraceStep) -> TraceStep:
        step.index = len(self.steps)
        self.steps.append(step)
        return step

    def tool_result(self, call_id: str, content: str, error: bool = False) -> None:
        step = self.pending.pop(call_id, None)
        if not step:
            return
        for call in step.tool_calls:
            if call.get("id") == call_id:
                call.update(result=content, error=error, executed=True)

    @property
    def cost_usd(self) -> float:
        return sum(s.cost_usd for s in self.steps)

    @property
    def prompt_tokens(self) -> int:
        return sum(s.prompt_tokens for s in self.steps)

    @property
    def completion_tokens(self) -> int:
        return sum(s.completion_tokens for s in self.steps)

    @property
    def llm_calls(self) -> int:
        return sum(s.llm_calls for s in self.steps)

    @property
    def models(self) -> list[str]:
        return list(dict.fromkeys(s.model for s in self.steps if s.model))


def spec_for(node: ConfigurationNode, override: str | None) -> TurnSpec:
    ms = node.modelSettings
    provider = (ms.provider if ms and ms.provider else default_provider()).strip().lower()
    model = (ms.model if ms and ms.model else "") or ""
    if not model or model.lower() in {"gpt", "claude", "gemini", "model"}:
        model = default_model_for(provider)
    if override:
        model, provider = override, infer_provider(override)
    ps = node.promptStep
    meta = node.metadata or {}
    role = (ps.role if ps and ps.role and ps.role != "custom" else meta.get("role") or node.name) or node.name
    instructions = "\n\n".join(
        x for x in [
            ps.objective if ps else "",
            ps.instructions if ps else "",
            "" if ps else str(meta.get("instructions") or ""),
        ] if x
    )
    return TurnSpec(
        node=node,
        provider=provider,
        model=model.strip(),
        temperature=float(ms.temperature) if ms and ms.temperature is not None else 0.0,
        system_prompt=(ms.systemPrompt or "").strip() if ms else "",
        role=str(role),
        instructions=instructions,
    )


class ConversationAgent:
    def __init__(self, config: AgentConfiguration, policy: str, *, mode: str, meter: RunMeter,
                 model_override: str | None = None, trace: Trace | None = None):
        self.config = config
        self.policy = policy
        self.mode = mode
        self.meter = meter
        self.trace = trace or Trace()
        agents = sorted((n for n in config.nodes if n.type == "model"), key=lambda n: n.order)
        if not agents:
            raise RuntimeError("Configuration has no agent nodes to run.")
        self.agents = [spec_for(n, model_override) for n in agents]
        # What runs comes from the nodes the configuration has, not from `mode`: the page
        # sends "pipeline" for parallel and evaluator setups, which used to run their
        # first agent alone here.
        def first(kind: str) -> TurnSpec | None:
            node = next((n for n in config.nodes if n.type == kind), None)
            return spec_for(node, model_override) if node else None

        several = len(self.agents) > 1
        router = first("router")
        self.router = router if router and several else None
        self.controller = first("parallel-controller") if several and not self.router else None
        self.aggregator = first("aggregator") if several and not self.router else None
        self.parallel = bool(self.controller or self.aggregator)
        self.chain = several and not self.router and not self.parallel
        self.evaluator = first("evaluator")
        rounds = (self.evaluator.node.metadata or {}).get("maxRounds") if self.evaluator else None
        self.max_rounds = int(rounds) if isinstance(rounds, (int, float)) and rounds >= 1 \
            else settings()["max_eval_rounds"]
        self.specialist: TurnSpec | None = None
        self.focus: dict[str, str] | None = None  # controller's assignment per agent id
        self.aggregations = 0  # aggregator calls so far: rotates the order proposals are shown in
        # Chain notes are refreshed when the customer says something new, not after
        # every tool result: that halves the chain's calls without changing what it knows.
        self.notes: str | None = None

    @property
    def temperature(self) -> float:
        return self.agents[0].temperature

    # -- one turn ----------------------------------------------------------------------

    def respond(self, wire: list[dict[str, Any]], tools: list[dict[str, Any]]) -> Reply:
        """`wire`: OpenAI-style messages so far (user / assistant / tool). Returns either
        text for the customer or tool calls for the environment, never both."""
        speaker = self.agents[0]
        notes = ""
        if self.router:
            if self.specialist is None:
                self.specialist = self._route(wire)
            speaker = self.specialist
        elif self.chain:
            if self.notes is None or (wire and wire[-1]["role"] == "user"):
                for spec in self.agents[:-1]:
                    notes = self._note(spec, wire, notes)
                self.notes = notes
            notes = self.notes
            speaker = self.agents[-1]
        # The notes change whenever the customer speaks, so they go after the conversation,
        # not into the system prompt: there they made every turn re-read the whole policy
        # and conversation at full price (a chain's speaker was about 50% cached, against
        # about 99% for a single agent).
        trailer = f"{NOTES_HEADING}\n{notes}" if notes else None
        if self.parallel:
            if self.controller and self.focus is None:
                self.focus = self._assign(wire)
            draft = self._pick([self._draft(a, wire, tools, None) for a in self.agents], wire)
        else:
            draft = self._draft(speaker, wire, tools, trailer)
        if self.evaluator:
            draft = self._review(draft, wire, tools, trailer)
        # Only the step that is carried out waits for tool results
        for c in draft.tool_calls:
            self.trace.pending[c.id] = draft.step
        text = "" if draft.tool_calls else (draft.text or "I'm sorry, could you say that again?")
        return Reply(text=text, tool_calls=draft.tool_calls, step=draft.step)

    # -- the steps of a turn -----------------------------------------------------------------

    def _draft(self, spec: TurnSpec, wire: list[dict[str, Any]], tools: list[dict[str, Any]],
               trailer: str | None) -> Draft:
        """One agent's proposed next step, recorded on the trace (not carried out)."""
        focus = (self.focus or {}).get(spec.node.id)
        system = self._system(spec, f"Your focus in this conversation: {focus}" if focus else "")
        t0 = time.perf_counter()
        self.meter.before_call()
        result = chat_turn(provider=spec.provider, model=spec.model, system=system,
                           messages=wire, tools=tools, temperature=spec.temperature, trailer=trailer)
        self.meter.add_cost(result.cost_usd)
        calls = result.tool_calls
        last_user = wire[-1].get("content") if wire and wire[-1]["role"] == "user" else ""
        step = self.trace.record(TraceStep(
            index=0, node_id=spec.node.id, node_name=spec.node.name, node_type="model", kind="agent",
            provider=spec.provider, model=spec.model, system_prompt=system,
            user_prompt="\n\n".join(x for x in [last_user, trailer] if x) or None,
            output="" if calls else (result.text or ""),
            tool_calls=[{"id": c.id, "name": c.name, "arguments": c.arguments, "result": None} for c in calls],
            llm_calls=1, prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
            cached_tokens=result.cache_read_tokens,
            cost_usd=round(result.cost_usd, 6), latency_sec=round(time.perf_counter() - t0, 3),
        ))
        return Draft(spec=spec, text="" if calls else (result.text or ""), tool_calls=calls, step=step)

    def _pick(self, drafts: list[Draft], wire: list[dict[str, Any]]) -> Draft:
        """Parallel: the aggregator chooses which proposal is carried out (no aggregator:
        the most common proposal, ties to the first agent)."""
        counts: dict[str, int] = {}
        for d in drafts:
            counts[d.signature()] = counts.get(d.signature(), 0) + 1
        chosen = max(drafts, key=lambda d: counts[d.signature()])  # max keeps the first on ties
        reason = f"{counts[chosen.signature()]} of {len(drafts)} agents proposed this"
        if self.aggregator and len(counts) > 1:
            # Rotate which agent's proposal is listed first, turn by turn: an LLM judge
            # leans toward the first option (on a τ check it chose proposal 1 in 18 of 23
            # turns, always the same agent), so position must not line up with an agent.
            # Proposals are shown unnamed for the same reason.
            shift = self.aggregations % len(drafts)
            self.aggregations += 1
            shown = drafts[shift:] + drafts[:shift]
            proposals = "\n".join(f"{i}. {d.describe()}" for i, d in enumerate(shown, 1))
            data, agg_step = self._ask(
                self.aggregator, "aggregator", self._system(self.aggregator, AGGREGATOR_TASK),
                f"{self._transcript(wire)}\n\nProposals for the next step:\n{proposals}",
                decision_extra={"proposals": [f"{d.spec.node.name}: {d.describe()}" for d in shown]},
            )
            try:
                pick = int(data.get("choose"))
                if 1 <= pick <= len(shown):
                    chosen, reason = shown[pick - 1], str(data.get("reason") or "")
            except (TypeError, ValueError):
                reason += " (the aggregator's choice could not be read)"
            agg_step.decision.update({"chosen": chosen.spec.node.name, "reason": reason,
                                      "position": shown.index(chosen) + 1})
        for d in drafts:
            d.step.decision = {"proposal": True, "chosen": d is chosen,
                               **({"reason": reason} if d is chosen else {})}
        return chosen

    def _review(self, draft: Draft, wire: list[dict[str, Any]], tools: list[dict[str, Any]],
                trailer: str | None) -> Draft:
        """Evaluator: check a step that reaches the customer or changes the store; send it
        back with feedback until the evaluator agrees or its rounds run out."""
        if not draft.needs_review():
            return draft
        assert self.evaluator is not None
        system = self._system(self.evaluator, REVIEW_SYSTEM)
        for r in range(1, self.max_rounds + 1):
            data, step = self._ask(
                self.evaluator, "evaluator", system,
                f"{self._transcript(wire)}\n\nProposed next step from {draft.spec.node.name}:\n{draft.describe()}",
                round_=r, decision_extra={"candidate_from": draft.spec.node.name},
            )
            verdict = "accept" if str(data.get("verdict", "")).lower() == "accept" else "revise"
            feedback = str(data.get("feedback") or "")
            step.decision.update({"verdict": verdict, "feedback": feedback,
                                  "own_step": str(data.get("own_step") or ""), "parsed": bool(data)})
            if verdict == "accept":
                return draft
            if r == self.max_rounds:
                step.decision["note"] = "max rounds reached; keeping last proposal"
                return draft
            draft.step.decision = {**(draft.step.decision or {}), "sent_back": True}
            fix = (f"A reviewer checked your proposed next step against the policy and asked for a change.\n"
                   f"Your proposal: {draft.describe()}\nReviewer: {feedback or 'it does not follow the policy.'}\n"
                   "Give the corrected next step.")
            draft = self._draft(draft.spec, wire, tools, "\n\n".join(x for x in [trailer, fix] if x))
            draft.step.round = r + 1
        return draft

    def _assign(self, wire: list[dict[str, Any]]) -> dict[str, str]:
        """Parallel controller: a focus for each agent, once, from the opening message."""
        assert self.controller is not None
        opening = next((m.get("content") for m in wire if m["role"] == "user" and m.get("content")), "")
        roster = "\n".join(f'- id: "{a.node.id}" | role: {a.role}' for a in self.agents)
        data, step = self._ask(self.controller, "controller", CONTROLLER_SYSTEM,
                               f"Customer's opening message:\n{opening}\n\nAgents:\n{roster}")
        raw = data.get("assignments") if isinstance(data.get("assignments"), dict) else {}
        ids = {a.node.id for a in self.agents}
        focus = {k: str(v) for k, v in raw.items() if k in ids and v}
        step.decision.update({"assignments": focus})
        return focus

    def _ask(self, spec: TurnSpec, kind: str, system: str, user: str, *, round_: int = 1,
             decision_extra: dict[str, Any] | None = None) -> tuple[dict[str, Any], TraceStep]:
        """One JSON-answering call by a control node, recorded on the trace."""
        t0 = time.perf_counter()
        self.meter.before_call()
        result = chat_turn(provider=spec.provider, model=spec.model, system=system,
                           messages=[{"role": "user", "content": user}], temperature=0.0,
                           cache_last=False)  # the transcript differs every time
        self.meter.add_cost(result.cost_usd)
        data = _json_object(result.text)
        step = self.trace.record(TraceStep(
            index=0, node_id=spec.node.id, node_name=spec.node.name, node_type=spec.node.type, kind=kind,
            round=round_, provider=spec.provider, model=spec.model, system_prompt=system, user_prompt=user,
            output=result.text, decision=dict(decision_extra or {}),
            llm_calls=1, prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
            cached_tokens=result.cache_read_tokens,
            cost_usd=round(result.cost_usd, 6), latency_sec=round(time.perf_counter() - t0, 3),
        ))
        return data, step

    @staticmethod
    def _transcript(wire: list[dict[str, Any]]) -> str:
        """The whole conversation as text (a reviewer needs the earlier verifications too)."""
        lines = []
        for m in wire:
            if m["role"] == "tool":
                lines.append(f"tool result: {(m.get('content') or '')[:TOOL_RESULT_CHARS]}")
            elif m.get("tool_calls"):
                calls = "; ".join(f"{c['name']}({json.dumps(c.get('arguments'), sort_keys=True)})"
                                  for c in m["tool_calls"])
                lines.append(f"agent called: {calls}")
            else:
                lines.append(f"{'customer' if m['role'] == 'user' else 'agent'}: {m.get('content') or ''}")
        return "Conversation so far:\n" + "\n".join(lines)

    def tool_result(self, call_id: str, content: str, error: bool = False) -> None:
        self.trace.tool_result(call_id, content, error)

    # -- helpers -----------------------------------------------------------------------

    def _system(self, spec: TurnSpec, extra: str = "") -> str:
        parts = [spec.system_prompt or AGENT_INSTRUCTION]
        if spec.instructions:
            parts.append(f"Your role: {spec.role}\n{spec.instructions}")
        if extra:
            parts.append(extra)
        parts.append(f"<policy>\n{self.policy}\n</policy>")
        return "\n\n".join(parts)

    def _route(self, wire: list[dict[str, Any]]) -> TurnSpec:
        assert self.router is not None
        options = "\n".join(
            f'- id: "{a.node.id}" | role: {a.role}' + (f" | {a.instructions[:200]}" if a.instructions else "")
            for a in self.agents
        )
        opening = next((m.get("content") for m in wire if m["role"] == "user" and m.get("content")), "")
        t0 = time.perf_counter()
        self.meter.before_call()
        result = chat_turn(
            provider=self.router.provider, model=self.router.model,
            system=("You route a customer-service conversation to the single best-suited specialist. "
                    'Reply with ONLY JSON: {"route": "<agent id>", "reason": "<one sentence>"}'),
            messages=[{"role": "user", "content": f"Customer's opening message:\n{opening}\n\nSpecialists:\n{options}"}],
            temperature=0.0,
        )
        self.meter.add_cost(result.cost_usd)
        choice, reason = None, ""
        try:
            data = json.loads(result.text[result.text.find("{"): result.text.rfind("}") + 1])
            choice = str(data.get("route", "")).strip()
            reason = str(data.get("reason", ""))
        except Exception:
            pass
        chosen = next((a for a in self.agents if choice in {a.node.id, a.node.name}), self.agents[0])
        self.trace.record(TraceStep(
            index=0, node_id=self.router.node.id, node_name=self.router.node.name, node_type="router", kind="router",
            provider=self.router.provider, model=self.router.model, output=result.text,
            decision={"route": chosen.node.id, "route_name": chosen.node.name, "reason": reason,
                      "fallback": choice not in {chosen.node.id, chosen.node.name}},
            llm_calls=1, prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
            cached_tokens=result.cache_read_tokens,
            cost_usd=round(result.cost_usd, 6), latency_sec=round(time.perf_counter() - t0, 3),
        ))
        return chosen

    def _note(self, spec: TurnSpec, wire: list[dict[str, Any]], earlier: str) -> str:
        transcript = "\n".join(
            f"{m['role']}: {m.get('content') or json.dumps(m.get('tool_calls'))}" for m in wire[-12:]
        )
        system = self._system(spec, NOTE_TASK)
        user = f"Conversation so far:\n{transcript}\n\n" + (f"Earlier notes:\n{earlier}\n" if earlier else "")
        t0 = time.perf_counter()
        self.meter.before_call()
        result = chat_turn(
            provider=spec.provider, model=spec.model, system=system,
            messages=[{"role": "user", "content": user}],
            temperature=spec.temperature,
            # The transcript differs every time: only the system prompt (policy) is reused
            cache_last=False,
        )
        self.meter.add_cost(result.cost_usd)
        self.trace.record(TraceStep(
            index=0, node_id=spec.node.id, node_name=spec.node.name, node_type="model", kind="agent",
            provider=spec.provider, model=spec.model, system_prompt=system, user_prompt=user,
            output=result.text, decision={"private_notes": True},
            llm_calls=1, prompt_tokens=result.prompt_tokens, completion_tokens=result.completion_tokens,
            cached_tokens=result.cache_read_tokens,
            cost_usd=round(result.cost_usd, 6), latency_sec=round(time.perf_counter() - t0, 3),
        ))
        return (earlier + "\n" if earlier else "") + f"[{spec.role}]\n{result.text}"


def _json_object(text: str) -> dict[str, Any]:
    """The JSON object in a control node's reply ({} if there is none)."""
    try:
        data = json.loads(text[text.find("{"): text.rfind("}") + 1])
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


# ---- shared helpers for both adapters ------------------------------------------------

def db_changes(before: Any, after: Any) -> list[dict[str, Any]]:
    """Readable list of what a conversation changed in a JSON-like database."""
    from deepdiff import DeepDiff, extract

    diff = DeepDiff(before, after, ignore_order=True)
    changes: list[dict[str, Any]] = []
    for kind in ("values_changed", "type_changes"):
        for path, change in (diff.get(kind) or {}).items():
            changes.append({"path": _path(path), "change": "changed",
                            "from": _short(change.get("old_value")), "to": _short(change.get("new_value"))})
    for kind, label, source in (("dictionary_item_added", "added", after), ("iterable_item_added", "added", after),
                                ("dictionary_item_removed", "removed", before),
                                ("iterable_item_removed", "removed", before)):
        items = diff.get(kind) or {}
        for path in (items.keys() if isinstance(items, dict) else items):
            if isinstance(items, dict):
                value = items[path]
            else:
                try:
                    value = extract(source, str(path))
                except Exception:
                    value = None
            changes.append({"path": _path(str(path)), "change": label, "value": _short(value)})
    return changes[:200]


def _path(path: str) -> str:
    out = path.replace("root", "", 1)
    for a, b in (("']['", "."), ("['", ""), ("']", ""), ("][", "."), ("[", "."), ("]", "")):
        out = out.replace(a, b)
    return out.lstrip(".")


def _short(value: Any) -> Any:
    text = json.dumps(value, default=str)
    return value if len(text) <= 300 else text[:300] + "…"


def describe_outcome(success: bool, reward: float, basis: str, turns: int, tool_calls: int, ended: str) -> str:
    return (
        f"{'Task completed' if success else 'Task not completed'} per the official evaluator "
        f"(reward {reward:.0%}, {basis}). {turns} agent turns, {tool_calls} tool calls; ended on {ended}."
    )
