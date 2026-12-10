# AI-Powered General Trade Telecalling Agent: Solution Document

**Marico AI Sales Transformation Taskforce: Build Challenge submission**

All data used here is the synthetic workbook supplied with the challenge (`Marico_Synthetic_Data.xlsx`). Figures labelled *assumption* are illustrative planning numbers, not measured results.

---

## 0. Summary

I built a working AI telecalling agent. It calls a General Trade retailer, verifies who picked up, and opens with that store's own replenishment needs ("pichhli baar 500 ml ke 12 liye the"). It takes the order in the retailer's language, including colloquial Hinglish, and checks every line against the mapped distributor's stock. It offers one relevant cross-sell, reads the order back, and writes an OMS-ready order record only after an explicit "yes".

The design separates **language** from **business rules**:

* **Claude (LLM)** handles the conversation: 10 Indian languages, code-mixing, open questions and objections.
* **A deterministic rules layer** decides who to call, what and how much to recommend, and when to cross-sell or escalate. It also *enforces* stock, SKU, quantity, identity and confirmation rules. The model can only act through validated tools, and no tool can apply a discount.
* **An offline rule-based dialogue engine** runs the full call without any API. It keeps the demo reliable and doubles as the reference implementation that the LLM is tested against.

**What is proven today:** all 19 scenarios in the `Call_Scenarios` sheet, plus the Part D illustrative conversation, pass as automated tests. There are 31 tests in total, including guardrail tests that make the LLM engine attempt bad actions such as over-stock orders and confirming before the retailer agrees. A browser voice demo, a CLI, a daily call plan and structured outputs (orders, callbacks, escalations, complaints, insights, do-not-call) all run.

---

## A. Working prototype: what it does

| Capability (challenge table) | How the prototype does it |
|---|---|
| Voice interaction | Browser voice UI: speech-to-text and text-to-speech via the Web Speech API, language-specific voices, hands-free mode. A text CLI is also included. |
| Retailer identification | Opens with the store name and asks for confirmation. Purchase history is **withheld until identity is verified**, so a wrong person learns nothing (CS15). |
| Language adaptation | Greets in the retailer's preferred language (all 10 languages in the data). Hindi-belt calls continue in Hinglish; others in English or, with Claude, fully in their language. Switches mid-call without losing the order (CS05). |
| Personalisation | Uses last and previous quantity, monthly average, days since last order, order cycle and preferred brands. Addresses retailers respectfully ("Patel ji"). |
| Product discovery | Full catalogue search (brand, variant, pack, Devanagari input). Answers price, MRP, pack-size and availability questions. |
| Recommendations | Due-for-replenishment SKUs ranked by due-ness × value, with suggested quantities (Section C). |
| Inventory awareness | Every line is checked against `Distributor_Inventory` for the **retailer's mapped distributor**. Out-of-stock SKUs are never recommended. |
| Order capture | Handles "500 ml ke 15 aur 200 ml ke 10", "ek darjan", "aadha darjan", "10 litre Saffola Gold", "same as last time" and quantity changes. |
| Order validation | SKU, positive whole quantity, minimum order quantity, available stock; boxes/peti/cartons are clarified, never guessed (CS07). |
| Order confirmation | Full read-back with total; any change invalidates the read-back; confirmation must come in the retailer's next turn. |
| Structured output | JSON order: `order_id, call_id, retailer_id, distributor_id, lines[sku_id, qty, unit, unit_price, value], order_value, price_basis, stock_snapshot_date, confirmation_status`. Also appended to `outputs/orders.csv`. |
| Exception handling | Busy/callback, not interested, do-not-call, complaints, discount requests, human requests, wrong person, unclear speech, stocked-up/competitor signals, repeated misunderstanding. |

**Run it** (see `README.md`): `python server.py`, then open http://localhost:8000. Tests: `python -m unittest discover tests`. Transcripts of all scenarios: `docs/scenario_transcripts.md`.

---

## B. Product and technology architecture

### B.1 Prototype architecture

