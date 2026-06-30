# EquiTie Relationship Manager Bot — 6-Month Build Roadmap

**Premise:** A full relationship-manager bot inside the EquiTie iOS investor app. It does much of what a human RM does today — not just Q&A, but proactive nudges, document handling, onboarding, reporting, and drafting comms — while keeping humans in the loop for judgment calls.

---

## Scope and Capabilities

### The bot handles

**Reactive (investor-initiated):**
- Portfolio Q&A (the prototype, production-hardened)
- Fee and capital call status queries
- Document retrieval: "send me my latest statement", "where is my K-1?"
- KYC status and outstanding document requests

**Proactive (bot-initiated):**
- Capital call reminders: 14 days out, 7 days out, 1 day out — with amount, deal, and payment instructions
- Fee payment reminders (Upcoming and Overdue)
- Distribution notifications: "Your Helianthe exit proceeds of £X have landed"
- Down-round marks: "Qubrium has been marked down 38% — here's what that means for your position"
- New deal opportunities: if the RM has flagged an investor as eligible, the bot surfaces the deal with a personalised introduction

**RM-assist (internal):**
- Draft investor update emails from portfolio events
- Flag investors with overdue obligations for RM follow-up
- Summarise investor engagement and open items before a call

### The bot does not handle
- Final sign-off on KYC/AML decisions — flagged to a human compliance officer
- Investment advice ("you should invest in deal X")
- Legal document execution — bot initiates e-signature flow, human RM reviews before countersigning
- Complaint escalation — immediately routed to a human

---

## Architecture and Tech Stack

### Client
iOS native (Swift/SwiftUI), using a WebSocket connection for streaming responses. Web parity via Next.js for desktop access. Chat history synced to backend.

### Backend
FastAPI (Python) — keeps the data layer and tool dispatch in Python, matching the prototype. Two services:
- `chat-service`: handles conversation sessions, tool-use loop, response streaming
- `event-service`: monitors portfolio events (new marks, distributions, fee due dates) and triggers proactive messages

### Data Layer
PostgreSQL for the portfolio ledger (replaces CSVs). Read replicas for the assistant; writes go through the RM back-office system. Redis cache for per-investor computed metrics (portfolio totals, profile signals) with 5-minute TTL.

### AI Stack
- **Primary model:** `claude-sonnet-4-6` — tool use, response generation, draft comms
- **Fast model:** `claude-haiku-4-5` — alert classification, intent routing, simple data lookups where latency matters
- **Embeddings + vector search:** pgvector in Postgres for deal documents (term sheets, subscription agreements, quarterly reports). Semantic search over documents, exact joins for financial data. Never mix the two retrieval modes.
- **No LLM arithmetic.** Same principle as the prototype: all numbers come from SQL queries, never from model inference.

### Orchestration
Native Anthropic SDK, not LangChain. The tool registry grows but the loop structure is identical to the prototype. Tool results carry `source_ids` (row PKs) which the model must include in citations.

### Security
- Investor `id` bound to session at auth time (JWT, Supabase Auth), never in tool schemas
- All tool calls logged with `investor_id`, `tool_name`, `input_hash`, `result_hash`, `timestamp` for full audit trail
- PII in prompts: investor name and profile signals only; no raw email/address in the context window
- Model output passes through a post-processing filter: strips any string matching another investor's ID or name

### Evaluation and Observability
- **Golden set:** 50 question/answer pairs with expected tool calls and exact figures. Run on every deploy. Blocks release if accuracy drops.
- **Latency SLO:** P95 < 3 seconds for reactive queries (tool call + response). Streaming hides most of this.
- **Tracing:** LangSmith or Langfuse for per-conversation tool traces
- **Feedback loop:** thumbs up/down per response, sampled manual review weekly

---

## Data and Integrations

| System | What it provides | Integration |
|---|---|---|
| Portfolio ledger (internal) | Allocations, valuations, distributions, capital calls | Direct DB read replica |
| Fund administration (e.g. Carta, Juniper Square) | Formal NAVs, audited cap table, K-1 / tax docs | REST API + nightly sync |
| CRM (HubSpot or internal) | Investor contact info, deal eligibility, RM notes | REST API |
| KYC/AML (Onfido, Sumsub) | KYC status, outstanding checks, PEP/sanctions | Webhook for status changes |
| E-signature (DocuSign or HelloSign) | Subscription agreements, side letters | API: initiate + status polling |
| Communications (email + push) | Outbound alerts and reminders | SendGrid (email), APNs (push) |
| Valuation / market data | Comparable company multiples for context (not investment advice) | Third-party API (PitchBook, Dealroom) — read-only, clearly labelled |

Data flows one way for financial data: source of truth is the fund admin system → synced to the portfolio ledger → read by the bot. The bot never writes to the ledger.

---

## AI Approach and Safety

**Where code does the work, not the model:**
- All arithmetic (MOIC, DPI, FX, remaining units, fee amounts)
- Entity resolution (company name → company_id)
- Investor data isolation (investor_id injection at dispatch)
- Alert triggering logic (rule-based, not model-driven)

**Where the model does the work:**
- Natural language understanding and intent routing
- Tool selection
- Personalised prose generation
- Drafting investor comms from structured event data

**Grounding discipline:**
- Tool results carry source IDs; the model is instructed to cite them
- A secondary pass checks that every figure in the response appears verbatim in the tool result — no hallucinated numbers
- If the tool returns empty or error, the model says so; it does not fill gaps with inference

