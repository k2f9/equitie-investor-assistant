# AI Workflow — EquiTie Investor Assistant

## Which AI tools and models did you use, and for what?

**Claude (claude-sonnet-4-6) via Anthropic API** — the runtime assistant. Handles natural language understanding, tool selection, and response generation. Chosen for its native tool-calling reliability and strong instruction following.

**Claude (this session) as a coding collaborator** — used to accelerate the build significantly:
- Generated the initial plan and architecture (the helper.txt file), covering the 7-tool split, shared math helpers, security boundary design, and the 13 edge cases
- Reviewed the plan, identified gaps (wrong SDK, missing tests, broken disambiguation, missing docs), and produced the final implementation end-to-end
- Wrote the full test suite from the edge case specification in the dataset guide

The collaboration was structured as: Claude produced a plan and base code → I reviewed it critically for correctness and gaps → Claude revised to production quality. The original plan was sound at the architecture level but had several implementation bugs I caught before they shipped.

## Roughly what percentage of the code was AI-generated?

~80–85%. The plan, structure, and initial function bodies came from the AI. The following were either written by hand or materially revised:

- The `resolve_company` disambiguation logic (AI's version returned the first match regardless of ambiguity — wrong for Northpeak)
- The `compute_allocation_metrics` edge case handling (original had a redundant `deal['status']` branch that obscured the cleaner math)
- The Anthropic tool schema format (AI's initial output used OpenAI's `{"type": "function", "function": ...}` format — wrong SDK)
- The agent's tool-use loop (AI drafted an OpenAI-compatible loop; rewrote for Anthropic's `stop_reason == "tool_use"` pattern and `tool_result` content blocks)
- The investor isolation test cases and the `fee_discount_flag_is_accurate` test (AI omitted these)

## What did you reject or materially change from AI suggestions, and why?

**Rejected: OpenAI SDK** — the plan mentioned `claude-sonnet-4-6` but the initial code used `from openai import OpenAI`. Replaced with native `anthropic` SDK throughout. Different message format, different tool schema format, different tool result format.

**Rejected: averaging individual MOICs** — early code had a `blended_moic` that would have averaged per-allocation MOICs. A $10k position at 3× and a $1m position at 1× is ~1.02×, not 2×. Changed to: sum the numerators, sum the denominators, divide once.

**Rejected: recomputing contributed_amount** — initial code multiplied `commitment × contributed_pct`. The guide is explicit: the CSV stores `contributed_amount` already encoding edge cases (Pending = 0). Reading the stored value is both simpler and correct; recomputing it silently breaks Grace Okafor's case.

**Rejected: LangChain** — suggested in the original plan as an alternative. Native tool-calling in the Anthropic SDK handles this in 50 lines. LangChain would add a dependency and abstraction layer with no benefit at this scale.

**Materially changed: `resolve_company`** — AI's version did `matches.iloc[0]['company_name']` and returned a string. This silently resolves to the wrong company for investors holding both Northpeak Analytics and Northpeak Health. Changed to return a structured result with `status: found/ambiguous/not_found` and a list of matches, so the tool layer can propagate the disambiguation back to Claude.

**Materially changed: `get_fees` signature** — original required `deal_id`, which Claude (as the LLM) would rarely know without calling `get_position` first. Changed to accept `company_name` + optional `round`, resolved internally. More natural for conversational queries.

## How did you verify the assistant's answers were correct?

**Primary: automated test suite** — 46 tests against the real CSVs, covering all 13 documented edge cases. Tests run in ~8 seconds, no API key needed. Every edge case from the dataset guide has at least one test; most have 3–4. Tests assert specific numeric expectations, not just "no crash".

**Key assertions verified:**
- Forgecraft 3-round blended MOIC is weighted by size, not averaged
- Helianthe exit: current_value = 0, MOIC > 1.0, DPI = MOIC (fully distributed)
- Yappio write-off: current_value = 0, MOIC < 1.0
- Qubrium valuation history returns dates in ascending order, not peak-first
- Tallybook: remaining_units = units × 0.7; current_value > 0; net_distributions > 0
- Grace Okafor: contributed = 0.0 (read from CSV, not recomputed from formula)
- Henrik/Lara: returns clean zero result, no crash or division error
- Northpeak disambiguation: investor holding both gets `status: ambiguous`; investor holding one gets `status: found`
- Fee discount flag matches arithmetic check across all 550 allocation rows
- Admin fee is always in USD across all 1,401 fee rows

**Secondary: live chat probing** — after the test suite passed, manually queried each edge case through the CLI as a chat question and verified the prose answer matched the expected numbers.

## If you had an autonomous coding agent for another 8 hours, what would you point it at next?

1. **Date-range filtering** — add `date_from`/`date_to` parameters to `get_account_statement`, `get_distributions`, and `get_obligations` so investors can ask "what happened in Q1 2025?" Tool schemas and function signatures need updating; the data layer already has the dates.

2. **FX conversion on the statement** — `get_account_statement` currently returns deal-currency amounts (signed). Convert each line to reporting currency for a single-currency view the investor can reconcile.

3. **Fuzzy company name matching** — replace `str.contains` in `resolve_company` with `rapidfuzz.process.extract` for tolerance on typos ("Forgcraft", "Infera"). Add a confidence threshold below which it asks for clarification.

4. **Proactive alert detection** — a new `check_alerts` tool (no LLM needed) that scans for: overdue fees, capital calls due in ≤14 days, down-round marks since last login, and new distributions. Surface these at session start.

5. **Evaluation harness** — a golden-answer set of 20 question/answer pairs (with exact expected figures) run against the full chat loop, measuring: correct numbers, correct tool selection, citation presence, and no hallucinated data. Catches prompt regressions when the system prompt changes.

6. **Streamlit enhancements** — add a position chart (Recharts via streamlit-echarts) for valuation history, and a summary table for portfolio overview so investors can scan holdings before asking follow-up questions.
