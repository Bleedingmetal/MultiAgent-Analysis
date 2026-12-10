# 7. Software Design

Design of the Agent Evaluation app (WPI MQP × MassMutual), drawn from the code as of 2026-12-03.

Every figure is in `docs/design/` as SVG (vector, for print) and PNG (2× resolution, for Word or
Google Docs). Under each figure are two or three paragraphs written to go straight under it in the
report. The Mermaid source of each UML and ER diagram is kept here too; paste it into
[mermaid.live](https://mermaid.live) to edit and re-export.

## What the template asks for, and what applies to us

The section 7 template is written for every kind of project. This is what each item means for this app.

| Template item | Applies? | What we include |
| --- | --- | --- |
| a. High-level architecture | Yes | Figure 1, C4 container view |
| b. Context diagram | Yes | Figure 2, C4 system context |
| c.i Class diagram (own classes only) | Yes | Figure 3 (data model) and Figure 4 (execution engine). Libraries (FastAPI, React, the τ-bench packages) appear only where our classes extend them |
| c.ii UML diagrams as appropriate | Yes, five | Figure 5, activity diagram: how any agent architecture runs. Figures 6–8, one sequence diagram per kind of benchmark. Figure 9, state machine of an end-to-end run |
| c.iii ER diagram for databases | Partly | There is no database server, but runs are structured records in JSON files, so Figure 10 is the logical data model |
| c.iv Design patterns | Yes | Table, no figure |
| d. Software security design | Yes, short | API keys, spending limits, benchmark integrity, local-only access |
| e. UI design and mockups | Yes | The UI is built, so screenshots of the running app replace mockups |

**One diagram per dataset or per architecture?** Per kind of benchmark for the sequence diagrams,
and one diagram for all architectures. In the code, the benchmark decides *which code runs*: the
dispatcher sends FinQA, FAB and the τ-benchmarks down different paths, with different tools,
graders and turn structures. The architecture (single agent, chain, router, orchestrator and
workers, evaluator, vote) is *data*: a configuration of layers and nodes that one engine
interprets. Drawing a UML diagram per architecture would draw the same code five times with
different inputs, so the architectures are abstracted into one activity diagram (Figure 5) whose
branches are the architecture types. τ-bench and τ²-bench share one sequence diagram because they
run the same conversation loop; only the package underneath differs.

---

## a. High-level architecture

![High-level architecture](design/architecture.svg)

**Figure 1.** Container view (C4 level 2). Blue-outlined boxes are deployable containers; white
boxes are components inside them; dashed boxes are external systems.

The app has two containers, a web UI and an API server, which talk over REST and JSON. The web UI
(Next.js 15, React, TypeScript, Tailwind CSS) holds the pages a team member works in: the Overview
and Lab for reading results, the Benchmarks page, the configuration builder where agent setups are
designed, and the run history with full traces. Configurations live in the browser and are sent to
the server as a snapshot with every run, so a result always records exactly what produced it.

The API server (Python 3.12, FastAPI) is layered. The control layer validates requests, enforces
the spending limits and runs end-to-end evaluations on a worker pool. The execution layer picks the
runner for the benchmark and interprets the configuration. The benchmark adapters wrap each
dataset's questions, tools and grader, using the official τ-bench packages where they exist. All
model calls go through one model gateway that hides the differences between Anthropic, OpenAI and
Google, counts tokens and cost, and checks the budget before every call. The analysis components
only read stored runs and never call a model.

There is no database server. Runs are JSON files in `shared-runs/`, one folder per team member,
and that folder is committed to the team's GitHub repository. Pulling the repository is how
everyone sees everyone else's runs, tagged with who ran them.

---

## b. Context diagram

![System context](design/context.svg)

**Figure 2.** System context (C4 level 1). The system is one box; arrows are its interactions with
user roles and external systems.

Three kinds of people use the app through a browser: team members who design and run agent
setups, the sponsor's reviewers who read the comparisons, and readers of the final report. The app
calls the LLM providers (Anthropic, OpenAI, Google) with the team's own API keys, which stay on
the server.

For the FAB benchmark the agents search and read SEC EDGAR filings, and can use Tavily search and
Tiingo prices when keys are set. The τ-bench packages run inside the server process: they hold the
simulated store, play the customer (itself an LLM) and grade each conversation. Benchmark data and
the packages are downloaded from GitHub during setup, and run results are shared between team
members through the GitHub repository.

---

## c. Models

### c.i Class diagram: data model

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#ffffff", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "secondaryColor": "#eef2f8", "tertiaryColor": "#f5f8fd"}}}%%
classDiagram
    direction LR
    class AgentConfiguration {
        +id: str
        +name: str
        +architecture: str
        +layers: dict[0..*]
        +edges: dict[0..*]
    }
    class ConfigurationNode {
        +id: str
        +name: str
        +type: str
        +layerId: str
        +order: int
    }
    class ModelSettings {
        +provider: str
        +model: str
        +temperature: float
        +maxTokens: int
        +systemPrompt: str
    }
    class PromptStepSettings {
        +role: str
        +instructions: str
        +outputFormat: str
        +routeId: str
    }
    class Task {
        +id: str
        +benchmark_id: str
        +question: str
        +expected_answer: str
        +metadata: dict
    }
    class BatchRun {
        +id: str
        +benchmark_id: str
        +size: int
        +passes: int
        +budget_usd: float
        +status: BatchStatus
        +stop_reason: str
        +ran_by: str
        +machine: str
        +deleted_at: str
    }
    class BatchSummary {
        +done: int
        +pass_rate: float
        +pass_all_rate: float
        +mean_score: float
        +cost_usd: float
        +projected_cost_usd: float
    }
    class BatchItem {
        +index: int
        +task_id: str
        +status: str
    }
    class BatchAttempt {
        +pass_index: int
        +status: str
        +run_id: str
        +score: float
        +cost_usd: float
        +error: str
    }
    class RunResult {
        +id: str
        +task_id: str
        +model: str
        +answer: str
        +success: bool
        +score: float
        +cost_usd: float
        +latency_sec: float
        +evaluation: dict
        +ran_by: str
        +deleted_at: str
    }
    class TraceStep {
        +index: int
        +node_id: str
        +kind: str
        +model: str
        +output: str
        +tool_calls: dict[0..*]
        +prompt_tokens: int
        +cost_usd: float
    }
    class DeletionMark {
        +run_id: str
        +deleted_at: str
        +deleted_by: str
    }
    class BatchStatus {
        <<enumeration>>
        running
        paused
        completed
        stopped
        cancelled
        interrupted
        failed
    }

    AgentConfiguration "1" *-- "1..*" ConfigurationNode : nodes
    ConfigurationNode "1" *-- "0..1" ModelSettings : modelSettings
    ConfigurationNode "1" *-- "0..1" PromptStepSettings : promptStep
    BatchRun "1" *-- "1" AgentConfiguration : configuration snapshot
    BatchRun "1" *-- "1" BatchSummary : summary
    BatchRun "1" *-- "1..*" BatchItem : items
    BatchItem "1" *-- "0..*" BatchAttempt : attempts
    BatchItem "0..*" --> "1" Task : task_id
    BatchAttempt "0..1" --> "0..1" RunResult : run_id
    RunResult "1" *-- "1" AgentConfiguration : configuration snapshot
    RunResult "1" *-- "0..*" TraceStep : steps
    DeletionMark "0..1" --> "1" RunResult : run_id
    BatchRun ..> BatchStatus
```

**Figure 3.** UML class diagram of the data the app stores and exchanges (`backend/app/schemas.py`).

An **agent configuration** is the design being tested: a set of nodes (agents, routers,
controllers, evaluators, aggregators), each with its own model settings and role prompt, arranged
in layers. An **end-to-end run** (`BatchRun`) evaluates one configuration on a fixed sample of a
benchmark's questions, optionally several times (passes). It holds one item per question, each item
holds one attempt per pass, and each attempt points to the **run result** for that answer: the
answer itself, whether it was right, its score, cost and time, and the full trace of every model and
tool call that produced it.

Two design decisions are visible in the diagram. First, both the end-to-end run and each result
keep their own copy of the configuration (composition, filled diamond), so editing a
configuration later never changes what an old result says it ran with. Second, results are tagged
with who ran them and on which machine (`ran_by`, `machine`), and deleting a run only adds a
**deletion mark**; the run itself is kept and can be restored.

**Notation.** Attributes are `+name: type`, with `[0..*]` for collections. A filled diamond is
composition (the part is stored inside the whole); a plain arrow is a reference by id, read along
its role name; the dashed arrow is a dependency on the enumeration.

### c.i Class diagram: execution engine

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#ffffff", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "secondaryColor": "#eef2f8", "tertiaryColor": "#f5f8fd"}}}%%
classDiagram
    direction TB
    class Dispatch {
        <<utility>>
        +preflight(config, mode) void
        +execute(config, task, mode, meter) RunResult
    }
    class PipelineRun {
        -config: AgentConfiguration
        -task: Task
        +run() Output
        +run_agents_layer(index, inputs) Output[0..*]
        +run_router(node, agents, inputs) ConfigurationNode
        +run_controller(node, agents, inputs) dict
        +run_producer(node, inputs) Output
        +run_evaluator(node, candidate) Output
        +vote(outputs) Output
    }
    class Output {
        +node: ConfigurationNode
        +text: str
        +round: int
    }
    class FabToolbox {
        +names: str[1..*]
        +execute(name, args) str
        +retrieve(prompt, ranges) str
    }
    class Grading {
        <<utility>>
        +score_task_output(task, answer) ScoredOutput
        +grade_fab(question, answer, rubric) dict
    }
    class HalfDuplexAgent {
        <<external>>
        +generate_next_message(message, state)
    }
    class ConfigAgent {
        +generate_next_message(message, state) AssistantMessage
    }
    class ConversationAgent {
        -agents: TurnSpec[1..*]
        -router: TurnSpec
        +respond(messages, tools) Reply
        +tool_result(call_id, content) void
    }
    class LLM {
        <<utility>>
        +complete(provider, model, system, user, tools) LLMResult
        +chat_turn(provider, model, system, messages, tools) TurnResult
    }
    class OpenAIResponses {
        <<utility>>
        +tool_loop(model, system, user, tools) LLMResult
        +chat_turn(model, system, messages, tools) TurnResult
    }
    class LLMResult {
        +text: str
        +prompt_tokens: int
        +completion_tokens: int
        +cost_usd: float
        +cut_off: bool
    }
    class RunMeter {
        +cost_usd: float
        +llm_calls: int
        +max_cost_usd: float
        +before_call() void
        +add_cost(usd) void
    }
    class SpendGuard {
        <<utility>>
        +begin_run() void
        +record_spend(cost_usd) void
        +status() dict
    }

    Dispatch ..> PipelineRun : «create» FinQA, FAB
    Dispatch ..> ConfigAgent : «create» τ, τ²
    PipelineRun ..> Output : «create»
    PipelineRun "1" *-- "0..1" FabToolbox : fab
    PipelineRun ..> Grading
    ConfigAgent --|> HalfDuplexAgent
    ConfigAgent "1" --> "1" ConversationAgent : agent
    PipelineRun ..> LLM
    ConversationAgent ..> LLM
    FabToolbox ..> LLM : reads filings
    LLM ..> OpenAIResponses : OpenAI reasoning models
    LLM ..> LLMResult : «create»
    PipelineRun "1" --> "1" RunMeter : meter
    ConversationAgent "1" --> "1" RunMeter : meter
    RunMeter ..> SpendGuard : daily cap
```

**Figure 4.** UML class diagram of the classes that execute a run (`runners/`, `benchmarks/`,
`llm.py`, `openai_responses.py`, `spend_guard.py`). Python modules made only of functions are shown
as `<<utility>>` classes.

`Dispatch` is the single entry point for every run. It looks at the benchmark: FinQA and FAB
questions go to the **pipeline engine** (`PipelineRun`), which walks the configuration layer by
layer and calls each node in turn; FAB runs also get a `FabToolbox` of SEC research tools. The
τ-benchmarks are conversations, so the benchmark package drives the loop and our `ConfigAgent`
plugs into it: it extends the package's own `HalfDuplexAgent` class and hands every turn to a
`ConversationAgent`, which applies the configuration (one agent, a router, or note-writing stages)
to that turn.

Every model call, from any runner, goes through the `LLM` gateway, which returns an `LLMResult`
with the answer, token counts, cost and whether the answer was cut off. OpenAI's reasoning models
need a different API for tool use, so the gateway routes them through `OpenAIResponses`; nothing
above the gateway knows the difference. Each run carries a `RunMeter`, checked before every call,
which stops the run at its cost cap and reports spending to the `SpendGuard` for the daily cap.
Grading is kept apart from running, so a FinQA answer is scored the same way whatever architecture
produced it.

**Notation.** `-` is private, `+` public; operations are `name(parameters) ReturnType`. A hollow
triangle is generalisation (inheritance); `<<external>>` marks a class from the τ²-bench package.
Dashed arrows are dependencies, with `«create»` where one class instantiates another; a filled
diamond is composition; a plain arrow is an association held as a field.

### c.ii Activity diagram: how any agent architecture runs

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#eef2f8", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069"}}}%%
flowchart TD
    S@{ shape: sm-circ }
    K@{ shape: rounded, label: "Check every agent's provider has an API key" }
    REJ@{ shape: rounded, label: "Reject the run, nothing spent" }
    X1@{ shape: fr-circ }
    L@{ shape: rounded, label: "Take the next layer" }
    T@{ shape: diam, label: " " }
    R1@{ shape: rounded, label: "Router picks one agent" }
    R2@{ shape: rounded, label: "Chosen agent answers" }
    C1@{ shape: rounded, label: "Controller splits the task" }
    F1@{ shape: fork }
    W1@{ shape: rounded, label: "Worker 1 answers its part" }
    W2@{ shape: rounded, label: "Worker n answers its part" }
    J1@{ shape: fork }
    Q@{ shape: rounded, label: "Agents answer in order, each building on the last" }
    A@{ shape: rounded, label: "Aggregator combines the answers so far" }
    M1@{ shape: diam, label: " " }
    EV@{ shape: rounded, label: "Evaluator reviews, agent revises" }
    M2@{ shape: diam, label: " " }
    N@{ shape: diam, label: " " }
    V@{ shape: rounded, label: "Majority vote" }
    G@{ shape: rounded, label: "Grade the final answer with the benchmark's grader" }
    E@{ shape: fr-circ }

    S --> K
    K -->|"[a key is missing]"| REJ --> X1
    K -->|"[all keys set]"| L --> T
    T -->|"[agents, router before them]"| R1 --> R2 --> M1
    T -->|"[agents, controller before them]"| C1 --> F1
    F1 --> W1 --> J1
    F1 --> W2 --> J1
    J1 --> M1
    T -->|"[agents, no orchestrator]"| Q --> M1
    T -->|"[aggregation layer]"| A --> M1
    M1 -->|"[evaluator in layer]"| EV --> M2
    M1 -->|"[no evaluator]"| M2
    M2 -->|"[more layers]"| L
    M2 -->|"[last layer]"| N
    N -->|"[one answer]"| G
    N -->|"[several answers]"| V --> G
    G --> E
    classDef bar fill:#1b2540,stroke:#1b2540
    class F1,J1 bar
```

**Figure 5.** UML activity diagram of `PipelineRun.run()`. Every agent architecture the app tests
is a path through this one activity.

The app does not have separate code for each agent architecture. A configuration is a list of
layers, and the pipeline engine runs them in order. For each layer it decides how the agents in it
work together from what the configuration contains: if a router sits before them, the router picks
one specialist; if a controller sits before them, it splits the task and the workers answer their
parts in parallel (the fork and join bars); otherwise the agents form a chain, each building on the
previous one's answer. An aggregation layer combines the answers so far, and an evaluator in any
layer can send an answer back for revision.

The architectures we compare are therefore just different paths: a **single agent** is one chain
step; a **prompt chain** is several; **routing** takes the router branch; **orchestrator and
workers** takes the fork; **evaluator–optimizer** adds the review loop; and parallel agents with no
aggregator end in a **majority vote**. Because every path ends at the same grader and every model
call passes the same budget check, differences in the results come from the architecture, not from
differences in the harness. A configuration that cannot run (a missing API key) is rejected before
any money is spent.

**Notation.** UML activity notation: the small filled circle is the initial node, the bullseye an
activity final node, rounded boxes are actions, diamonds are decision and merge nodes with guards in
square brackets, and the black bars are fork and join (the branches between them run concurrently).

### c.ii Sequence diagram: one FinQA question

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Arial, Helvetica, sans-serif", "fontSize": "15px", "primaryColor": "#ffffff", "primaryBorderColor": "#222222", "primaryTextColor": "#111111", "lineColor": "#222222", "textColor": "#111111", "actorBkg": "#ffffff", "actorBorder": "#222222", "actorTextColor": "#111111", "actorLineColor": "#666666", "signalColor": "#222222", "signalTextColor": "#111111", "labelBoxBkgColor": "#f3f3f3", "labelBoxBorderColor": "#222222", "labelTextColor": "#111111", "loopTextColor": "#111111", "noteBkgColor": "#f3f3f3", "noteBorderColor": "#222222", "noteTextColor": "#111111", "activationBkgColor": "#f3f3f3", "activationBorderColor": "#222222"}}}%%
sequenceDiagram
    autonumber
    participant D as :Dispatch
    participant P as :PipelineRun
    participant L as :LLM
    participant M as :RunMeter
    participant X as Model provider
    participant G as :Grading

    D->>+P: run(config, task)
    loop each agent step in the configuration
        P->>+L: complete(role prompt, question, table, earlier answers)
        L->>M: before_call()
        L->>+X: request
        X-->>-L: reasoning and answer
        L-->>-P: LLMResult(text, tokens, cost)
    end
    P->>+G: score_task_output(task, final answer)
    G->>G: match the number, units and percent
    G->>G: run the program, compare with the gold one
    G-->>-P: correct or not, reasoning comparison
    P-->>-D: RunResult (answer, trace, evaluation)
```

**Figure 6.** UML sequence diagram of one FinQA question.

FinQA questions are single-shot: the agent gets a question, a passage from a company's annual
report and a financial table, and must compute one number. The pipeline engine walks the
configuration's path (Figure 5), so this loop runs once for a single agent and several times for a
chain or a team; each step sends the question, the table and the earlier agents' work to the model.
The run meter is checked before every model call.

Grading is automatic and does not use a model. The grader reads the number from the final answer,
reconciles units and percentages with the expected answer, and accepts any of the answers the
dataset itself gives. It also runs the agent's calculation as a FinQA program and compares it with
the dataset's reference program, so a result shows not only whether the agent was right but
whether it reasoned the right way.

### c.ii Sequence diagram: one FAB question

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Arial, Helvetica, sans-serif", "fontSize": "15px", "primaryColor": "#ffffff", "primaryBorderColor": "#222222", "primaryTextColor": "#111111", "lineColor": "#222222", "textColor": "#111111", "actorBkg": "#ffffff", "actorBorder": "#222222", "actorTextColor": "#111111", "actorLineColor": "#666666", "signalColor": "#222222", "signalTextColor": "#111111", "labelBoxBkgColor": "#f3f3f3", "labelBoxBorderColor": "#222222", "labelTextColor": "#111111", "loopTextColor": "#111111", "noteBkgColor": "#f3f3f3", "noteBorderColor": "#222222", "noteTextColor": "#111111", "activationBkgColor": "#f3f3f3", "activationBorderColor": "#222222"}}}%%
sequenceDiagram
    autonumber
    participant D as :Dispatch
    participant P as :PipelineRun
    participant L as :LLM
    participant X as Model provider
    participant T as :FabToolbox
    participant S as SEC EDGAR
    participant G as :Grading

    D->>+P: run(config, task)
    P->>+L: complete(system, question, research tools)
    loop until the model answers or reaches the round limit
        L->>+X: request (earlier rounds cached)
        X-->>-L: tool call(name, arguments)
        L->>+T: execute(name, arguments)
        alt search or read a filing
            T->>+S: search / fetch filing (local cache first)
            S-->>-T: results / filing text
        else retrieve figures from a saved filing
            T->>+X: read the relevant passages
            X-->>-T: extracted figures
        end
        T-->>-L: tool result
    end
    Note over L,X: last round: "write your final answer now", no tools offered
    L->>+X: final request
    X-->>-L: final answer
    L-->>-P: LLMResult(text, tokens, cost, cut_off)
    P->>+G: grade_fab(question, answer, rubric)
    G->>+X: judge each rubric criterion
    X-->>-G: pass or fail, with a reason
    G-->>-P: partial credit, all criteria passed
    P-->>-D: RunResult (trace, evaluation)
```

**Figure 7.** UML sequence diagram of one FAB (Finance Agent Benchmark) question, shown for a
single agent; with more agents, each research step repeats this tool loop.

FAB questions are open research tasks, such as comparing figures across a company's filings, so the
agent is given tools rather than a table. The model decides which tool to call; the toolbox
searches SEC EDGAR, downloads and caches filings, and can ask a model to pull specific figures out
of a long filing. The loop repeats until the model writes an answer. Before the final round the
engine tells the model to answer now and stops offering tools, so a run never ends without an
answer, and an answer that hit the output limit is flagged as cut off. OpenAI reasoning models are
reached through the Responses API inside the gateway; the sequence is the same.

FAB answers are long prose, so they are graded by an LLM judge against the benchmark's rubric:
each criterion is judged pass or fail with a reason. A result reports both partial credit (the
share of criteria met) and whether all of them were met.

### c.ii Sequence diagram: one τ-bench / τ²-bench conversation

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Arial, Helvetica, sans-serif", "fontSize": "15px", "primaryColor": "#ffffff", "primaryBorderColor": "#222222", "primaryTextColor": "#111111", "lineColor": "#222222", "textColor": "#111111", "actorBkg": "#ffffff", "actorBorder": "#222222", "actorTextColor": "#111111", "actorLineColor": "#666666", "signalColor": "#222222", "signalTextColor": "#111111", "labelBoxBkgColor": "#f3f3f3", "labelBoxBorderColor": "#222222", "labelTextColor": "#111111", "loopTextColor": "#111111", "noteBkgColor": "#f3f3f3", "noteBorderColor": "#222222", "noteTextColor": "#111111", "activationBkgColor": "#f3f3f3", "activationBorderColor": "#222222"}}}%%
sequenceDiagram
    autonumber
    participant R as :τ² adapter
    participant E as τ² environment
    participant Cu as Simulated customer
    participant A as :ConfigAgent
    participant C as :ConversationAgent
    participant L as :LLM

    R->>+E: run(task, agent = ConfigAgent)
    E->>Cu: hidden goal (e.g. return two items)
    loop until the customer ends the chat or the turn limit
        Cu->>E: customer message
        E->>+A: generate_next_message(message)
        A->>+C: respond(messages, store tools)
        opt router or note-writing stages in the configuration
            C->>L: chat_turn(policy, transcript)
            L-->>C: chosen agent or notes
        end
        C->>+L: chat_turn(policy, messages, tools, notes)
        L-->>-C: text or tool calls
        C-->>-A: Reply
        A-->>-E: assistant message
        alt tool calls
            E->>E: run the tools on the store database
        else text
            E->>Cu: agent's reply
        end
    end
    E->>E: grade: final database state, required outputs
    E-->>-R: reward, transcript
```

**Figure 8.** UML sequence diagram of one τ²-bench retail conversation. τ-bench runs the same loop
through its own package.

The τ-benchmarks test customer service. The official benchmark package runs the conversation: it
gives a simulated customer (another LLM) a hidden goal, such as returning two items, and passes
each customer message to our agent. Our `ConfigAgent` adapts the package's agent interface to the
app's `ConversationAgent`, which applies the configuration to every turn: a router can first pick
which specialist answers, or earlier stages can write notes for the final agent.

On each turn the agent either replies to the customer or calls the store's tools (look up an order,
issue a refund); tool calls run against the store's database and the results come back on the next
turn. When the conversation ends, the package grades it by checking that the database ended in the
right state and that the agent said what it had to. Grading is the benchmark's own, so our scores
are comparable with published τ-bench results.

