# Disruption Desk

A learning-oriented, offline-first multi-agent logistics disruption simulator. It combines a reproducible Indian transport network, SQLite shipment ledger, NetworkX routing, LangGraph orchestration, safety gates, a deterministic MockLLM, evaluation benchmark, and Streamlit control room.

## Quick start (Python 3.11)

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env                 # optional; mock is already the default
make seed                            # create data/world.db
make test                            # all tests run offline
make eval                            # 3-run MockLLM pipeline check, not performance
make eval-real                       # strict real-provider run; requires .env config
make app                             # http://localhost:8501
```

Remote clients are optional and swappable through `LLM_PROVIDER=mock|gemini|groq|ollama`. MockLLM uses deterministic local output; tests never require credentials or network access. Gemini and Groq SDKs are included in `requirements.txt`; set the corresponding key in `.env`. Ollama uses `OLLAMA_BASE_URL` and `OLLAMA_MODEL`. Runtime calls retry transient rate limits and safely fall back; `make eval-real` is strict and aborts rather than reporting fallback output as a real-provider run. Real calls are paced by `LLM_CALL_DELAY_SECONDS` (default 1.2 seconds). The LLM judges alert credibility, prioritizes shipments, selects among Python-generated plans, and negotiates offers. Python independently validates options, budgets, capacity, approvals, and verification. `make eval-real` is the real model decision benchmark; MockLLM is deterministic and offline.

## Architecture

```mermaid
flowchart LR
  Feed[Evidence-rich event feed] --> Monitor[LLM Monitor: credibility judgment]
  Monitor -->|Python verified-only gate| Impact[Impact Analyst: rank shipments]
  Impact --> Planner[Python NetworkX options + LLM priority/selection]
  Planner -->|Python option/budget/capacity validator + one retry| Negotiate[LLM Negotiator: max 3 rounds]
  Negotiate --> Gate[Supervisor: budget, capacity, approval]
  Gate -->|approved| Comms[Customer email + incident report]
  Gate -->|pending/rejected| Human[Human review / replan]
  World[(SQLite world)] --> Impact
  World --> Planner
  World --> Negotiate
  Gate --> Trace[JSONL agent traces]
  Trace --> UI[Streamlit dashboard]
  Score[Evaluation + baseline] --> CSV[results/scorecard.csv]
  CSV --> UI
