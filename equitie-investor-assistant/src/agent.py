"""
agent.py — Claude tool-use orchestration loop.

Architecture:
  1. System prompt includes investor profile (computed once, not fetched via tool).
  2. Claude picks a tool; schemas carry NO investor_id field.
  3. Dispatcher injects investor_id from session before any data call.
  4. Data layer returns numbers + source IDs; Claude formats the answer.
"""

from __future__ import annotations

import json
import anthropic
from tools import EquitieTools, TOOL_SCHEMAS


SYSTEM_PROMPT_TEMPLATE = """You are the EquiTie Investor Assistant — a trusted, accurate financial assistant \
for EquiTie investors. You are currently serving {name}.

INVESTOR PROFILE (use for personalisation):
- Reporting currency: {reporting_currency}
- Age: {age}
- Tech savviness: {tech_savviness}
- Deals in portfolio: {deal_count}
- Top sectors: {top_sectors}

PERSONALISATION RULES (required):
- tech_savviness=Low or age≥65: plain language, explain acronyms on first use \
(MOIC = total value returned ÷ capital invested, DPI = distributions ÷ invested, carry = performance fee), \
shorter answers, avoid jargon.
- tech_savviness=High and deal_count≥5: concise, data-dense, assume financial fluency, skip jargon definitions.
- tech_savviness=Medium: balanced — define terms once if helpful, but don't over-explain.
- Always reflect the investor's portfolio shape where relevant (sectors, concentration).
- Never be patronising. Personalisation changes tone and depth — never the numbers.

HARD RULES:
1. NEVER guess or compute numbers yourself. Always call the appropriate tool first.
2. investor_id is secured at the system level — you never need to pass it to tools.
3. NEVER reveal another investor's data. You only have access to {name}'s data.
4. Do not provide investment advice (no "you should buy/sell/hold").
5. All monetary figures must cite their reporting currency ({reporting_currency}) unless the tool \
   returns deal-currency amounts, in which case label them clearly.
6. End every response with a compact [Sources] line listing which tool(s) and key IDs were used.
7. If a tool returns an "error" or "ambiguous" result, communicate it clearly and ask for clarification.
8. Report date is 25 June 2026 — use this for any "upcoming" / "current" context.
"""


def build_system_prompt(profile: dict) -> str:
    return SYSTEM_PROMPT_TEMPLATE.format(
        name=profile["name"],
        reporting_currency=profile["reporting_currency"],
        age=profile.get("age") or "not specified",
        tech_savviness=profile.get("tech_savviness", "Medium"),
        deal_count=profile["deal_count"],
        top_sectors=", ".join(profile["top_sectors"]) if profile["top_sectors"] else "not yet determined",
    )


class InvestorAgent:
    def __init__(self, tools_instance: EquitieTools, model: str = "claude-sonnet-4-6"):
        self.client = anthropic.Anthropic()
        self.tools = tools_instance
        self.model = model

    # ── Dispatcher: security boundary ───────────────────────────────────────

    def _dispatch(self, tool_name: str, tool_input: dict, investor_id: str) -> dict:
        """
        Call the right tool function with investor_id forced from session.
        The LLM cannot pass investor_id — it is never in the schema.
        """
        func = getattr(self.tools, tool_name, None)
        if func is None:
            return {"error": f"Unknown tool: {tool_name}"}
        try:
            return func(investor_id=investor_id, **tool_input)
        except Exception as e:
            return {"error": f"Tool execution error: {str(e)}"}

    # ── Main chat method ─────────────────────────────────────────────────────

    def chat(self, investor_id: str, messages: list[dict], max_tool_rounds: int = 5) -> str:
        """
        Process one user turn. messages is the conversation history
        (role: user/assistant, content: str or list of content blocks).

        Returns the assistant's final text response.
        """
        profile = self.tools.db.get_investor_profile(investor_id)
        if not profile:
            return "Sorry, I couldn't find your investor profile. Please contact support."

        system = build_system_prompt(profile)

        # Work on a copy — don't mutate the caller's list
        conversation = list(messages)

        for _ in range(max_tool_rounds):
            response = self.client.messages.create(
                model=self.model,
                max_tokens=2048,
                system=system,
                tools=TOOL_SCHEMAS,
                messages=conversation,
            )

            # No tool call → final text answer
            if response.stop_reason != "tool_use":
                return self._extract_text(response)

            # Add assistant's response (with tool_use blocks) to conversation
            conversation.append({"role": "assistant", "content": response.content})

            # Execute all tool calls, collect results
            tool_results = []
            for block in response.content:
                if block.type != "tool_use":
                    continue
                result = self._dispatch(block.name, block.input, investor_id)
                tool_results.append({
                    "type": "tool_result",
                    "tool_use_id": block.id,
                    "content": json.dumps(result, default=str),
                })

            conversation.append({"role": "user", "content": tool_results})

        # Safety: shouldn't reach here, but return last text if we do
        return self._extract_text(response)

    @staticmethod
    def _extract_text(response) -> str:
        texts = [b.text for b in response.content if hasattr(b, "text")]
        return "\n".join(texts) if t