### c.ii State machine: an end-to-end run

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Arial, Helvetica, sans-serif", "fontSize": "15px", "primaryColor": "#ffffff", "primaryBorderColor": "#222222", "primaryTextColor": "#111111", "lineColor": "#222222", "textColor": "#111111", "transitionColor": "#222222", "transitionLabelColor": "#111111", "stateLabelColor": "#111111", "compositeBackground": "#f3f3f3", "noteBkgColor": "#f3f3f3", "noteBorderColor": "#222222", "noteTextColor": "#111111", "secondaryColor": "#f3f3f3", "tertiaryColor": "#ffffff"}}}%%
stateDiagram-v2
    direction LR
    [*] --> running : start [confirmed]
    running --> paused : budget check [projected cost exceeds cap]
    paused --> running : continue / cap = 2 x projection
    paused --> cancelled : stop
    running --> completed : question finished [none left]
    running --> stopped : question finished [cap reached, or first 3 failed the same way]
    running --> cancelled : stop
    running --> failed : error
    running --> interrupted : server start [run was still running]
    completed --> [*]
    stopped --> [*]
    cancelled --> [*]
    failed --> [*]
    interrupted --> [*]
```

**Figure 9.** UML state machine of an end-to-end run (`BatchRun.status`).

An end-to-end run answers every sampled question, once per pass, on a pool of workers, and saves
its progress to disk after each question. After each question it projects the final cost from the
questions done so far. If the projection would go over the run's cap it **pauses** rather than
spending the money; a team member can continue (which raises the cap to twice the projection) or
stop it.

A run **completes** when every question is done. It is **stopped** early if it reaches its own cap
or the daily cap, or if the first three questions all fail with the same error, which means the
setup cannot run (for example, a model that rejects the request) and further questions would only
repeat the failure. If the server restarts mid-run, the run is marked **interrupted**, and its
finished questions stay readable.

**Notation.** Transitions are labelled `event [guard] / effect`. The filled circle is the initial
pseudostate and the bullseye the final state.

### c.iii Entity-relationship diagram (logical data model)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#ffffff", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "tertiaryColor": "#f5f8fd"}}}%%
erDiagram
    PERSON ||--o{ BATCH_RUN : ran
    PERSON ||--o{ RUN_RESULT : ran
    PERSON ||--o{ DELETION_MARK : "deleted"
    CONFIGURATION ||--|{ CONFIG_NODE : contains
    CONFIGURATION ||--o{ BATCH_RUN : "evaluated by"
    BENCHMARK ||--|{ TASK : contains
    BENCHMARK ||--o{ BATCH_RUN : "sampled by"
    BATCH_RUN ||--|{ BATCH_ITEM : contains
    TASK ||--o{ BATCH_ITEM : "asked as"
    BATCH_ITEM ||--o{ ATTEMPT : "one per pass"
    ATTEMPT |o--o| RUN_RESULT : "recorded as"
    TASK ||--o{ RUN_RESULT : "answered in"
    RUN_RESULT ||--o{ TRACE_STEP : contains
    BATCH_RUN |o--o| DELETION_MARK : "marked by"
    RUN_RESULT |o--o| DELETION_MARK : "marked by"

    PERSON {
        string name PK "folder under shared-runs"
    }
    CONFIGURATION {
        string id PK
        string name
        string architecture
        json layers
    }
    CONFIG_NODE {
        string configuration_id PK, FK
        string id PK
        string type
        json model_settings
    }
    BENCHMARK {
        string id PK "finqa, fab, tau-retail, tau2-retail"
    }
    TASK {
        string benchmark_id PK, FK
        string id PK
        string question
        string expected_answer
        json metadata "rubric, program, policy"
    }
    BATCH_RUN {
        string id PK
        string ran_by FK
        string configuration_id FK
        string benchmark_id FK
        json configuration "snapshot"
        int passes
        float budget_usd
        string status
        string machine
    }
    BATCH_ITEM {
        string batch_id PK, FK
        int item_index PK
        string task_id FK
        string status
    }
    ATTEMPT {
        string batch_id PK, FK
        int item_index PK, FK
        int pass_index PK
        string run_id FK
        float score
        float cost_usd
    }
    RUN_RESULT {
        string id PK
        string ran_by FK
        string task_id FK
        json configuration "snapshot"
        string answer
        boolean success
        float score
        float cost_usd
        json evaluation
    }
    TRACE_STEP {
        string run_id PK, FK
        int step_index PK
        string kind
        int prompt_tokens
        float cost_usd
    }
    DELETION_MARK {
        string run_id PK, FK
        string deleted_by FK
        string deleted_at
    }
```

