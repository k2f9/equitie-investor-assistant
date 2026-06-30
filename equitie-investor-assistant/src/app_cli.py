#!/usr/bin/env python3
"""
app_cli.py — CLI interface for rapid testing and debugging.
Run from project root: python src/app_cli.py
"""

import os
import sys

# Allow imports from src/
sys.path.insert(0, os.path.dirname(__file__))

from data_layer import EquitieDataLayer
from tools import EquitieTools
from agent import InvestorAgent


def main():
    data_dir = os.path.join(os.path.dirname(__file__), "..", "data")
    print("Loading data...", end=" ", flush=True)
    try:
        db = EquitieDataLayer(data_dir)
    except RuntimeError as e:
        print(f"\nError: {e}")
        sys.exit(1)

    tools = EquitieTools(db)
    agent = InvestorAgent(tools)
    print("Done.\n")

    # Show investor list for easy selection
    investors = db.investors[["investor_id", "investor_name", "reporting_currency"]].head(20)
    print("Sample investors:")
    for _, row in investors.iterrows():
        print(f"  {row['investor_id']}  {row['investor_name']} ({row['reporting_currency']})")
    print("  ... (112 total)\n")

    investor_id = input("Enter Investor ID: ").strip().upper()
    profile = db.get_investor_profile(investor_id)
    if not profile:
        print(f"Investor '{investor_id}' not found.")
        sys.exit(1)

    print(f"\nAuthenticated as {profile['name']} | Currency: {profile['reporting_currency']} | "
          f"Tech: {profile['tech_savviness']} | Deals: {profile['deal_count']}")
    print("Type 'quit' to exit.\n")
    print("-" * 60)

    messages = []
    while True:
        try:
            user_input = input("\nYou: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        if user_input.lower() in ("quit", "exit", "q"):
            print("Goodbye.")
            break
        if not user_input:
            continue

        messages.append({"role": "user", "content": user_input})
        print("\nAssistant: ", end="", flush=True)

        try:
            response = agent.chat(investor_id, messages)
        except Exception as e:
            response = f"[Error: {e}]"

        print(response)
        messages.append({"role": "assistant", "content": response})


if __name__ == "__main__":
    main()
