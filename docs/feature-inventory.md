# Feature inventory (raw data for user stories)

Everything the Agent Evaluation app implements, as of 2026-11-30, taken from the code.
Frontend paths are under `frontend/`, backend paths under `backend/`. Endpoints are from
`frontend/src/lib/api.ts` and `backend/app/main.py`.

## Users (from PRODUCT.md)

| Role | Who | Needs |
| --- | --- | --- |
| Team member | WPI MQP students building and running the evaluation | Configure architectures, run benchmarks, read traces, fix grading/dataset problems; speed and honest numbers |
| Sponsor reviewer | MassMutual | Which architecture fits which task, and whether multi-agent is worth its cost; the answer at a glance, evidence one click away |
| Report reader | WPI advisors and report readers | Defensible findings: how each number was produced, sample size, uncertainty |

Headline question the product answers: when is a multi-agent LLM architecture better than a single
agent, and is it worth the extra cost and time?

## Facts that affect how features should be described

- Configurations and agent prompt presets are stored only in the browser (localStorage keys
  `massmutual-agent-configurations-v1` and `massmutual-agent-presets-v1`). The backend only sees a
  configuration as a snapshot sent with each run.
- The `/compare` route shows the Lab (`src/views/lab.tsx`). The sidebar calls it "Lab".
- The builder is click-based. There is no drag-and-drop canvas (React Flow code exists but is unused).
- Benchmarks: FinQA (1,147 test questions), τ-bench retail, τ²-bench retail (114 tasks), FAB v2.1
  public split (27 questions).
- Architectures: single agent, prompt chain, routing, parallel (controller + workers + aggregator),
  evaluator-optimizer, autonomous agent with tools, custom layouts.

---

## 1. Cross-cutting UI

- Sidebar: Overview, Lab, Benchmarks, Configurations, Agent prompts, Runs; active item highlighted
  (`src/components/app-sidebar.tsx`).
- Collapsible sidebar; slide-in sheet on mobile; Cmd/Ctrl+B toggles; state kept in a cookie
  (`src/components/ui/sidebar.tsx`).
- Header shows the current section (`app/app-shell.tsx`).
- Theme toggle Light → Dark → System, saved in localStorage, follows OS in System mode, no flash on
  load (`theme-toggle.tsx`, `src/hooks/use-theme.ts`, `app/layout.tsx`).
- Loading skeletons on Overview, Lab, Runs, run detail, end-to-end run page.
- Error states with "Try again" on Overview and Lab.
- Empty states that point to Configurations (Overview, Lab, Runs, insights, run panel).
- "Not found" pages with Back for configuration, run and end-to-end run.
- "How this works" popover: what a pass means per benchmark, cost per correct answer, n and 95%
  interval, the architectures (`compare.tsx`).
- Responsive layout; wide tables scroll sideways; Lab chart resizes.
- Respects reduced-motion; aria labels on chart points, tab roles, focus return on panel close.

## 2. Overview page (`/`, `src/views/dashboard.tsx`)

Endpoints: `GET /api/overview`, `GET /api/batches?limit=200`, `GET /api/health`.

| Feature | Detail |
| --- | --- |
| Remaining daily budget | "$X of today's $Y left" in the header |
| Run an evaluation | Button to `/configurations` |
| Headline per task | FinQA, τ²-bench, τ-bench, FAB: best single agent vs best multi-agent accuracy, scored on the questions both ran; line such as "single agent cost about a third as much" |
| Comparison honesty | Fallbacks: no multi-agent run yet / no single-agent run / different questions / unfinished run (with link); hover "About N more questions would settle it (~$X)"; FAB "approximate grading" note |
| Click a number | Opens the run in a side panel |
| Discover insights: best architecture | Ranked pass-rate bars with 95% ranges, tie/overlap verdict |
| Discover insights: cost-efficiency | Scatter of cost per correct answer vs accuracy with Pareto frontier |
| Discover insights: speed | Median time bars with 95th percentile |
| Discover insights: reliability | Table of pass^k (k = 2, 3, 5 selectable) and output/execution consistency (`GET /api/metrics/repeatability`) |
| Discover insights: multi vs single | Diverging bars vs single-agent baseline; different-model bars pale |
| What changed | Recent end-to-end runs: accuracy or progress, points change vs previous run, why unfinished; link to each run |
| Needs attention | Unfinished runs (open / hide), too-close comparisons ("Settle it"), not-comparable comparisons |
| Settle it | Shows plan (extra questions, which side, est. cost) via `POST /api/overview/settle` confirm=false; "Run it" starts top-up runs (confirm=true); shows progress, reloads when done |
| Hide from Overview | Hide a configuration (`POST /api/overview/hidden`); footer "N hidden · Show all"; hidden configs and top-ups excluded from rankings |
| Auto-refresh | Every 4 s while runs or top-ups are in progress |
| Side panel | Config, architecture, model, benchmark, size × passes, date; rate + 95% interval; delta vs single agent (same model and n only); one square per question; consistency across passes (right every pass / flipped / wrong every pass); cost per correct, cost vs cap, p50/p95, tokens, errors; why not ranked; links to full run and configuration |