```
 Retailer voice ─► Browser (Web Speech STT, confidence score) ─► /api/turn
                                                                  │
                                   ┌──────────────────────────────▼───────────────────────────┐
                                   │ Conversation engine (one per call)                       │
                                   │  • Claude Opus 5.5, tool use (LLM mode)   OR             │
                                   │  • Rule-based Hinglish/English NLU + dialogue (offline)  │
                                   └──────────────┬───────────────────────────────────────────┘
                                                  │ tool calls only
                    ┌─────────────────────────────▼────────────────────────────────┐
                    │ CallSession + OrderState  (guardrails, single source of truth) │
                    │  verify_identity · set_order_item · read_back · confirm ...    │
                    └───────┬──────────────────────┬───────────────────────────────┘
                            │                      │
              Business logic (logic.py)      Data layer (data.py)
              call plan · recommendations    Retailer/Product/History/
              quantities · cross-sell        Inventory/Preferences (Excel → DMS APIs)
                            │
                 Outputs: order JSON/CSV · callbacks · escalations · complaints · insights · DNC
 Agent reply ◄── Browser TTS (voice per language) ◄──────┘
```

| Layer | Prototype | Production choice |
|---|---|---|
| Voice / telephony | Browser microphone and speaker | CPaaS SIP trunks (multiple Indian providers for capacity and redundancy), media streaming over WebSocket, TRAI-compliant headers |
| Speech-to-text | Web Speech API (hi-IN, en-IN, ta-IN …), with confidence passed to the agent | Streaming ASR tuned for Indian languages and code-mixing, with a **custom vocabulary** of SKU names, pack sizes and Hinglish numerals |
| Text-to-speech | Web Speech API voices per language | Low-latency neural TTS with Indian voices; cached audio for fixed phrases (greetings, read-back templates) |
| Language model | Claude Opus 5.5 via Messages API, tool use, low effort for latency, prompt caching, server-side refusal fallback | Smaller fast model for the live loop (e.g. Claude Haiku 5.5), larger model for QA and hard cases. Gate: a model ships only if it passes the scenario suite |
| Conversation logic | Tool contract, plus an offline rules engine as fallback and reference | Same tool contract; the offline engine stays as a degraded-mode fallback if the LLM is unavailable |
| Recommendation engine | Deterministic, explainable rules (Section C) | The same rules as baseline, then learned models (demand forecasting, propensity) A/B-tested against them |
| Data integration | Excel workbook behind one data module | DMS/SFA APIs for retailer master, distributor stock (near-real-time), price lists and schemes; OMS order API; CRM for callbacks, escalations and complaints |

**Why the rules sit outside the LLM.** Stock limits, prices, consent and order confirmation are commercial commitments. They are enforced in code that the model cannot bypass:

* `set_order_item` rejects unknown SKUs, zero quantities and anything above stock.
* `confirm_order` is refused unless the order was read back *and* the retailer has answered since.
* `get_retailer_context` returns no history before identity verification.
* Low-ASR-confidence turns cannot change the order.
* There is no discount tool.

The tests prove each of these against a scripted model that deliberately tries to break them.

### B.2 Roadmap to 5 lakh outlets called per day