**Figure 10.** Logical data model in crow's-foot notation.

The app has no database server; this is the logical model of what it stores. Each **person** has a
folder under `shared-runs/`, and every end-to-end run and single run they start is saved there,
which is how each result records who ran it. Inside an end-to-end run, each sampled **task** becomes
an item, each item has one attempt per pass, and each attempt is recorded as a **run result** with
its full trace. Configurations and benchmarks are referenced by id, and a snapshot of the
configuration is kept with every run.

Deleting a run is a soft delete: it adds a **deletion mark** to the deleting person's own
`deleted.json` and leaves the run untouched, so it can be restored. People only write to their own
folder, so team members can pull each other's runs through git without conflicts.

| Entity | Stored in |
| --- | --- |
| PERSON | a folder `shared-runs/<name>/`, named from `RUN_OWNER` in `backend/.env` |
| BATCH_RUN, BATCH_ITEM, ATTEMPT | `shared-runs/<name>/batches/<id>.json` |
| RUN_RESULT, TRACE_STEP | `shared-runs/<name>/batches/<id>.runs.jsonl` (end-to-end), `shared-runs/<name>/history.jsonl` (single runs) |
| DELETION_MARK | `shared-runs/<name>/deleted.json` |
| CONFIGURATION, CONFIG_NODE | browser localStorage; a snapshot inside every BATCH_RUN and RUN_RESULT |
| BENCHMARK, TASK | `backend/data/finqa`, `fab`, `tau2`, and the τ-bench package |