## 3. Lab (`/compare`, `src/views/lab.tsx`)

Endpoints: `GET /api/lab/problems`, `GET /api/lab/runs?benchmark=`, `GET /api/lab/diff?a=&b=`,
`GET /api/lab/steadiness?batch=`.

| Feature | Detail |
| --- | --- |
| Task tabs | Financial calculation, Customer service with tools, Customer service, Finance research |
| Link reproduces the view | Task, both runs and target kept in the URL |
| Lead problem | With nothing chosen: biggest problem as a large figure ("6 of 25 wrong", "3 inconsistent", "Too close to call", unfinished) + "Look into it" |
| Problems list | Failures, flaky questions, too-close and unfinished runs; 3 shown then "Show all"; click opens the pair |
| Compare any two runs | Before/After pickers, Swap, Clear; "before" auto-chosen (same config's previous run, else best of other architecture, else run sharing most graded questions) |
| Verdict sentence | e.g. "X is more accurate than Y", "Just as accurate, and 30% cheaper", "scored lower, but too close to call"; accuracy change in points; cost and time trade-off; real / too close (questions and cost to settle) / no difference |
| Fairness | Compares only questions both runs graded; too few shared → "can't be compared fairly" |
| Trade-off map | Scatter of every run: cost per correct (log/linear) vs accuracy; circle = single, square = multi; hollow = unfinished; small test runs (<10 questions) drawn smaller and never "Most accurate"; hover tooltip; click menu "Compare from/to this" |
| Set a target | Minimum accuracy and maximum $ per correct; target area shaded; saved in URL and browser |
| What changed | Setup differences before → after; steps added/removed; long prompt diffs side by side; same setup = "run-to-run variation"; shows the sent system prompt / run settings when the saved config didn't change but the setup did |
| Fixed / Broke | Questions that flipped, both answers, links to before/after traces; counts still right / still wrong |
| How steady a setup is | Pools every run of the identical setup: questions tried, tries per question, pass^3, right every time / sometimes / never, list of mixed questions |
| Setup identity | Runs pool only if benchmark, configuration contents, mode, models, sent system prompt, tool scope and FAB filing-read allowance all match (`backend/app/lab.py` `setup_key`) |
| All configurations | Latest complete run per configuration: pass rate (Partial Credit for FAB), 95% Wilson range, n × passes, $ per correct, p50–p95; best highlighted; not-ranked reasons; coverage grid configurations × benchmarks |

## 4. Benchmarks page (`/benchmarks`, `src/views/benchmarks.tsx`)

- One card each: τ-bench Retail, τ²-bench Retail, FinQA, Finance Agent Benchmark.
- Static descriptive copy (role, structure, description, checker, example use case) from
  `src/data/evaluation-mock.ts`.
- Live from `GET /api/datasets`: task count, version, scoring type (automatic pass/fail, rubric
  partial credit, not auto-scored), status (ready / data not installed / backend offline / checking).
- Links: "Rank architectures" (Lab for that task), "Run a configuration on it" (only when ready).
- Animated line-art figure per benchmark that reacts to the pointer (decorative).

## 5. Configurations (`/configurations`, `src/views/configurations.tsx`)

- "New Configuration" card.
- Card per saved configuration, newest first: name, description, architecture badge, pipeline as a
  stepper (first 8 steps + "+N more"), agent steps with model, model count, last updated, Open,
  Delete (with confirm).
- One-time migration of all saved configurations to the cheapest Claude model.

## 6. Configuration builder (`/configurations/new`, `/configurations/[id]/edit`)

Files: `src/views/configuration-builder-page.tsx`, `src/components/builder/*`,
`src/hooks/use-configuration-builder.ts`.

| Feature | Detail |
| --- | --- |
| Architecture templates | Single Agent, Prompt Chain, Routing, Parallel, Evaluator, Autonomous, Custom; switching keeps name and description |
| Fixed-architecture view | Layers as columns, click a node to select it |
| Prompt chain | Numbered agents, reorder up/down, add agent (max 6) |
| Routing | Add route (max 6); router selects one specialist |
| Custom layouts | Add layers (Orchestration, Agents, Tools, Aggregation); move left/right; remove (input/output locked); link two nodes into an edge (Esc cancels); edges list with remove |
| Add palette | Claude/GPT/Gemini agent, Router, Parallel Controller, Evaluator, Aggregator, Tool; click to add to the selected or first compatible layer |
| Provider and model per node | OpenAI, Anthropic, Google, Local; model dropdowns; control nodes can use "Same as first agent"; Local shows "not supported yet" |
| System prompt per node | Empty = the dataset's default prompt |
| Router settings | Routing instructions, fallback route, live prompt preview |
| Specialist settings | Role preset (applies defaults), objective, instructions; route id and description; chain inputs (original task + previous step / all / none); output format (plain text / structured JSON); prompt template with {{variables}}; prompt preview |
| Tool node | Calculator or Context search |
| Evaluator node | Max rounds 1–6 |
| Generic agent node | "Start from a preset" + instructions |
| Delete node | Button or Delete/Backspace; required nodes locked |
| Save | Dialog with name (required) and description → detail page |

## 7. Configuration detail (`/configurations/[id]`) and run panel

- Header with name, description, architecture, model count, updated date, Edit.
- Pipeline sidebar: layers and node chips with role/route and provider/model.
- Status strip: API online, which providers have keys (OpenAI/Anthropic/Google), today's spend and run
  count vs maximum (`GET /api/health`).
- Toggle Single task / End-to-end.
- Single task: pick a benchmark (scored tag); task picker (first 30) with expected answer; search the
  whole benchmark on the server (debounced); shows the default system prompt and how chain/routing
  will run; Run (`POST /api/runs`); Classify (suggests a layout, roles, rationale); blocked when API
  offline, no provider key, no task, or daily limits reached; inline result (pass/fail, latency, cost,
  calls, model, trace, conversation, reasoning comparison, final and expected answer).
- End-to-end: benchmark (scored only), size (10/25/50/100/250/All), passes (1/2/3/5/10), $ spend cap
  (default from server); summary with result count, estimated cost from the last run, $ left today;
  "Run end-to-end" (`POST /api/batches`); latest run loads and polls every 1.5 s; previous runs history
  (`GET /api/batches?configuration_id=`).

## 8. Agent prompts (`/agent-prompts`, `src/views/agent-prompts.tsx`)

- Built-in presets: Researcher, Analyst, Verifier, Calculator, Customer Service Agent, Retail
  Operations Agent; "edited" tag when overridden. Custom presets list.
- New agent; editor fields: name (required), what it is for, objective, instructions, output between
  agents (plain text / structured JSON); prompt template with {{variables}} and live preview.
- Save (only when changed, with saved time), Reset to built-in, Delete custom (configurations keep
  their copy).
- Changes sync to other tabs and the builder's role dropdown.

## 9. Runs list (`/runs`, `src/views/runs.tsx`)

- Combined table of single runs (`GET /api/runs?limit=100`) and end-to-end runs
  (`GET /api/batches?limit=50`), newest first.
- Filter tabs with counts: All / Single runs / End-to-end.
- Columns: run id, when, config, benchmark (size × passes), model, result, cost, latency; live
  progress bar while running; polls every 2.5 s.

## 10. Single run detail (`/runs/[id]`, `src/views/run-detail.tsx`)

- Header with id, date, mode, link to parent end-to-end run or rerun parent.
- Outcome: Pass / Fail / Incomplete / Plan / Done.
- Tiles: config, benchmark, models, cost, latency, tokens, LLM calls, architecture, task.
- Question (or customer situation), errors/notes, chain/routing trace, expected answer, τ conversation,
  FAB rubric, FinQA reasoning comparison, final answer, raw output, classifier plan.
- Pipeline trace; system and user prompts.
- Clone & rerun: keep models or override every node with one model (`POST /api/runs` with
  `parent_run_id`, `model_override`); "Save as config" copies the run's configuration snapshot.

## 11. End-to-end run detail (`/runs/e2e/[id]`, `src/views/batch-detail.tsx`)

- Header: configuration, benchmark, size × passes, id, date. Buttons: Configuration (if in this
  browser), Hide/Show on Overview, CSV download, Run again (same snapshot, size, passes, budget).
- Polls every 1.5 s while running.
- Paused-for-budget banner: reason, Continue (raises cap to 2× the projection,
  `POST /api/batches/{id}/continue`), Stop here (`POST /api/batches/{id}/cancel`).
- Headline accuracy (Partial Credit for FAB); with several passes: range across passes, right every
  pass, right any pass, flipped questions.
- Progress, elapsed time, Stop.
- Outcome strip: square per question, or a pass matrix (row per pass with rate, cost, time); click
  jumps to the question.
- Tiles: cost (projected final while running), cost per correct answer (per completed conversation for
  τ), time per question (p95 "slowest tenth"), plus "Did not finish" (τ) / "All criteria met" (FAB) /
  "Calculation matched FinQA".
- Question list: filters All / Passed / Failed / Mixed / Errors with counts; search; 40 per page;
  row shows got vs expected, per-pass dots, "accepts either" for disputed FinQA labels, cost, time;
  expand for answer vs expected, rubric, notes, traces, "Open full run".
- Details: architecture, runner, models, questions run/skipped, spent vs cap, duration, start/finish,
  parallel workers, every-pass/any-pass, reliability pass^3 and consistency, tokens, p50/p95, stop
  reason.
- Outcomes panel: stacked passed/failed/error/skipped/pending, errors by reason, 3 most expensive and
  3 slowest questions.

## 12. Trace and result views (shared components)

- Pipeline trace (`run-trace.tsx`): numbered collapsible steps per node with kind (Agent, Router,
  Controller, Evaluator, Aggregator, Vote), model, tokens (with cached), cost, latency; decisions
  (route and why, controller strategy, evaluator verdict and feedback, vote tally); tool calls with
  arguments and results; parsed output; prompts.
- Chain/routing trace (`chain-trace.tsx`): step or router, role, model, latency, cost, status,
  objective, selected route and explanation, structured output preview, errors, prompts and usage.
- τ-bench conversation (`conversation-view.tsx`): official reward, database end state matches or not,
  how it ended, simulated customer model and cost, natural-language assertion checks with reasons,
  reference actions met, chat transcript with tool calls, database changes diff vs reference.
- FAB rubric (`fab-rubric.tsx`): Partial Credit %, criteria met, failed must-pass and hedging notes,
  per criterion: met, must pass, judge votes and reason, severity weight; disclaimer that it
  approximates the official jury.
- FinQA reasoning comparison: agent's steps, program and result vs FinQA's reference steps, program
  and result; execution/operations match pills; expected evidence.

## 13. Running and budgets (backend)

| Feature | Detail (file) |
| --- | --- |
| Single run | `POST /api/runs`; confirm required when `REQUIRE_CONFIRM`; preflight rejects unrunnable configs before spending (`main.py`, `runners/dispatch.py`) |
| End-to-end run | Deterministic sample of a benchmark, optional several passes, concurrent questions, background thread (`batches.py`) |
| One end-to-end run at a time | A second start returns 409 |
| Run cap | Per-run $ cap (default `RUN_BUDGET_USD` $1); projects the total after a few results and pauses before going over; Continue or Stop |
| Per-question cap | e.g. FAB $0.30 per question (`FAB_MAX_RUN_COST_USD`), max LLM calls per question |
| Daily cap | `DAILY_BUDGET_USD`, survives restarts; max runs per day; minimum seconds between runs (`spend_guard.py`) |
| Resume / cancel | `POST /api/batches/{id}/continue`, `/cancel` |
| Top-up runs | Extra questions to settle a too-close comparison; never ranked on their own (`overview.py`) |
| Default model | Cheapest Claude (Haiku 5.5) everywhere |
| Providers | Anthropic, OpenAI, Google (OpenAI-compatible); key status in `/api/health` |

## 14. Benchmark harnesses (backend)

- FinQA: one answer per question, graded numerically (see 15).
- τ-bench and τ²-bench retail: the official packages run the environment, tools and simulated
  customer; our configuration answers each turn (`benchmarks/tau_retail.py`, `tau2_retail.py`,
  `conversation.py`). Single agent, routing (router picks a specialist once) and prompt chain (earlier
  steps write private notes, last step speaks) are supported.
- FAB v2.1: research tools for every agent (`benchmarks/fab_tools.py`): SEC EDGAR full-text search and
  filing lists (free, instead of sec-api.io), page fetch into a per-run document store, retrieval
  (an LLM reads the relevant parts of a saved filing), calculator; web search with `TAVILY_API_KEY`,
  price history with `TIINGO_API_KEY`. Data pinned to commit 25b6cab with SHA-256 check; 27-question
  public split only.
- Pipeline engine (`runners/pipeline.py`): one engine for all layouts: sequential chains, router →
  one agent, parallel controller → workers concurrently → aggregator, evaluator loops with revision
  rounds, tool loops, majority vote when several outputs reach the end.

## 15. Grading and metrics (backend)

| Feature | Detail |
| --- | --- |
| FinQA grader | Tolerant numeric match: units (thousand/million/billion), percent forms, signs, brackets, rounding slips, number formatting; reads a bare number in the unit the question asks for; accepts the written answer when the label contradicts the program (flagged "label disputed") (`datasets/registry.py`, `runners/execute.py`) |
| FinQA reasoning check | Parses the model's program and compares operations with FinQA's (`datasets/finqa_program.py`) |
| Free re-grading | `npm run regrade:check` / `npm run regrade` re-grades stored FinQA answers without model calls, backs up data first (`scripts/rescore_finqa.py`) |
| τ grading | Official evaluators: database end state, required outputs, reference actions, natural-language assertions |
| FAB grading | Each rubric criterion pass/fail by an LLM judge (default one Haiku 5.5, `FAB_JUDGE_MODELS` for more, majority vote); hedged answers fail; Partial Credit (0 if a must-pass fails, else severity-weighted share) and All-Pass; labelled as not comparable with the official leaderboard (`benchmarks/fab_grading.py`) |
| Accuracy intervals | 95% Wilson intervals |
| Ranking rule | A run is ranked only if it finished every question given and covered at least 10 |
| Fair pairing | Comparisons use only questions both sides graded |
| Reliability | pass^k over all stored executions of the same setup (Yao et al. 2024) (`metrics.py`) |
| Consistency | 0.7 × output consistency (normalised final answers agree; τ: database end state; FAB: criteria met) + 0.3 × execution consistency (tool/operation sequence and argument similarity) |
| Cost per correct answer | Total cost / correct answers; latency p50 and p95 |
| Setup identity | Same setup = same benchmark, configuration contents, mode, models, sent system prompt, tool scope, FAB filing-read allowance (`lab.py`, `metrics.py`) |

## 16. Cost and efficiency engineering

- Prompt caching: system prompt, tool list and task prompt cached; tool loops cache their growing
  history; one-shot prompts not marked (no cache-write surcharge) (`llm.py`).
- τ-bench conversations cache the policy and history each turn; prompt-chain notes sent after the
  conversation so the cache survives (`llm_turn.py`, `conversation.py`).
- FAB filings cached on disk after first download (`data/cache/sec/`).
- FAB filing reads limited to the most relevant passages (BM25-style ranking, `FAB_RETRIEVAL_CHARS`,
  default 100,000 characters).
- FAB prompt chains: first stage researches, later stages work from its notes (calculator only).
- Measured on 10 FAB questions: $0.091 → $0.029 per question, median 106 s → 80 s.
- FAB answers can no longer end mid-sentence: the last research round tells the agent to answer now,
  FAB calls get 16,000 output tokens (`FAB_MAX_OUTPUT_TOKENS`), and an answer still stopped by the
  limit is flagged on the trace and in the run note.
- Spend shown per run, per question and per step; cached token counts recorded.

## 17. Setup and operations

- `python setup.py` / `npm run setup`: checks Git/Node/npm, creates Python 3.12 venv via uv,
  installs requirements incl. official tau_bench and tau2 packages, creates `.env` from the example
  and adds new settings to an existing `.env` (never keys), downloads benchmark data, installs frontend
  packages; safe to rerun; Windows/macOS/Linux, no admin rights; `setup.bat`/`setup.sh` if no Python.
- `npm run dev` / `start.py`: runs setup if needed, stops a leftover copy of the app, picks the next
  free port if 3000/8000 are taken, starts backend and frontend, Ctrl-C stops both.
- Backend downloads missing benchmark data on every start; `/api/health` lists which datasets exist.
- Backend accepts the frontend from any localhost port (CORS).
- Windows-safe auto-reload of the backend on code changes (`scripts/serve.py`).
- `npm run datasets` re-downloads data.

## 18. Known limitations

- Configurations and presets live in one browser only; not shared between machines or people.
- No drag-and-drop builder; no temperature, max-tokens or concurrency controls in the UI; layers
  can't be renamed.
- "Local" provider is selectable but cannot run.
- Benchmarks page descriptions are static copy.
- Some builder and run panels have white backgrounds in dark mode.
- In prompt chain and routing modes the palette shows only the GPT agent item, while "Add agent"
  adds Claude.
- FAB: only the 27 public questions; free EDGAR search instead of sec-api.io; price history and web
  search need keys (not configured so far); one-Haiku judge approximates the official three-model jury.
- FAB: 2 of 70 answers stored before 2026-11-30 were cut off (step limit or output limit). Fixed
  on 2026-11-30: a rerun of both questions gave 4 complete answers.

## 19. Implementation timeline

Rough timeline from the git history (63 commits, 2026-10-01 to 2026-11-30). Dates are commit
dates; "Who" is the commit author. Commit messages are short, so features are named from the files
each commit added or changed.

| Dates | Phase | What was built | Who |
| --- | --- | --- | --- |
| 2026-10-01 | Project scaffold | React + FastAPI skeleton; first dashboard, configuration list, configuration editor and detail pages; sidebar | Vincent Grassi |
| 2026-10-01 | Move to Next.js | Frontend converted to Next.js (App Router) with Overview, Benchmarks, Compare, Configurations and Runs routes, first on mock data | Aditya Manoj Krishna |
| 2026-10-05 – 10-07 | Evaluation framework | Backend settings, dataset registry, single-run executor, spend guard (budgets), run history store, OpenAI client, API client; configuration run panel; run detail page; UI overhaul | Aditya Manoj Krishna |
| 2026-10-21 | Datasets and FinQA | Benchmark data download script; better FinQA evaluation | Vincent Grassi |
| 2026-10-26 | Builder | Architecture pipeline view, custom pipeline builder, provider and model lists (UI overhaul part 2) | Aditya Manoj Krishna |
| 2026-11-02 | Prompt chaining | Prompt-chain architecture and runner, chain trace view, FinQA program parsing and reasoning comparison, design doc | Vincent Grassi |
| 2026-11-03 | Pipeline engine | One engine for all layouts (chains, router, parallel workers, evaluator loops, tools, vote), multi-provider LLM layer, pricing, tools (calculator, context search), run trace view | Aditya Manoj Krishna |
| 2026-11-04 | Routing and end-to-end runs | Routing architecture and design doc (Vincent); end-to-end runs (batches) with run panel, results and detail page, run dispatcher, agent prompt presets page, calculator tool (joint) | Vincent Grassi, Aditya Manoj Krishna |
| 2026-11-09 – 11-11 | τ-bench and setup | τ-bench and τ²-bench retail with the official packages: conversation agent, per-turn LLM calls, conversation view; one-command `setup.py` and `start.py`; quickstart guide; npm scripts at the root; reliability fixes | Aditya Manoj Krishna |
| 2026-11-15 | Look and feel | Dark mode and theme toggle; new Overview page; hairline illustrations | Aditya Manoj Krishna |
| 2026-11-16 | Insights and grading | Interactive data exploration on the Overview ("Discover insights") and retail role presets for τ-bench (Vincent); FinQA grader refinements, free re-grading script, spot reruns, fixes for false failures (Aditya) | Vincent Grassi, Aditya Manoj Krishna |
| 2026-11-19 | Cost and reliability | Cost optimisation and budget fixes; reliability metrics (pass^k, output and execution consistency); FAB research tools, rubric grading and rubric view | Aditya Manoj Krishna |
| 2026-11-21 | FAB and Overview | Finance Agent Benchmark v2.1 integrated; Overview backend (needs attention, settle a too-close comparison, hide configurations); style guide | Aditya Manoj Krishna |
| 2026-11-22 | Lab and setup fixes | Lab replaces the Compare page (problems, compare two runs, trade-off map, targets, what changed, fixed/broke, steadiness across runs); FinQA unit-reading fix with re-grade; setup brings older installs up to date; CORS for any localhost port; leftover-copy stop | Aditya Manoj Krishna |
| 2026-11-30 | Cheaper and faster runs | FAB cost per question down 69% (smaller, better-ranked filing reads; filing cache; tool-loop caching; chain stages work from notes); τ-bench chain caching; Windows-safe backend reload; FAB cut-off answer fix; this feature inventory | Aditya Manoj Krishna |