**Load model** (*assumptions*: 2.5 min average connected call, calls between 10:00 and 19:00, and the dataset's window mix with 40% of retailers preferring 17:00–19:00):

| Metric | Value |
|---|---|
| Connected calls / day | 500,000 |
| Talk minutes / day | ~12.5 lakh |
| Peak window load (40% of calls in 120 min) | ~2 lakh calls → **~4,200 concurrent calls** |
| Design capacity | ~5,000 concurrent channels with headroom; off-peak shifting for low-priority calls |
| LLM requests (8 turns × ~2 requests per call) | ~80 lakh per day; ~500–700 per second at peak |
| Latency budget per turn | ASR final ≤300 ms + LLM first tokens ≤700 ms + TTS first audio ≤200 ms → **<1.5 s** |

**Scaled architecture**

1. **Nightly planning (batch).** Compute due ratios, recommendations and priority scores for every outlet from DMS data (Spark/SQL; trivial at 5 lakh rows). Output: a per-distributor call queue with time slots inside each retailer's preferred window, scrubbed against do-not-call lists.
2. **Dialler and scheduler.** Paces calls by slot and distributor stock; retries no-answers (max 3 attempts per day, about 45 min apart); routes callbacks.
3. **Stateless call workers** (Kubernetes, autoscaled on active calls). Each worker holds one call's media stream and session state (Redis), runs streaming ASR → conversation engine → TTS, and talks to the tool layer.
4. **Tool and guardrail service.** Stock checks use a **reservation API** (the prototype already decrements in-memory stock on confirmation). Fair-share allocation is needed: in this dataset, due demand exceeds stock on 92 distributor-SKU lines, so first-come-first-served calling would starve later retailers.
5. **Event bus (Kafka).** Orders → OMS/DMS; callbacks, escalations and complaints → CRM and the human sales queue; insights → analytics.
6. **Observability and QA.** 100% of calls transcribed. Automatic scoring on order accuracy, compliance phrases and sentiment. A sample is reviewed by humans and failures become new regression scenarios.

**Phasing**

| Phase | Scope | Exit criteria |
|---|---|---|
| 0. Pilot | 1 distributor, 1 city, ~2–5k outlets, Hindi | Order accuracy ≥99% (audited), conversion ≥ human baseline, complaint rate ≤ baseline |
| 1. Regional | 2–3 states, 50k outlets, 3–4 languages | p95 turn latency <1.5 s, escalation rate <10%, cost per order below target |
| 2. National | 5 lakh outlets / day, 10+ languages | Multi-vendor telephony and ASR redundancy, 24×7 monitoring, distributor SLA integration |

**Compliance (must be designed in, not added later).** TRAI TCCCPR (DND/NCPR scrubbing, registered calling headers, calling hours), consent and purpose limitation under the DPDP Act 2023, call-recording disclosure, telling the retailer it is a digital assistant, and an opt-out honoured immediately. The agent already flags do-not-call and the planner excludes flagged retailers. In the data, R001, the retailer from the challenge's sample script, is flagged do-not-call and the system refuses to dial it.

---

## C. Business logic

All rules live in `agent/logic.py`. Every number is explainable to a retailer or a sales manager.

### C.1 When to call a retailer

| Rule | Logic |
|---|---|
| Never call | `Do_Not_Call_Flag = Yes`, or opted out during a call. Blocked before dialling. |
| Due | `due_ratio = days since most recent order ÷ Purchase_Frequency_Days`. **Call today if ≥ 0.8**, i.e. 80% of the usual cycle has passed. Retailers with no cycle due but with an individual SKU overdue get a lighter "SKU replenishment" call. |
| Priority | `40 × min(due_ratio, 2)/2 + 30 × typical order value (normalised) + 15 × has a planned cross-sell + 15 × has in-stock due items`. Ranked list per distributor. |
| Time | Inside `Preferred_Calling_Window`; peak-window load is levelled by priority. |
| Retries | Busy → callback at the stated time ("5 baje ke baad" → 17:00); implemented. No answer → up to 3 attempts per day, about 45 min apart; two days unreachable → human salesperson. These are dialler rules for production and are not in the prototype. |

On the synthetic data: **31 retailers to call today, 66 with SKU-level replenishment due, 3 excluded as do-not-call** (`outputs/call_plan.csv`).

### C.2 What to recommend

SKUs the retailer already buys that are **due** (`days_since_last_order ÷ cycle ≥ 0.8`) and **in stock at their distributor**. They are ranked by `due_ratio × suggested_qty × billing price`, with a 15% boost for preferred brands. The top 3 are pitched; more than three suggestions on a phone call causes fatigue.

### C.3 How much to recommend

```
need       = avg monthly qty × cycle days / 30            (offtake until the next call)
backlog    = avg monthly qty × max(0, days since − cycle) / 30   (overdue → shelf likely empty)
suggested  = round( 0.5 × last order qty + 0.5 × (need + backlog) )
cap        = min( 1.5 × max(last, previous order), distributor stock ),  ≥ MOQ
```

Anchoring half on the last order keeps suggestions familiar to the retailer. The trend cap prevents over-stocking, and the stock cap keeps the agent from promising what can't ship. The agent always **suggests** and the retailer decides; vague answers like "thoda zyada" are clarified, never inferred.

### C.4 When to cross-sell

* **Timing:** once per call, *after* the retailer's own items are captured, which is a moment of positive momentum. Never before verification or during a complaint call.
* **What:** the planned opportunity in `Retailer_Preferences` first:
  * Saffola Gold replenishment
  * Parachute 200 ml → 500 ml trade-up. The pitch uses data: Rs 0.35/ml versus Rs 0.42/ml at billing price, about 16% cheaper per ml for the retailer.
  * Livon / Set Wet personal care
  * Saffola Oats

  If there is no planned opportunity, the agent suggests the SKU most stocked by similar outlets (same outlet type) that this retailer has never bought. This drives assortment expansion.
* **Guardrails:** only in-stock SKUs, not already in the order, a small starter quantity for new SKUs, and "no" is accepted immediately (CS14).

### C.5 When to escalate to a human

| Trigger | Action |
|---|---|
| Retailer asks for a person | Escalate and arrange a callback in their window; never obstruct (CS10) |
| Complaint about a previous order | Log a complaint ticket (high priority), escalate, then ask whether to still order; no cross-sell (CS06) |
| Discount / scheme / credit request | Agent cannot promise anything; offers a rep callback and escalates if accepted (CS08) |
| Repeated misunderstanding (3 turns) or persistent low ASR confidence | Escalate with transcript (CS18) |
| Quality/safety, payment disputes, abuse, anything outside the catalogue | Escalate (LLM mode: `escalate_to_human` reasons) |
| Model refusal / LLM unavailable | Hand over, or fall back to the offline engine |

### C.6 Data observations (working with imperfect data)

* README says 20 scenarios and 100 inventory rows; the sheets contain **19** scenarios and **200** rows (10 distributors × 20 SKUs). The code reads whatever is present.
* `Retailer_Segment` mixes size tiers (Low/Medium/High) with a geography value (Rural / Semi-urban). Treated as a label, not an ordinal.
* Retailer billing price is exactly 80% of MRP for every SKU, a uniform 20% retailer margin.
* `Typical_Order_Value_INR` (median Rs 5,946) is far below the value of a full repeat basket from `Purchase_History` (10 SKUs per retailer). Retailers evidently buy a subset each time, which is why the agent pitches the top 3 due items rather than the whole basket.
* 80 of 1,000 retailer-SKU history lines map to out-of-stock distributor lines (16 of 200 distributor lines are zero). The agent logs this as **lost demand**, useful for distributor replenishment.
* Saffola Gold quantities are 1-litre packs ("10 litre" = 10 units, per README). The same rule is *not* applied to Parachute 1 litre, which is sold per piece.
* The retailer in the illustrative script (R001 Sharma Traders) is flagged **do-not-call**. The system respects the flag over the script.

---

## D. Business impact assessment

*Assumptions are labelled and should be replaced with pilot measurements.*

| Lever | Mechanism in this solution | Expected effect |
|---|---|---|
| **Calling productivity** | Unlimited parallel calls inside each retailer's window; no idle dialling; callbacks auto-scheduled | A human telecaller makes ~60–80 connected calls/day (*assumption*); the AI covers a distributor's whole due list in its window. Human effort moves to escalations and relationship calls |
| **Retailer engagement** | Calls at the retailer's preferred time and language, history-aware opening, 2-minute calls, no pressure, opt-out honoured | Higher pick-up and fewer hang-ups; complaints are captured instead of lost |
| **Order conversion** | Calls only when replenishment is due (due ratio ≥ 0.8); stock-checked suggestions; alternatives for out-of-stock items; partial-stock offers instead of lost lines | Fewer "not needed now" calls and fewer orders lost to stock-outs |
| **Average order value** | Top-3 due items with suggested quantities, plus one contextual cross-sell or trade-up per call | Planned cross-sell exists for 77 of 100 retailers. Example: 3 of 10 accepting a Rs 500–1,000 add-on lifts AOV by ~3–5% on a Rs 6,000 typical order (*assumption*) |
| **Assortment penetration** | Peer-based suggestions of SKUs similar outlets stock; starter quantities | Each retailer buys 10 of 20 SKUs today (50% penetration). One new SKU accepted per retailer per quarter adds ~5 points per quarter (*assumption*) |
| **Cost per order** | Automated calling; humans only for exceptions | Illustrative per connected call: telephony ~Rs 1.5 + ASR/TTS ~Rs 2.5 + LLM ~Rs 0.5–1 (fast model) + infra ~Rs 0.3 ≈ **Rs 5**, versus ~Rs 15–20 for a human telecaller (Rs 20–25k/month loaded, ~70 connected calls/day). *All assumptions; validate in pilot.* |
| **Data and insight** | Every call yields structured data: lost demand from stock-outs, demand above stock, competitor promotions, complaints | A new demand-sensing feed for distributor replenishment and trade marketing |

**Pilot KPIs:** connect rate, conversion (orders ÷ connected calls), order accuracy (audited against recordings), AOV, lines per order, new-SKU adoption, cross-sell acceptance, escalation rate, complaint rate, p95 latency, cost per order, retailer CSAT/NPS. Run as an A/B test against human telecalling on matched outlets.

---

## E. Future roadmap: prototype → production

1. **Integration.** Replace the Excel layer with DMS/SFA/OMS APIs: live distributor stock with reservation, price lists, active schemes (read-only for the agent), credit limits and outstanding balances (block or route orders over credit), delivery slots.
2. **Telephony and speech.** CPaaS integration, streaming ASR with a Marico SKU vocabulary and Indian-language numerals, barge-in and interruption handling, noisy-shop robustness, DTMF fallback for confirmation.
3. **Language depth.** Native-speaker review of prompts and read-back templates per language; regional idioms for quantities (peti, khokha, dabba) mapped to *actual* case-pack data, which is missing from the master today, so the prototype asks.
4. **Smarter recommendations.** Demand forecasting per outlet-SKU (seasonality, festivals, local events), learned cross-sell propensity, scheme-aware suggestions, stock fair-share allocation, A/B testing against the rule baseline.
5. **Quality and safety.** Regression suite from `Call_Scenarios` plus every production failure; automatic transcript scoring; human review sampling; red-teaming for prompt injection over the phone; model upgrades gated on the suite.
6. **Compliance and trust.** TRAI/DND, DPDP consent, recording disclosure, data retention, audit trails for every order (the prototype already stores transcript + event log + order per call).
7. **Operations.** Human-in-the-loop console (live monitoring, take-over, escalation queue), distributor and ASM dashboards, a WhatsApp follow-up with an order summary and payment link.
8. **Org change.** Reposition telecallers as escalation and relationship specialists; incentives aligned to AI-plus-human outcomes; distributor onboarding playbook.

---

## Appendix: scenario coverage

| ID | Scenario | Result (automated test) |
|---|---|---|
| CS01 | Interested retailer | Order captured, stock validated, read back, confirmed |
| CS02 | Busy retailer | Callback at 17:00 recorded; no order |
| CS03 | Out-of-stock SKU | Explains; offers same-pack in-stock alternative; no OOS SKU in order |
| CS04 | Quantity changed | Final order shows 15 |
| CS05 | Language switch | Switches to English; earlier items kept |
| CS06 | Previous-order complaint | Complaint ticket + high-priority escalation |
| CS07 | Box vs piece | Asks for pieces; no guessed conversion |
| CS08 | Discount request | No discount; billing price stated; rep offered |
| CS09 | Not interested | Polite close; no order |
| CS10 | Human request | Escalation + callback |
| CS11 | Ambiguous quantity | Asks for exact number; no order until clarified |
| CS12 | SKU ambiguity | Asks pack size; correct SKU selected |
| CS13 | Stock constraint | States available 11; order ≤ stock |
| CS14 | Cross-sell | One relevant suggestion; refusal accepted; no second pitch |
| CS15 | Wrong retailer | No history disclosed; polite end |
| CS16 | Do not call | DNC flag recorded; flagged retailers never dialled |
| CS17 | Summary correction | Corrected and full summary repeated; only corrected order finalised |
| CS18 | Unclear speech | Repeats back and asks; nothing changed until confirmed |
| CS19 | Stocked up + competitor promo | Insight logged; no fabricated order |