**Notation.** Crow's foot: `||` exactly one, `|o` zero or one, `|{` one or many, `o{` zero or many.
Dependent entities carry their parent's key in a composite primary key. `DELETION_MARK.run_id`
refers to either an end-to-end run or a single run.

### c.iv Design patterns

| Pattern | Where | Why we use it |
| --- | --- | --- |
| Interpreter | `runners/pipeline.py` | A configuration is data (layers, nodes); one engine interprets it, so every architecture runs on the same harness (Figure 5). |
| Strategy | `runners/dispatch.py` | The runner is chosen at run time from the benchmark; every runner returns the same `RunResult`, so results are comparable. |
| Adapter | `ConfigAgent`, `tau_retail.py`; `llm.py`, `openai_responses.py` | Fits our agents into the official τ-bench packages, and three providers' APIs behind one call. |
| Facade | `llm.complete`, `llm_turn.chat_turn`; `frontend/src/lib/api.ts` | One call hides provider differences, the tool loop, caching and cost; the UI reaches the server through one module. |
| Proxy (protection) | `RunMeter.before_call`, `spend_guard` | Every model call passes a budget check first. |
| Memento | configuration snapshot on every run | A run keeps the exact configuration it ran with, so it can be rerun or compared after the original changes. |
| Chain of Responsibility | prompt chains | Each stage receives the previous stage's output, adds its part and passes it on. |
| Producer–consumer | `batches.py` | Worker threads take questions from a shared queue; progress is saved after each. |
| Repository | `batches.py`, `store.py`, `configuration-storage.ts` | Load, save and list hide how runs and configurations are stored. |
| Soft delete (tombstone) | `trash.py` | Deleting records a mark instead of removing data, so any delete can be undone. |

