# EquiTie Investor Assistant

A personalised AI assistant that answers investors' questions about their own portfolio — accurately, with citations, and adapted to each investor's profile.

---

## Architecture

```
User question
      │
      ▼
  InvestorAgent (agent.py)
  - Builds system prompt from investor profile (computed once at session start)
  - Calls Anthropic Messages API (claude-sonnet-4-6) with 7 tool schemas
  - investor_id NEVER appears in tool schemas — injected at dispatch
      │
      ▼ (tool selection by model)
  EquitieTools dispatcher (tools.py)
  - Forces investor_id from authenticated session
  - Calls appropriate EquitieTools method
      │
      ▼
  EquitieDataLayer (data_layer.py)
  - Pure Python/pandas, no LLM calls
  - All arithmetic: FX conversion, MOIC, DPI, RVPI, remaining units
  - Returns numbers + source IDs
      │
      ▼
  Claude formats the answer in the investor's voice
```

**The hard split:** Claude never computes numbers. It picks a tool, reads back structured data, and decides how to phrase it. Every figure an investor sees came from `data_layer.py`.

**The security boundary:** `investor_id` is absent from every tool schema. The dispatcher injects it from the session. The model cannot pass, modify, or guess it.

---

## Models and APIs

| Component | Choice | Reason |
|---|---|---|
| LLM | `claude-sonnet-4-6` (Anthropic) | Native tool-use, strong instruction following, best-in-class for structured output |
| Data layer | pandas in-process | ~4k rows total — a database adds latency and ops burden for no gain at this scale |
| Orchestration | Anthropic Messages API, native tool-calling | ~30 lines for the loop; no framework overhead |
| Front-end | CLI + Streamlit | CLI for fast debugging; Streamlit for demos |

No RAG, no vector DB. This dataset is exact joins and arithmetic, not semantic similarity.

---

## The 7 Tools

| Tool | Answers |
|---|---|
| `get_portfolio_overview` | "How's my portfolio doing?" — holdings, value, MOIC/DPI/RVPI |
| `get_position` | "How's my Forgecraft position?" — per-round breakdown + blended total |
| `get_obligations` | "What do I owe?" — upcoming calls + overdue fees |
| `get_distributions` | "What have I received?" — gross, carry withheld, net |
| `get_fees` | "What fees am I paying on Forgecraft?" — effective vs. standard |
| `get_valuation_history` | "How has Qubrium moved?" — chronological mark series |
| `get_account_statement` | "Summarise my account" — contributions, fees, distributions by type |

---

## Assumptions

1. **Authentication is simulated.** `investor_id` is selected in the UI/CLI — not from a real auth system, as instructed. In production this comes from a verified JWT.
2. **Report date is 25 June 2026** for all "upcoming" / "current" logic.
3. **FX rates are static** (point-in-time from `fx_rates.csv`). In production, rates would refresh daily.
4. **No session persistence.** Conversation resets on restart. Production would store history per investor.
5. **No investment advice guardrail model.** The system prompt instructs the model; production would add a secondary classifier.

---

## Known Limitations

- **Multi-tool chaining.** If a question requires two tools (e.g. "compare my Forgecraft and Inferna positions"), Claude makes two sequential tool calls. The loop handles up to 5 rounds.
- **Free-text date parsing.** "What happened in Q1 2024?" is not yet supported — tools don't filter by date range. Would need a `date_from`/`date_to` parameter added.
- **No conversational memory across sessions.** Each session starts fresh.
- **Company name extraction.** If the investor uses a very abbreviated or misspelt name, `resolve_company` may return not_found. A fuzzy matcher (rapidfuzz) would improve this.
- **Statement amounts in deal currency.** `get_account_statement` shows amounts in deal currency (as stored). FX conversion to reporting currency at statement level is straightforward to add but excluded for scope.

---

## How to Run

### Prerequisites

```bash
pip install -r requirements.txt
export ANTHROPIC_API_KEY="your-key-here"
```

### CLI

```bash
python src/app_cli.py
```

Enter any `investor_id` (e.g. `INV001`). Type questions in plain English.

### Streamlit

```bash
streamlit run src/app_streamlit.py
```

Select an investor from the sidebar dropdown. Built-in suggested questions appear on first load.

### Tests (no API key needed)

```bash
python tests/test_calculations.py
# or
python -m pytest tests/test_calculations.py -v
```

Runs 46 tests against all 13 documented edge cases in under 10 seconds. No API calls.

---

## Repository Layout

```
equitie-investor-assistant/
├── README.md
├── ai-workflow.md
├── build-roadmap.md
├── requirements.txt
├── data/                    # 10 CSV files
├── src/
│   ├── data_layer.py        # All math: FX, MOIC, DPI, RVPI, entity resolution
│   ├── tools.py             # 7 tool functions + Anthropic JSON schemas
│   ├── agent.py             # Claude tool-use loop, system prompt, dispatcher
│   ├── app_cli.py           # CLI interface
│   └── app_streamlit.py     # Streamlit chat UI
└── tests/
    └── test_calculations.py # 46 tests, 13 edge cases, no API calls
```

---

## Sample Questions by Investor

| Investor | Good test questions |
|---|---|
| INV001 Idris Olawale (GBP) | "Show me my Forgecraft position" (3 rounds) |
| INV010 (holds both Northpeaks) | "What are my fees on Northpeak?" (disambiguation) |
| INV011 (Helianthe) | "What did I receive from Helianthe?" (exit, MOIC > 1) |
| INV013 (Tallybook) | "What is my Tallybook position?" (partial secondary) |
| INV021 Grace Okafor | "How much have I invested?" (Pending = 0 contributed) |
| INV022 Henrik Sorensen | "What's my portfolio?" (zero holdings) |
| Any Yappio holder | "What is my Yappio position worth?" (write-off = 0) |
| Any Qubrium B holder | "How has Qubrium moved?" (down round) |
