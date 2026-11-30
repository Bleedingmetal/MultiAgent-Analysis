"""FAB speed-ups: filed SEC documents are cached on disk, and in a chain only the first
stage researches (later stages work from its notes and the documents it saved)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from app.benchmarks import fab_tools
from app.datasets.registry import Task
from app.llm import LLMResult
from app.runners import pipeline
from app.schemas import TraceStep
from app.spend_guard import RunMeter
from tests.test_pipeline import TEMPLATES

FILING = "https://www.sec.gov/Archives/edgar/data/1590364/000159036425000041/ftai-20250930.htm"
FAB_TASK = Task(id="fab21-001", benchmark_id="fab", question="What was FTAI's debt?",
                expected_answer=None, context="", metadata={"rubric": []})
FULL = {"edgar_search", "parse_html_page", "retrieve_information", "calculator"}


class PageCacheTests(unittest.TestCase):
    def setUp(self) -> None:
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        patch = mock.patch.object(fab_tools, "PAGE_CACHE_DIR", Path(self.dir.name))
        patch.start()
        self.addCleanup(patch.stop)
        self.get = mock.patch.object(fab_tools, "_get", return_value=b"<p>Total debt 3,446,733</p>").start()
        self.addCleanup(mock.patch.stopall)

    def test_a_filing_is_downloaded_once(self) -> None:
        first = fab_tools.page_text(FILING)
        second = fab_tools.FabToolbox().parse_html_page(FILING, "ftai")
        self.assertIn("3,446,733", first)
        self.assertIn("3,446,733", second)
        self.assertEqual(self.get.call_count, 1)

    def test_pages_that_can_change_are_always_fetched(self) -> None:
        for url in ("https://www.sec.gov/cgi-bin/browse-edgar?CIK=FTAI", "https://example.com/ir"):
            fab_tools.page_text(url)
            fab_tools.page_text(url)
        self.assertEqual(self.get.call_count, 4)
        self.assertEqual(list(Path(self.dir.name).iterdir()), [])


class ChainResearchTests(unittest.TestCase):
    def run_config(self, name: str) -> tuple[list[set[str]], list[str], list[TraceStep]]:
        offered: list[set[str]] = []
        users: list[str] = []

        def fake(*, tools=None, user="", before_call=None, **_):
            offered.append({t.name for t in tools or []})
            users.append(user)
            return LLMResult(text=f"notes {len(offered)}\nFinal answer: 1", prompt_tokens=100,
                             completion_tokens=20, cost_usd=0.001)

        with mock.patch.object(pipeline, "complete", side_effect=fake), \
             mock.patch.object(pipeline, "require_provider"), \
             mock.patch.object(fab_tools, "available_tools", return_value=sorted(FULL)):
            run = pipeline.PipelineRun(TEMPLATES[name], FAB_TASK, meter=RunMeter())
            run.run()
        return offered, users, run.steps

    def test_only_the_first_stage_researches(self) -> None:
        offered, users, steps = self.run_config("prompt-chaining")
        self.assertEqual(offered[0], FULL)
        self.assertEqual(offered[1:], [set(pipeline.FAB_NOTES_TOOLS)] * 2)
        self.assertIn("cannot open filings", users[0])
        self.assertIn("The research is done", users[1])
        self.assertIn("notes 1", users[1])  # the first stage's notes are passed on
        self.assertEqual([s.tool_scope for s in steps], [None, pipeline.NOTES_SCOPE, pipeline.NOTES_SCOPE])

    def test_a_single_agent_keeps_every_tool(self) -> None:
        offered, users, steps = self.run_config("single-agent")
        self.assertEqual(offered, [FULL])
        self.assertNotIn("cannot open filings", users[0])
        self.assertEqual([s.tool_scope for s in steps], [None])


class SetupKeyTests(unittest.TestCase):
    def test_notes_only_stages_make_a_new_setup(self) -> None:
        from app import metrics
        from tests.test_metrics import finqa_run

        old = finqa_run("t", "1", True)
        step = TraceStep(index=0, node_id="a", node_name="a", node_type="model", kind="agent", system_prompt="s")
        before = old.model_copy(update={"steps": [step, step]})
        after = old.model_copy(update={"steps": [step, step.model_copy(update={"tool_scope": "notes-only"})]})
        self.assertNotEqual(metrics.condition_key(before), metrics.condition_key(after))
        # Runs without the marker keep the key they had before it existed
        self.assertEqual(metrics.condition_key(before)[-1], metrics._digest("s"))

    def test_the_filing_read_allowance_is_part_of_the_setup(self) -> None:
        from app import metrics
        from tests.test_metrics import finqa_run

        step = TraceStep(index=0, node_id="a", node_name="a", node_type="model", kind="agent", system_prompt="s")
        base = finqa_run("t", "1", True).model_copy(update={"steps": [step], "benchmark_id": "fab"})
        old = base.model_copy(update={"evaluation": {"partial_credit": 1.0}})
        small = base.model_copy(update={"evaluation": {"partial_credit": 1.0, "retrieval_chars": 100_000}})
        large = base.model_copy(update={"evaluation": {"partial_credit": 1.0, "retrieval_chars": 280_000}})
        keys = {metrics.condition_key(r) for r in (old, small, large)}
        self.assertEqual(len(keys), 3)
        self.assertEqual(metrics.condition_key(old)[-1], metrics._digest("s"))


class RelevantSliceTests(unittest.TestCase):
    def test_rare_words_decide_which_passages_are_read(self) -> None:
        filler = "Total revenue in millions for the year. " * 100  # ~4K: one passage
        target = ("Goodwill impairment of $412 million was recorded for WLFC in 2024. " * 60)[:4_000]
        doc = filler * 10 + target + filler * 10
        # "total", "revenue", "millions" appear in every filler passage; "goodwill" only in one
        cut = fab_tools._relevant_slice(doc, "From {{wlfc}}, what was total goodwill impairment in 2024?", 8_000)
        self.assertIn("Goodwill impairment of $412 million", cut)
        self.assertLessEqual(len(cut), 8_000 + 20)

    def test_short_documents_are_sent_whole(self) -> None:
        self.assertEqual(fab_tools._relevant_slice("short doc", "anything", 8_000), "short doc")


class CutOffAnswerTests(unittest.TestCase):
    """FAB answers that ended mid-sentence: the step limit and the output limit."""

    def loop(self, replies, max_tool_steps):
        from types import SimpleNamespace
        from app import llm
        from app.llm import ToolSpec

        sent = []
        replies = iter(replies)

        def create(**kw):
            sent.append(json_copy(kw["messages"]))
            return next(replies)

        client = SimpleNamespace(messages=SimpleNamespace(create=create))
        with mock.patch.object(llm, "_anthropic_client", return_value=client):
            out = llm._anthropic_turn("claude-haiku-5-5", "sys", "q", 0.0, 1000,
                                      [ToolSpec(name="calculator", description="c", parameters={"type": "object"})],
                                      lambda n, a: "42", max_tool_steps, None)
        return out, sent

    @staticmethod
    def reply(stop, *, tool=False, text=""):
        from types import SimpleNamespace

        usage = SimpleNamespace(input_tokens=10, cache_read_input_tokens=0, cache_creation_input_tokens=0, output_tokens=5)
        content = [SimpleNamespace(type="text", text=text)] if text else []
        if tool:
            content.append(SimpleNamespace(type="tool_use", id="t1", name="calculator", input={"expression": "6*7"}))
        return SimpleNamespace(stop_reason=stop, usage=usage, content=content)

    def test_the_last_round_is_told_to_answer_now(self):
        out, sent = self.loop([self.reply("tool_use", tool=True), self.reply("tool_use", tool=True),
                               self.reply("end_turn", text="Final answer: 42")], max_tool_steps=2)
        self.assertEqual(out.text, "Final answer: 42")
        last_user = sent[-1][-1]["content"]
        self.assertEqual(last_user[-1]["text"], llm_module().FINAL_ROUND_NOTE)
        # Earlier rounds carry no such note
        self.assertFalse(any(b.get("type") == "text" for b in sent[1][-1]["content"]))

    def test_an_answer_stopped_by_the_output_limit_is_flagged(self):
        out, _ = self.loop([self.reply("max_tokens", text="The FY2024 and F")], max_tool_steps=4)
        self.assertTrue(out.cut_off)
        out, _ = self.loop([self.reply("end_turn", text="Final answer: 1")], max_tool_steps=4)
        self.assertFalse(out.cut_off)

    def test_fab_calls_get_the_larger_output_allowance(self):
        seen = []

        def fake(*, max_tokens=None, before_call=None, **_):
            seen.append(max_tokens)
            return LLMResult(text="Final answer: 1", prompt_tokens=10, completion_tokens=5, cost_usd=0.001)

        with mock.patch.object(pipeline, "complete", side_effect=fake), \
             mock.patch.object(pipeline, "require_provider"), \
             mock.patch.object(fab_tools, "available_tools", return_value=sorted(FULL)):
            pipeline.PipelineRun(TEMPLATES["single-agent"], FAB_TASK, meter=RunMeter()).run()
        from app.config import settings

        self.assertEqual(seen, [settings()["fab_max_output_tokens"]])

    def test_the_output_allowance_is_part_of_the_setup(self):
        from app import lab

        self.assertEqual(lab._fab_harness({"retrieval_chars": 100_000}), {"retrieval_chars": 100_000})
        self.assertEqual(lab._fab_harness({"retrieval_chars": 100_000, "max_output_tokens": 16_000}),
                         {"retrieval_chars": 100_000, "max_output_tokens": 16_000})
        self.assertEqual(lab._fab_harness(None), {})


def json_copy(value):
    import copy

    return copy.deepcopy(value)


def llm_module():
    from app import llm

    return llm


class CachingTests(unittest.TestCase):
    """Anthropic calls: one-shot prompts are not marked, tool loops cache their history."""

    def run_turn(self, tools):
        from types import SimpleNamespace
        from app import llm

        sent = []
        usage = SimpleNamespace(input_tokens=10, cache_read_input_tokens=0, cache_creation_input_tokens=0, output_tokens=5)
        reply = SimpleNamespace(stop_reason="end_turn", usage=usage,
                                content=[SimpleNamespace(type="text", text="Final answer: 1")])
        client = SimpleNamespace(messages=SimpleNamespace(create=lambda **kw: sent.append(kw) or reply))
        with mock.patch.object(llm, "_anthropic_client", return_value=client):
            llm._anthropic_turn("claude-haiku-5-5", "sys", "the question", 0.0, 1000, tools,
                                (lambda n, a: "") if tools else None, 4, None)
        return sent[0]

    def test_one_shot_prompt_is_not_marked(self) -> None:
        kw = self.run_turn([])
        self.assertNotIn("cache_control", kw["messages"][0]["content"][0])
        self.assertNotIn("cache_control", kw)
        self.assertIn("cache_control", kw["system"][0])

    def test_tool_loop_caches_its_history(self) -> None:
        from app.llm import ToolSpec

        kw = self.run_turn([ToolSpec(name="calculator", description="c", parameters={"type": "object"})])
        self.assertIn("cache_control", kw["messages"][0]["content"][0])
        self.assertEqual(kw["cache_control"], {"type": "ephemeral"})
        # system, tools, task prompt and the automatic one: the API allows at most 4
        explicit = sum("cache_control" in b for b in kw["system"] + kw["tools"] + kw["messages"][0]["content"])
        self.assertEqual(explicit + 1, 4)


if __name__ == "__main__":
    unittest.main()
