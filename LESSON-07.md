# Lesson 7: The AI research copilot

## What we build
| File | Job |
|---|---|
| `apps/kx_event_arb.cpp` | The C++ arbitrage engine as a command-line **tool**: one event → JSON |
| `py/kxp/agent/tools.py` | 5 **read-only** tools: `get_market`, `check_event_arbitrage`, `get_model_probability`, `search_documents`, `get_price_history` |
| `py/kxp/agent/schema.py` | `ResearchReport` (Pydantic) + the strict `submit_report` tool schema |
| `py/kxp/agent/copilot.py` | The loop: OpenAI Responses API ↔ our tools, max 12 steps, full trace |
| `py/kxp/agent/validate.py` | **Independent validation**: every number and citation checked against real tool output |
| `py/kxp/agent/evals.py` | Scores the agent on the spec's checklist (right tools, citations, no unsupported claims...) |
| `migrations/004_agent.sql` | `agent_runs` + `agent_steps`: every LLM call and tool call, with latency and tokens |

## How it fits together
```
question ─► LLM ─► "call get_market(KXFED-26MAR-H0)" ─► our Python ─► Kalshi REST
              ◄──────────── {"mid": 0.61, ...} ◄──────────────────────┘
          ─► "call check_event_arbitrage(KXFED-26MAR)" ─► C++ kx_event_arb ─► JSON
          ─► "call search_documents('settlement rules')" ─► pgvector (Lesson 6)
          ─► "call submit_report({...})" ─► Pydantic ─► validate.py ─► stored + shown
```

## What you learn
1. **Function calling.** The LLM never runs code. It *asks* for a tool by name with JSON arguments. Our code runs it and sends back the result tagged with the same `call_id`. The model only ever sees what we choose to give it.
2. **Structured output through a tool.** The final answer is a `submit_report` call with a strict schema, not free text. No parsing prose, and a malformed report goes back to the model with the error so it can fix it.
3. **Never trust the LLM's numbers.** `validate.py` replaces any market probability that doesn't match the live mid, removes citations to documents that were never retrieved, removes quotes that aren't in the text, and downgrades "arbitrage_candidate" if the C++ engine didn't find one. The LLM explains; code decides.
4. **Least privilege.** There's no order tool. Even a fully hijacked agent can only read. Trading lives in a separate service (Lesson 8) behind your approval.
5. **Tool errors are data.** A bad ticker returns `{"error": "invalid arguments..."}` to the model instead of crashing, and the model usually corrects itself on the next step. The test shows exactly this.
6. **Observability.** Every step is in `agent_steps`. When a report looks wrong, you can see which tool said what. Token counts let you track cost per question.
7. **Evals are rules in code.** Testing 4 standard questions after every prompt or model change catches regressions you'd never notice by reading a few answers.

## Trade-offs
| Picked | Not picked | Why |
|---|---|---|
| Our own ~100-line loop on the Responses API | OpenAI Agents SDK / LangChain | You see every step. The spec says add the SDK only when its tracing/guardrails add value; our tracer already covers what we need. |
| Report as a strict tool call | `text.format` json_schema | One mechanism (tools) for everything, and the report arrives as just another step in the trace. |
| Hand-written JSON schema + Pydantic | Pydantic's auto schema | Strict mode needs all fields `required` and `additionalProperties: false`, which Pydantic doesn't emit by default. |
| C++ engine via subprocess | A Python port / pybind11 bindings | Zero duplicated math. Subprocess adds ~50 ms per call, which is irrelevant next to LLM latency. pybind11 is the upgrade if that ever matters. |
| Rule-based evals | LLM-as-judge | Free, deterministic and explainable. Add an LLM judge later only for prose quality. |
| Model name from `KX_LLM_MODEL` | Hard-coded | Models change often. The default is the one OpenAI's current docs use (`gpt-6.3-astra`). Check https://platform.openai.com/docs/models and set yours. |

## Setup
You need the OpenAI key from Lesson 6 now (`source ~/.kalshi/env`). Optionally:
```
export KX_LLM_MODEL=gpt-6.3-astra        # or a cheaper model from the models page
```
```
cd ~/kalshi_lab && cmake -S . -B build && cmake --build build -j     # builds kx_event_arb
cd py && source .venv/bin/activate && pip install -r requirements.txt
python -m pytest -q                                                   # 17 tests, no API calls (scripted fake LLM)
```

## Run it
```
python -m kxp.collect --series KXFED --max-markets 50 && python -m kxp.rag.ingest --rules
python -m kxp.agent.copilot "Is KXFED-26MAR-H0 mispriced? Check arbitrage in its event too."
python -m kxp.agent.evals --ticker KXFED-26MAR-H0 --event KXFED-26MAR
psql postgresql://kx:kx@localhost/kalshi -c "SELECT step, kind, name, latency_ms FROM agent_steps ORDER BY id DESC LIMIT 15"
```
Use real tickers from `./build/kx_scan`. My examples are illustrative. Cost: a typical run is 5 to 8 model calls. Check `agent_runs.input_tokens` against your model's price.

## Questions
1. The LLM writes `market_probability: 0.58` but `get_market` said mid = 0.61. What does the validator do, and why not just trust the LLM?
2. Why is "no order tool" a stronger protection than a sentence in the instructions saying "never place orders"?