---

## d. Software security design

| Concern | Design |
| --- | --- |
| API keys | Provider keys live only in `backend/.env`, which git ignores. Every model call is made by the server; keys never reach the browser, and `/api/health` reports only whether a key is set. Run files shared through git contain no keys. |
| Who can call the API | The app runs on each team member's own machine and has no user accounts. The server accepts browser requests only from localhost origins. |
| Spending | Every run has a cost cap and pauses before it would pass it; there are also per-question caps, a daily cap kept across restarts, and a daily run limit. Paid runs need an explicit confirmation. A setup that fails the same way three times stops before spending more. |
| Benchmark integrity | The task API removes answers and reference programs before a task reaches the browser. FAB data is pinned to one version and checked against a SHA-256 hash. |
| Input validation | Every request body is validated by Pydantic models (types and ranges). Configurations that cannot run are rejected before any model call. |
| Tool safety (FAB) | Page fetching accepts only http(s) URLs, downloads are size-limited, and the calculator evaluates only whitelisted arithmetic, never code. |
| Shared runs | Each person writes only to their own folder; the server refuses to delete or restore someone else's run. Deletes are soft and reversible. |
| Known gaps | No authentication: anyone who can reach the server's port on the machine can start runs. |

---

## e. User interface design

The interface is built, so screenshots of the running app replace mockups. Suggested figures:

1. **Overview**: headline results per benchmark and the "Runs by any metric" chart.
2. **Configuration builder**: designing an architecture as layers of agents.
3. **End-to-end run detail**: live progress, projected cost and per-question results.
4. **Run detail**: the trace of every agent step and tool call for one answer.
5. **Lab**: comparing two runs, with the trade-off chart and its Ideal zone.

Page-by-page features are in `docs/feature-inventory.md`; the style rules the UI follows are in
`docs/style-guide.md`.