```

## Build sequence

1. **World:** `make seed` creates the deterministic SQLite network and shipment universe.
2. **Agents:** Monitor → Impact Analyst → NetworkX Planner → Carrier Negotiator → Comms are coordinated by Supervisor.
3. **Tests:** `make test` validates world invariants, agent behavior, safety gates, and offline fallbacks.
4. **Evaluation:** `make eval` runs all scenarios and updates the CSV scorecard.
5. **Dashboard:** `make app` opens the Streamlit incident room with routes, alerts, approvals, traces, and scores.
6. **Docker:** `docker compose up --build` packages and starts the dashboard.

## Project guide

- `disruption_desk/seed_data.py` creates the seeded 15-city world, multimodal edges, 200 shipments, six carriers, and four depots.
- `disruption_desk/world.py` provides SQLite access and closure-aware NetworkX route lookup.
- `disruption_desk/llm.py` contains the single provider facade, deterministic MockLLM, and defensive JSON parsing.
- `disruption_desk/agents/core.py` implements Monitor, Impact Analyst, Planner, Carrier Negotiator, Comms, plus structured JSONL logging.
- `disruption_desk/agents/supervisor.py` wires Monitor and Impact Analyst in LangGraph, validates LLM-selected option IDs against routes/budget/capacity, retries a rejected plan once, and enforces approvals.
- `scenarios/` contains ten main scenarios plus five held-out cases in `scenarios/heldout/`; all IDs reference generated world records.
- `disruption_desk/evaluate.py` runs scenarios and writes the scorecard; `baseline.py` exposes the intentionally naive comparison baseline.
- `disruption_desk/dashboard.py` is the Streamlit control room.
- `tests/` exercises the world, agents, safety, benchmark and fallback behavior.

Each agent record in `logs/run_<id>.jsonl` contains its input, brief reasoning, output, estimated token count, and latency in milliseconds. Use `RunLogger(log_dir=...)` to keep test runs outside the repository.

## Benchmark results and honest interpretation

`make eval` runs three repetitions of all 10 main and 5 held-out scenarios across three policies: `agent`, `llm_off` (same guarded pipeline with rule-first options), and `baseline` (cheapest-carrier rule without the agent safety filters). MockLLM is a deterministic **pipeline check, not a performance claim**. It writes a run-level CSV with `scenario,set,policy,llm,run,valid_saved_pct,sla_pct,cost_vs_ideal,bad_decisions,tokens,latency_s`, plus mean/min/max and trace-linked failure examples in `results/summary.md`. `valid_saved_pct` is the share of shipments saved with no budget, capacity, SLA, or approval violation. Benchmark execution explicitly approves flagged actions; pause/reject behavior remains separately tested.

`make eval-real` requires a real provider in `.env` (`LLM_PROVIDER=gemini|groq|ollama`, plus provider key/endpoint/model). It performs the same repetitions for agent, LLM-off, and baseline, with retry/backoff on rate limits and a delay between real calls. It refuses to silently score MockLLM fallbacks. A successful real run labels rows with provider/model. Tokens are approximate trace-text estimates, not billing telemetry; `cost_vs_ideal` is simulated spend divided by scenario `ideal_outcome.max_cost_inr`.

### Real-LLM results

| Set | Policy | Provider / model | Run date (UTC) | `valid_saved_pct` | SLA % | Cost / ideal | Bad decisions |
|---|---|---|---|---:|---:|---:|---:|
| Main (10 × 3) | Agent | Not configured | 2026-12-11 (attempted; no run) | N/A | N/A | N/A | N/A |
| Main (10 × 3) | LLM-off | Not run with real provider | 2026-12-11 | N/A | N/A | N/A | N/A |
| Main (10 × 3) | Baseline | Not run with real provider | 2026-12-11 | N/A | N/A | N/A | N/A |
| Held-out (5 × 3) | Agent | Not configured | 2026-12-11 (attempted; no run) | N/A | N/A | N/A | N/A |
| Held-out (5 × 3) | LLM-off | Not run with real provider | 2026-12-11 | N/A | N/A | N/A | N/A |
| Held-out (5 × 3) | Baseline | Not run with real provider | 2026-12-11 | N/A | N/A | N/A | N/A |

No MockLLM result is presented here as a real-LLM result. Configure `.env` and run `make eval-real` to populate this table from `results/summary.md`. The current sandbox has no provider key or endpoint configured, so reporting real-LLM numbers would be fabricated.

The held-out set includes two binding-budget cases, two false carrier-capacity claims, conflicting verified/unverified alerts, and a four-event cascade. The budget trade-off test confirms that no policy run can save all affected shipments under those budgets. Treat “saved” as an accepted simulated assignment, not proof of delivery. Baseline is a low-fidelity counterfactual that selects the cheapest nominal carrier remaining after reported strikes, acts on alerts without source verification, and ignores budget limits; its high save rate can include unsafe/over-budget assignments. It is not a production-quality comparator. See `results/summary.md` for repeated mean/min/max, baseline comparison, and trace-linked failures.

## Safety behavior

An action costing more than ₹50,000 or touching a premium customer is not executed without an explicit decision in the supervisor call. Rejections discard the proposal and try alternatives; if no option is acceptable, the shipment remains unassigned. Capacity comes from carrier database rows, the scenario budget is cumulative, and unverified events never close a route. The dashboard presents review controls and agent traces for inspection.

## Docker

```bash
docker compose up --build
```

The app listens on port 8501. The container runs the deterministic benchmark world and can be configured with environment variables; no paid service is required.
