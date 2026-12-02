# 7. Software Design

Design of the Agent Evaluation app (WPI MQP × MassMutual), drawn from the code as of 2026-11-30.

Every figure is in `docs/design/` as SVG (vector, for print) and PNG (2× resolution, for Word or
Google Docs). The Mermaid source of each UML and ER diagram is below; paste it into
[mermaid.live](https://mermaid.live) to edit and re-export.

| Item | Figure | Notation | Files |
| --- | --- | --- | --- |
| a | High-level architecture | C4 model, container level | `architecture.svg`, `.png` |
| b | Context diagram | C4 model, system context | `context.svg`, `.png` |
| c.i | Class diagram: domain model | UML 2.5 class diagram | `class-domain-model.svg`, `.png` |
| c.i | Class diagram: pipeline engine | UML 2.5 class diagram | `class-pipeline-engine.svg`, `.png` |
| c.i | Class diagram: conversations and budgets | UML 2.5 class diagram | `class-conversations-budgets.svg`, `.png` |
| c.ii | Sequence: end-to-end run | UML 2.5 sequence diagram | `seq-end-to-end-run.svg`, `.png` |
| c.ii | Sequence: one FAB question | UML 2.5 sequence diagram | `seq-fab-question.svg`, `.png` |
| c.ii | Sequence: one τ²-bench turn | UML 2.5 sequence diagram | `seq-tau-turn.svg`, `.png` |
| c.ii | Sequence: comparing two runs in the Lab | UML 2.5 sequence diagram | `seq-lab-compare.svg`, `.png` |
| c.ii | State machine: end-to-end run | UML 2.5 state machine | `state-batch-run.svg`, `.png` |
| c.ii | State machine: one question | UML 2.5 state machine | `state-batch-item.svg`, `.png` |
| c.iii | Entity-relationship diagram | Crow's foot (Information Engineering) | `er-data-model.svg`, `.png` |

The architecture and context views are not UML diagrams: UML has no standard notation for either,
and the C4 model (Simon Brown) is the common industry choice for them. Sections c.i to c.iii follow
UML 2.5 and crow's-foot conventions; the notes under each diagram say how.

---

## a. High-level architecture

![High-level architecture](design/architecture.svg)

**Figure 1.** Container view (C4 level 2). Blue-outlined boxes are deployable containers; white
boxes are components inside them; dashed boxes are external systems.

- **Web UI** (Next.js 15, React, TypeScript, Tailwind CSS, shadcn/ui). Each page is a view in
  `frontend/src/views/`. Configurations and agent prompt presets are kept in the browser's
  localStorage and sent to the backend as a snapshot with each run. All server calls go through
  one client module, `src/lib/api.ts`.
- **API server** (Python 3.12, FastAPI, Uvicorn, Pydantic), in four layers:
  - **Control.** The REST API validates every request. The spend guard enforces the per-run,
    per-question and daily caps. End-to-end runs (`batches.py`) run one configuration over a fixed
    sample of questions on a worker pool, in several passes if asked. They save progress after every
    question, project the final cost and pause before going over the cap.
  - **Execution engines.** The dispatcher picks the runner for the benchmark and architecture. The
    pipeline engine runs any layout: chains, a router choosing one agent, a controller splitting work
    across parallel workers, evaluator loops, aggregators, tool loops and a majority vote. Dedicated
    prompt-chain and routing runners serve FinQA. The conversation agent answers τ-bench turns.
  - **Benchmark adapters.** FinQA questions and the numeric grader. τ-bench and τ²-bench through
    their official packages, which run the store tools, the simulated customer and the grading. FAB,
    which gives agents SEC research tools and grades answers against rubrics with an LLM judge.
  - **Model gateway.** One interface over Anthropic, OpenAI and Google models, with tool calling,
    prompt caching, cost per call and a budget check before every call.
- **Analysis** (Overview, Lab, Metrics) reads stored runs only; it never calls a model.
- **File storage.** JSON and JSON Lines files under `backend/data/`; there is no database server.

---

## b. Context diagram

![System context](design/context.svg)

**Figure 2.** System context (C4 level 1). The system is shown as one box; arrows are the
interactions with each user role and external system.

Three user roles use the app through a browser. The app calls the LLM providers with the team's
own API keys, which are kept on the server in `backend/.env`. For FAB it searches and downloads SEC
filings, and uses Tavily and Tiingo when keys are set. The τ-bench packages run inside the backend
process: they execute the store's tools, play the customer (itself an LLM) and grade the
conversation. Benchmark data and the τ-bench packages come from GitHub during setup.

---

## c. Models

### c.i Class diagram: domain model

Persistent and exchanged data (`backend/app/schemas.py`, Pydantic models).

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
        +metadata: dict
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
        +objective: str
        +instructions: str
        +promptTemplate: str
        +outputFormat: str
        +routeId: str
    }
    class RouterSettings {
        +instructions: str
        +fallbackRouteId: str
    }
    class BatchRequest {
        +mode: str
        +benchmark_id: str
        +size: int
        +budget_usd: float
        +concurrency: int
        +passes: int
        +task_ids: str[0..*]
        +purpose: str
    }
    class BatchRun {
        +id: str
        +configuration_id: str
        +benchmark_id: str
        +size: int
        +passes: int
        +budget_usd: float
        +status: BatchStatus
        +stop_reason: str
    }
    class BatchSummary {
        +done: int
        +pass_rate: float
        +pass_all_rate: float
        +pass_any_rate: float
        +mean_score: float
        +cost_usd: float
        +projected_cost_usd: float
    }
    class BatchItem {
        +index: int
        +task_id: str
        +status: BatchItemStatus
        +run_id: str
        +success: bool
        +cost_usd: float
    }
    class BatchAttempt {
        +pass_index: int
        +status: str
        +run_id: str
        +score: float
        +cost_usd: float
    }
    class RunResult {
        +id: str
        +benchmark_id: str
        +task_id: str
        +architecture: str
        +model: str
        +answer: str
        +success: bool
        +score: float
        +cost_usd: float
        +latency_sec: float
        +evaluation: dict
        +parent_run_id: str
    }
    class TraceStep {
        +index: int
        +node_id: str
        +kind: str
        +model: str
        +output: str
        +decision: dict
        +tool_calls: dict[0..*]
        +prompt_tokens: int
        +cached_tokens: int
        +cost_usd: float
        +tool_scope: str
    }
    class ChainStepTrace {
        +index: int
        +role: str
        +step_kind: str
        +selected_route: str
        +status: str
        +structured_output: dict
    }
    class FinQAReasoningComparison {
        +expected_program: str
        +agent_program: str
        +execution_matches_expected: bool
    }
    class Task {
        +id: str
        +benchmark_id: str
        +question: str
        +expected_answer: str
        +context: str
        +metadata: dict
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
    class BatchItemStatus {
        <<enumeration>>
        pending
        running
        passed
        failed
        mixed
        unscored
        error
        skipped
    }

    AgentConfiguration "1" *-- "1..*" ConfigurationNode : nodes
    ConfigurationNode "1" *-- "0..1" ModelSettings : modelSettings
    ConfigurationNode "1" *-- "0..1" PromptStepSettings : promptStep
    ConfigurationNode "1" *-- "0..1" RouterSettings : routerSettings
    BatchRequest "1" *-- "1" AgentConfiguration : configuration
    BatchRun "1" *-- "1" BatchSummary : summary
    BatchRun "1" *-- "0..*" BatchItem : items
    BatchItem "1" *-- "0..*" BatchAttempt : attempts
    BatchAttempt "0..1" --> "0..1" RunResult : run_id
    BatchItem "0..*" --> "1" Task : task_id
    RunResult "1" *-- "0..1" AgentConfiguration : configuration snapshot
    RunResult "1" *-- "0..*" TraceStep : steps
    RunResult "1" *-- "0..*" ChainStepTrace : steps
    RunResult "1" *-- "0..1" FinQAReasoningComparison : reasoning_comparison
    BatchRun ..> BatchStatus
    BatchItem ..> BatchItemStatus
```

**Notation.** Attributes are written `visibility name: type`, with `[0..*]` for collections.
A filled diamond (composition) means the part is stored inside the whole and has no life of its own:
a run keeps its own copy of the configuration it ran with, which is why `RunResult` composes an
`AgentConfiguration` snapshot. A plain arrow (directed association) is a reference by id, read
across the role name (`task_id`, `run_id`); a rerun's link to its original is the attribute
`parent_run_id`. Dashed arrows are
dependencies on the two enumerations. `RunResult.steps` holds either `TraceStep` (pipeline engine
and conversations) or `ChainStepTrace` (prompt-chain and routing runners).

### c.i Class diagram: pipeline engine

Runtime classes that execute a run through the pipeline engine (`runners/`, `benchmarks/fab_tools.py`, `llm.py`).
Python modules made of functions are shown as `<<utility>>` classes, the UML stereotype for a
class with only static operations.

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
        -meter: RunMeter
        -tools: ToolSpec[0..*]
        -fab: FabToolbox
        +run() Output
        +run_producer(node, inputs, notes_only) Output
        +run_router(node, agents, inputs) ConfigurationNode
        +run_controller(node, agents, inputs) dict
        +run_evaluator(node, candidate) Output
        +vote(outputs) Output
        +spec_for(node) ModelSpec
    }
    class Output {
        +node: ConfigurationNode
        +text: str
        +round: int
        +revise(prev, feedback) Output
    }
    class ModelSpec {
        +provider: str
        +model: str
        +temperature: float
        +max_tokens: int
        +system_prompt: str
    }
    class FabToolbox {
        +names: str[1..*]
        +docs: dict
        +execute(name, args) str
        +parse_html_page(url, key) str
        +retrieve(prompt, ranges) str
        +take_cost() float
    }
    class LLM {
        <<utility>>
        +complete(provider, model, system, user, tools) LLMResult
        +chat_turn(provider, model, system, messages, tools) TurnResult
    }
    class LLMResult {
        +text: str
        +prompt_tokens: int
        +completion_tokens: int
        +cache_read_tokens: int
        +cost_usd: float
        +calls: int
        +cut_off: bool
    }
    class ToolCallRecord {
        +name: str
        +arguments: dict
        +result: str
    }
    class ToolSpec {
        +name: str
        +description: str
        +parameters: dict
    }
    class RunMeter {
        +cost_usd: float
        +llm_calls: int
        +max_calls: int
        +max_cost_usd: float
        +before_call() void
        +add_cost(usd) void
    }

    Dispatch ..> PipelineRun : «create»
    PipelineRun ..> Output : «create»
    PipelineRun ..> ModelSpec
    PipelineRun "1" --> "1" RunMeter : meter
    PipelineRun "1" *-- "0..1" FabToolbox : fab
    PipelineRun "1" o-- "0..*" ToolSpec : tools
    PipelineRun ..> LLM
    FabToolbox ..> LLM : retrieval reads
    LLM ..> LLMResult : «create»
    LLMResult "1" *-- "0..*" ToolCallRecord : tool_calls
```

### c.i Class diagram: conversations and budgets

The τ-bench conversation agent and the classes that enforce spending limits.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#ffffff", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "secondaryColor": "#eef2f8", "tertiaryColor": "#f5f8fd"}}}%%
classDiagram
    direction TB
    class Dispatch {
        <<utility>>
        +execute(config, task, mode, meter) RunResult
    }
    class ConversationAgent {
        -agents: TurnSpec[1..*]
        -router: TurnSpec
        -chain: bool
        -notes: str
        +respond(messages, tools) Reply
        +tool_result(call_id, content) void
    }
    class TurnSpec {
        +provider: str
        +model: str
        +role: str
        +instructions: str
    }
    class Trace {
        +steps: TraceStep[0..*]
        +record(step) TraceStep
        +tool_result(call_id, content) void
    }
    class LLM {
        <<utility>>
        +chat_turn(provider, model, system, messages, tools, trailer) TurnResult
    }
    class RunMeter {
        +cost_usd: float
        +llm_calls: int
        +max_calls: int
        +max_cost_usd: float
        +before_call() void
        +add_cost(usd) void
    }
    class SpendGuard {
        <<utility>>
        +status() dict
        +begin_run() void
        +end_run(cost_usd, ok) void
        +record_spend(cost_usd) void
    }
    class SpendState {
        +day: str
        +spend_usd: float
        +run_count: int
    }

    Dispatch ..> ConversationAgent : «create»
    ConversationAgent "1" *-- "1..*" TurnSpec : agents
    ConversationAgent "1" *-- "1" Trace : trace
    ConversationAgent "1" --> "1" RunMeter : meter
    ConversationAgent ..> LLM
    RunMeter ..> SpendGuard : daily cap
    SpendGuard "1" *-- "1" SpendState : state
```

**Notation.** `-` marks private and `+` public members; operations are written
`name(parameters) ReturnType`. Dashed arrows are dependencies, with `«create»` where one class
instantiates the other. A filled diamond is composition (the toolbox, trace and turn specs live
and die with their run); a hollow diamond is shared aggregation (tool specifications are shared
definitions, not owned by one run); a plain arrow is an association held as a field.

The frontend is written as React function components and hooks, not classes, so it has no class
diagram; its structure is shown in Figure 1 and listed in `docs/feature-inventory.md`.

### c.ii Sequence diagram: an end-to-end run with the budget pause

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#eef2f8", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "actorBkg": "#eef2f8", "actorBorder": "#1b2540", "noteBkgColor": "#fff8e1", "noteBorderColor": "#d9b44a"}}}%%
sequenceDiagram
    autonumber
    actor U as Team member
    participant FE as :ConfigRunPanel
    participant API as :REST API
    participant B as :BatchRunner
    participant SG as :SpendGuard
    participant W as :Worker
    participant D as :Dispatch
    participant FS as :FileStore

    U->>FE: start end-to-end run(benchmark, size, passes, cap)
    FE->>+API: POST /api/batches
    API->>+B: start(request)
    B->>SG: begin_batch()
    B->>FS: save(batch [running])
    B-->>-API: BatchRun
    API-->>-FE: 200 BatchRun
    loop each question, on the worker pool
        B->>+W: next question
        W->>+D: execute(config, task, meter)
        D-->>-W: RunResult (graded)
        W->>FS: append(run), save(batch)
        W->>SG: record_spend(cost)
        W-->>-B: done
        opt projected cost exceeds cap
            B->>FS: save(batch [paused])
        end
    end
    loop every 1.5 s while running
        FE->>API: GET /api/batches/{id}
        API-->>FE: progress, projected cost
    end
    alt paused for budget
        U->>FE: Continue
        FE->>API: POST /api/batches/{id}/continue
        API->>B: resume(cap = 2 x projection)
    else run cap or daily budget reached
        B->>FS: save(batch [stopped])
    else every question done
        B->>FS: save(batch [completed])
    end
```

### c.ii Sequence diagram: one FAB question in the pipeline engine

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#eef2f8", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "actorBkg": "#eef2f8", "actorBorder": "#1b2540", "noteBkgColor": "#fff8e1", "noteBorderColor": "#d9b44a"}}}%%
sequenceDiagram
    autonumber
    participant D as :Dispatch
    participant P as :PipelineRun
    participant L as :LLM
    participant M as :RunMeter
    participant C as Claude API
    participant T as :FabToolbox
    participant S as SEC EDGAR
    participant G as :FabGrading

    D->>+P: run()
    P->>+L: complete(system, task, tools, max 16 rounds)
    loop until the model answers or the step limit
        L->>M: before_call()
        L->>+C: messages (history cached)
        C-->>-L: tool_use(name, args)
        L->>+T: execute(name, args)
        alt edgar_search or parse_html_page
            T->>+S: search / fetch filing (disk cache first)
            S-->>-T: results / HTML
        else retrieve_information
            T->>+C: read relevant passages of a saved filing
            C-->>-T: extracted figures
        end
        T-->>-L: tool result
    end
    Note over L,C: last round: "write your final answer now", no tools offered
    L->>+C: final request
    C-->>-L: final answer
    L-->>-P: LLMResult(text, tokens, cost, cut_off)
    P->>+G: grade(question, answer, rubric)
    G->>+C: judge every criterion
    C-->>-G: verdicts (pass/fail, reason)
    G-->>-P: Partial Credit, All-Pass
    P-->>-D: RunResult (trace, evaluation)
```

### c.ii Sequence diagram: one τ²-bench customer-service turn (prompt chain)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#eef2f8", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "actorBkg": "#eef2f8", "actorBorder": "#1b2540", "noteBkgColor": "#fff8e1", "noteBorderColor": "#d9b44a"}}}%%
sequenceDiagram
    autonumber
    participant Cu as Simulated customer
    participant E as τ² environment
    participant A as :ConversationAgent
    participant L as :LLM

    Cu->>E: customer message
    E->>+A: respond(messages, tools)
    opt the customer said something new
        loop each note-writing stage
            A->>+L: chat_turn(policy + transcript)
            L-->>-A: notes
        end
    end
    A->>+L: chat_turn(policy, messages, tools, trailer = notes)
    L-->>-A: text or tool calls
    alt tool calls
        A-->>E: tool calls
        E->>E: run tools on the store database
    else text
        A-->>E: reply
        E->>Cu: agent message
    end
    deactivate A
    Note over E: after the last turn: official grading<br/>(database end state, required outputs, assertions)
```

### c.ii Sequence diagram: comparing two runs in the Lab

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#eef2f8", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "actorBkg": "#eef2f8", "actorBorder": "#1b2540", "noteBkgColor": "#fff8e1", "noteBorderColor": "#d9b44a"}}}%%
sequenceDiagram
    autonumber
    actor U as Team member
    participant Lab as :LabView
    participant API as :REST API
    participant LB as :Lab
    participant FS as :FileStore

    U->>+Lab: open Lab on a task
    Lab->>+API: GET /api/lab/problems, /api/lab/runs
    API->>+LB: problems(), runs(benchmark)
    LB->>FS: read all batches
    LB-->>-API: problems, runs
    API-->>-Lab: 200
    U->>Lab: choose before and after runs
    Lab->>+API: GET /api/lab/diff?a&b
    API->>+LB: diff(a, b)
    LB->>LB: shared questions, accuracy and cost change, significance, fixed and broke
    LB-->>-API: takeaway, verdict, changes
    API-->>-Lab: 200
    Lab->>+API: GET /api/lab/steadiness?batch=b
    API->>+LB: steadiness(b)
    LB->>LB: pool runs with the same setup key
    LB-->>-API: pass^3, right every time / sometimes / never
    API-->>-Lab: 200
    Lab-->>-U: verdict and evidence
```

**Notation (all sequence diagrams).** Lifelines are named `:Class` for objects and plainly for
external systems; `actor` is a human role. Solid arrows with filled heads are synchronous calls,
dashed arrows are replies, and activation bars show when a lifeline is executing. `loop`, `alt`
and `opt` are UML combined fragments; numbers give the message order.

### c.ii State machine: end-to-end run (`BatchRun.status`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#eef2f8", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069"}}}%%
stateDiagram-v2
    direction LR
    [*] --> running : start [confirm]
    running --> paused : budget check [projected cost exceeds cap]
    paused --> running : continue / cap = 2 x projection
    paused --> cancelled : stop
    running --> completed : question finished [none left]
    running --> stopped : question finished [run cap or daily cap reached]
    running --> cancelled : stop
    running --> failed : error
    running --> interrupted : server start [batch still running]
    completed --> [*]
    stopped --> [*]
    cancelled --> [*]
    failed --> [*]
    interrupted --> [*]
```

### c.ii State machine: one question in an end-to-end run (`BatchItem.status`)

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#eef2f8", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069"}}}%%
stateDiagram-v2
    direction LR
    [*] --> pending
    pending --> running : picked by a worker
    pending --> skipped : run ended [not started]
    running --> running : pass finished [passes left]
    running --> passed : last pass finished [passed every pass]
    running --> failed : last pass finished [failed every pass]
    running --> mixed : last pass finished [passed some, failed some]
    running --> unscored : last pass finished [no automatic grade]
    running --> error : runner error
    passed --> [*]
    failed --> [*]
    mixed --> [*]
    unscored --> [*]
    error --> [*]
    skipped --> [*]
```

**Notation.** Transitions are labelled `event [guard] / effect`, as in UML state machines. The filled
circle is the initial pseudostate and the bullseye the final state.

### c.iii Entity-relationship diagram

The app has no database server. Entities are stored as JSON and JSON Lines files under
`backend/data/`, and configurations and agent presets in the browser's localStorage, so this is the
**logical data model**. Where each entity is stored is listed in the table after the diagram.

```mermaid
%%{init: {"theme": "base", "themeVariables": {"fontFamily": "Helvetica Neue, Helvetica, Arial, sans-serif", "fontSize": "13px", "primaryColor": "#ffffff", "primaryBorderColor": "#1b2540", "primaryTextColor": "#1b2540", "lineColor": "#475069", "tertiaryColor": "#f5f8fd"}}}%%
erDiagram
    CONFIGURATION ||--|{ CONFIG_NODE : contains
    CONFIGURATION ||--o{ BATCH_RUN : "evaluated by"
    CONFIGURATION ||--o| HIDDEN_CONFIG : "hidden by"
    BENCHMARK ||--|{ TASK : contains
    BENCHMARK ||--o{ BATCH_RUN : "sampled by"
    BATCH_RUN ||--|{ BATCH_ITEM : contains
    TASK ||--o{ BATCH_ITEM : "asked as"
    BATCH_ITEM ||--o{ ATTEMPT : "one per pass"
    ATTEMPT |o--o| RUN_RESULT : "recorded as"
    TASK ||--o{ RUN_RESULT : "answered in"
    CONFIGURATION ||--o{ RUN_RESULT : "snapshot used by"
    RUN_RESULT ||--o{ TRACE_STEP : contains
    RUN_RESULT |o--o{ RUN_RESULT : "rerun of"

    CONFIGURATION {
        string id PK
        string name
        string architecture
        json layers
        json edges
    }
    CONFIG_NODE {
        string configuration_id PK, FK
        string id PK
        string type
        string layer_id
        json model_settings
        json prompt_step
    }
    HIDDEN_CONFIG {
        string configuration_id PK, FK
    }
    BENCHMARK {
        string id PK "finqa, tau-retail, tau2-retail, fab"
        string version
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
        string configuration_id FK
        string benchmark_id FK
        json configuration "snapshot"
        int size
        int passes
        float budget_usd
        string status
        string purpose "evaluation or top-up"
    }
    BATCH_ITEM {
        string batch_id PK, FK
        int item_index PK
        string task_id FK
        string status
        int passes_passed
    }
    ATTEMPT {
        string batch_id PK, FK
        int item_index PK, FK
        int pass_index PK
        string run_id FK
        string status
        float score
        float cost_usd
    }
    RUN_RESULT {
        string id PK
        string task_id FK
        string configuration_id FK
        string parent_run_id FK
        json configuration "snapshot"
        string answer
        boolean success
        float score
        float cost_usd
        float latency_sec
        json evaluation
    }
    TRACE_STEP {
        string run_id PK, FK
        int step_index PK
        string node_id
        string kind
        int prompt_tokens
        int cached_tokens
        float cost_usd
    }
```

**Notation.** Crow's foot: `||` exactly one, `|o` zero or one, `|{` one or many, `o{` zero or many.
Dependent entities (node, item, attempt, trace step) carry their parent's key in a composite
primary key. `RUN_RESULT.parent_run_id` is an optional self-reference for reruns.

| Entity | Stored in |
| --- | --- |
| CONFIGURATION, CONFIG_NODE | browser localStorage (`massmutual-agent-configurations-v1`); a copy is embedded in every BATCH_RUN and RUN_RESULT |
| BENCHMARK, TASK | `backend/data/finqa`, `tau2`, `fab`, and the τ-bench package |
| BATCH_RUN, BATCH_ITEM, ATTEMPT | `backend/data/batches/<id>.json` |
| RUN_RESULT, TRACE_STEP | `backend/data/batches/<id>.runs.jsonl` (end-to-end), `backend/data/runs/history.jsonl` (single runs) |
| HIDDEN_CONFIG | `backend/data/overview_hidden.json` |
| Not entities: daily spend, filing cache | `runs/spend.json` (one record per day), `cache/sec/<sha1>.txt` (filing text by URL hash) |

### c.iv Design patterns

| Pattern (GoF or architectural) | Where | Use |
| --- | --- | --- |
| Strategy | `runners/dispatch.py` | The runner is chosen at run time from the benchmark and architecture (pipeline, prompt chain, routing, conversation); every runner returns the same `RunResult`, so results are comparable. |
| Interpreter | `runners/pipeline.py` | A configuration is data (layers, nodes, edges); one engine interprets it, so every architecture runs on the same harness. |
| Chain of Responsibility | prompt chains (`prompt_chain.py`, pipeline chains) | Each stage receives the previous stage's output, adds its part and passes it on. |
| Adapter | `benchmarks/tau_retail.py`, `tau2_retail.py`, `conversation.py`; `llm.py` | Wraps the official τ-bench packages and three LLM provider SDKs behind one interface. |
| Facade | `llm.complete`, `llm_turn.chat_turn`; `frontend/src/lib/api.ts` | One call hides provider differences, the tool loop, caching and cost; the UI reaches the backend through one module. |
| Proxy (protection) | `RunMeter.before_call`, `spend_guard` | Every model call passes a budget check first, so a run stops before money past a cap is spent. |
| Memento | configuration snapshot on every run | A run stores the exact configuration it ran with, so it can be re-run, cloned or compared after the original is edited. |
| Template Method | `PipelineRun.run_producer` | Agents and aggregators share one prompt-building procedure; role, inputs and answer format vary by node. |
| Registry | `datasets/registry.py`, `fab_tools._SPECS` | Benchmarks, tasks and tools are looked up by id. |
| Repository | `batches.py`, `store.py`, `frontend/src/lib/configuration-storage.ts` | Load, save and list hide how runs and configurations are stored (JSON files, localStorage). |
| Producer–consumer | `batches.py` | Worker threads take questions from a shared queue; progress is saved after each. |
| Builder | `use-configuration-builder.ts` with templates | A configuration is assembled step by step from a template, then saved. |

---

## d. Software security design

| Concern | Design |
| --- | --- |
| API keys | Provider keys live only in `backend/.env` (git-ignored). The backend makes every provider call; keys never reach the browser. `/api/health` reports only whether a key is set. |
| Who can call the API | The backend accepts browser requests only from this machine's own origins (CORS limited to localhost and 127.0.0.1, any port). The app is designed to run locally and has no user accounts. |
| Spending | Every run has a $ cap; the run projects its total and pauses before going over. There are per-question caps, a per-day cap (`DAILY_BUDGET_USD`, kept across restarts), a daily run count and a minimum gap between runs. Paid runs need an explicit `confirm` flag (on by default, `REQUIRE_CONFIRM`). |
| Benchmark integrity | The task API strips ground-truth fields (FinQA program, steps, expected evidence, tables) before a task reaches the browser. FAB data is pinned to one commit and checked against a SHA-256 hash. |
| Input validation | All request bodies are validated by Pydantic models (types and ranges, e.g. `passes` 1–10, `concurrency` 1–8). Unrunnable configurations are rejected before any model call. |
| Tool safety (FAB) | Page fetching accepts only http(s) URLs; document keys are sanitised; downloads are size-limited (12 MB). The calculator parses the expression and evaluates only whitelisted arithmetic nodes, never code (`runners/tools.py`). SEC requests carry an identifying User-Agent, as SEC requires. |
| Data on disk | Runs, spend and caches are plain files under `backend/data/` (git-ignored). No personal data is collected; τ-bench customers are synthetic. |
| Known gaps | No authentication: anyone who can reach the backend port on the machine can start runs. localStorage is per browser and unencrypted (it holds no secrets). |

---

## e. User interface design

The interface is built, so screenshots of the running app serve as the mockups. Pages: Overview,
Lab, Benchmarks, Configurations, Configuration builder, Configuration detail with run panel,
Agent prompts, Runs, Run detail, End-to-end run detail. Page-by-page features are in
`docs/feature-inventory.md`; the style rules the UI follows are in `docs/style-guide.md`.
