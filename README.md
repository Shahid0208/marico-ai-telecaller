# Marico AI Telecalling Agent: Prototype

An AI sales agent that calls a General Trade retailer, verifies identity, recommends due products from purchase history, captures an order in Hinglish/English (and greets in all 10 dataset languages), validates every line against the mapped distributor's stock, offers one cross-sell, reads the order back and creates a structured order only after explicit confirmation.

## Submission documents
| Deliverable | File |
|---|---|
| Solution presentation (5 slides: architecture, tech stack, integrations) | [PDF](docs/presentation/Solution_Presentation.pdf) · [PPTX](docs/presentation/Solution_Presentation.pptx) |
| Scalability approach (3 slides: pilot → 5 lakh retailers, languages, geographies) | [PDF](docs/presentation/Scalability_Approach.pdf) · [PPTX](docs/presentation/Scalability_Approach.pptx) |
| Full write-up: architecture, business logic, impact, roadmap | [Markdown](docs/Solution_Document.md) · [Word](docs/Solution_Document.docx) |
| Transcripts of all 19 test scenarios | [docs/scenario_transcripts.md](docs/scenario_transcripts.md) |

Slides are generated from `tools/build_slides.py` (`pip install python-pptx reportlab`).

## Quick start

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt

python server.py                 # voice demo → http://localhost:8000 (Chrome/Edge for mic)
python cli.py R023               # text call in the terminal ('~' prefix = simulate unclear speech)
python call_plan.py              # today's prioritised call list → outputs/call_plan.csv
python run_scenarios.py          # all 19 Call_Scenarios → docs/scenario_transcripts.md
python -m unittest discover tests -v   # 31 tests
```

### Claude (LLM) mode
The agent uses Claude Opus 5.5 through the Anthropic API when credentials are available (`ANTHROPIC_API_KEY`, or `ant auth login`). Choose **Claude (LLM)** in the UI or run `python cli.py R023 --llm`. Without credentials, everything runs on the offline rule-based engine, and the UI falls back to it automatically with a notice. Optional: `MARICO_MODEL`, `MARICO_EFFORT` (default `low` for voice latency). LLM calls use the server-side refusal fallback (`fallbacks="default"`).

## Demo tips
* Retailers are listed in call-plan priority. **R001 Sharma Traders** (from the challenge script) is flagged *do-not-call*, so the call is blocked.
* Good demo retailers: **R023 Patel Agency** (Hindi, Parachute 500 ml stock only 11 → stock-constraint demo), **R064** (Saffola Gold cross-sell), **R019** (distributor D002 has Parachute Aloe Vera out of stock), **R016** (Malayalam greeting → English).
* Quick-reply chips under the input cover the surprise scenarios (box vs piece, language switch, complaint, discount, busy, DNC, wrong person …). Tick *Simulate unclear speech* for the low-ASR-confidence case.
* The right panel shows the live order, retailer context (history appears only after identity is verified), records (callbacks, escalations, complaints, insights) and the guardrail event log.

## Layout
```
agent/data.py        workbook loader (the seam for DMS/OMS APIs) + stock reservation
agent/logic.py       when to call, what/how much to recommend, cross-sell, call plan
agent/order.py       OrderState guardrails, OMS order payload, output files
agent/session.py     one call: identity, context, actions, records
agent/nlu.py         Hinglish/English/Devanagari parsing: numbers, packs, units, intents
agent/rule_agent.py  offline dialogue manager (reference implementation)
agent/llm_agent.py   Claude tool-use agent bound to the same guardrails
agent/i18n.py        phrase templates, native-language greetings, speech codes
server.py            stdlib HTTP server + static/index.html voice UI
outputs/             call_plan.csv, orders.csv, calls.jsonl, callbacks/escalations/complaints/insights/do_not_call.jsonl
tests/               19 scenarios + illustrative flow + guardrails + LLM-guardrail tests (scripted model)
```

## Assumptions
* Quantities are in selling units; Saffola Gold/Active "N litre" = N × 1-litre packs (README rule). Box/peti/carton conversions are not in the master data, so the agent asks for pieces.
* Order value uses `Distributor_Billing_Price_INR`. Stock is the 2026-11-20 snapshot; confirmed orders reserve stock in-memory during a server run.
* Do-not-call in `Retailer_Preferences` is absolute. Purchase history is disclosed only after identity confirmation.
* All data and contacts are synthetic; no real calls are placed.