**Guardrails:**
- System prompt: "Do not provide investment advice." + concrete examples of what that means
- Post-processing: strip any investment advice keywords; flag for RM review
- Audit trail: every investor-facing message logged immutably with the tool results that backed it
- Compliance: messages about distributions, valuations, or fees include a standard disclaimer; human RM reviews all outbound comms exceeding £10k in amounts mentioned

**No investment advice — operationally:**
- The bot can say: "Your Qubrium Series B position is currently marked at 0.62× your entry price."
- The bot cannot say: "You should consider exiting" or "This looks like a buying opportunity."
- This is enforced by system prompt + a keyword classifier on output, with human review for edge cases

---

## Team and Hiring

| Role | Seniority | When | Rationale |
|---|---|---|---|
| Senior Backend Engineer (Python) | Senior | Month 1 | Owns data layer, tool registry, API |
| iOS Engineer (Swift) | Senior | Month 1 | iOS chat client, push notifications |
| AI/ML Engineer | Senior | Month 2 | Eval harness, model fine-tuning, observability |
| Product Designer | Mid | Month 2 | iOS UX, notification design |
| Compliance Analyst | Mid | Month 3 | Guardrail design, audit trail, FCA alignment |
| Full-Stack Engineer (Next.js) | Mid | Month 3 | Web client parity |
| QA Engineer | Mid | Month 4 | End-to-end test suite, golden set maintenance |

Total headcount: 7 (plus existing RM team who use the RM-assist features from day 1).

---

## Timeline

### Month 1–2: Production-Hardened Core
- Port prototype to FastAPI + Postgres, real investor auth
- 7 tools, full edge case coverage, golden set (50 Q&A pairs)
- CLI → iOS WebSocket streaming client
- Internal RM-assist: draft investor update emails
- Deploy to staging; RM team uses it daily

### Month 3: Proactive Alerts
- Event service: capital call reminders, fee reminders, distribution notifications
- Push notification pipeline (APNs)
- Down-round mark notifications with position-specific context
- Investor beta: 10 invited investors on iOS, RM monitors all conversations

### Month 4: Documents and KYC
- Fund admin integration (Carta/Juniper Square) for K-1 and statements
- E-signature flow: bot initiates, RM countersigns
- KYC status surfacing + document request prompts
- Compliance review of all outbound message templates

### Month 5: Web Parity + Deal Flow
- Next.js web client
- New deal surfacing: eligible investors introduced to upcoming deals
- Onboarding flow: new investor → KYC → first allocation guided by bot
- Evaluation: full golden set + adversarial probing (attempted data leakage, advice requests)

### Month 6: Hardening and Scale
- Load testing (1,000 concurrent investors)
- Multi-language support (Arabic for AED investors)
- Full audit trail UI for compliance team
- Retrospective: capability gaps, investor satisfaction survey, next 6-month plan

---

## Risks and Cost

### Main Risks

**Data accuracy.** The bot's credibility is entirely dependent on the portfolio ledger being correct. A single wrong NAV or cap table error creates an investor complaint that takes hours to unpick. Mitigation: strict read-only access, nightly reconciliation against fund admin system, anomaly detection on valuation changes.

**Hallucination on edge cases.** The prototype handles 13 documented edge cases; production will encounter hundreds. Mitigation: golden set catches regressions; the tool-result → response checker catches invented figures; human RM reviews anything flagged.

**Regulatory.** Investor-facing financial communications are regulated (FCA in the UK, SEC/FINRA in the US). The bot must not stray into advice. Mitigation: compliance analyst on the team from Month 3, legal review of all message templates, audit trail from day 1.

**Scope creep.** "Can the bot also handle LP reporting? And quarterly letters? And cap table management?" All legitimate, but scope creep is the fastest way to ship nothing. Mitigation: month-by-month milestones with explicit "not in scope" lists, product owner with veto power.

### Build vs Buy

| Component | Decision | Reason |
|---|---|---|
| LLM | Buy (Anthropic API) | No training data for fine-tuning yet; API cost is negligible vs. eng cost of infra |
| Fund admin | Buy (Carta/Juniper Square integration) | Not our core competency; integration is a week of eng work |
| KYC/AML | Buy (Onfido/Sumsub) | Regulatory complexity; off-the-shelf is battle-tested |
| E-signature | Buy (DocuSign) | Commodity; integration is days |
| Vector DB | Build on pgvector | Already running Postgres; pgvector is sufficient at this document volume |
| Eval harness | Build | Custom golden set, domain-specific metrics — no off-the-shelf tool fits |

### Rough Cost Shape (monthly at steady state, Month 6)

| Item | Monthly |
|---|---|
| Anthropic API (claude-sonnet at ~500k investor messages/month) | ~$3,000–8,000 |
| AWS/GCP compute (FastAPI, Postgres, Redis, APNs) | ~$2,000–5,000 |
| Third-party APIs (Carta, Onfido, DocuSign, SendGrid) | ~$2,000–4,000 |
| Team (7 engineers + 1 compliance, loaded) | ~$200,000–250,000 |
| **Total** | **~$210,000–270,000/month** |

Dominant cost is the team. API and infra are noise at this investor count. The real scaling question is human RM time saved — at 112 investors, the bot needs to save 1–2 RM hours/day to pay for itself. At 1,000 investors, it's a 10× multiplier on RM capacity.
