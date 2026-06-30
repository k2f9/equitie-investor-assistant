"""
app_streamlit.py — Streamlit chat UI.
Run from project root: streamlit run src/app_streamlit.py
"""

import os
import sys

sys.path.insert(0, os.path.dirname(__file__))

import streamlit as st
from data_layer import EquitieDataLayer
from tools import EquitieTools
from agent import InvestorAgent

DATA_DIR = os.path.join(os.path.dirname(__file__), "..", "data")

st.set_page_config(
    page_title="EquiTie Investor Assistant",
    page_icon="💼",
    layout="centered",
)


@st.cache_resource(show_spinner="Loading portfolio data...")
def init_system():
    db = EquitieDataLayer(DATA_DIR)
    tools = EquitieTools(db)
    agent = InvestorAgent(tools)
    return db, agent


db, agent = init_system()

# ── Sidebar: investor selector ───────────────────────────────────────────────
with st.sidebar:
    st.title("EquiTie")
    st.caption("Investor Assistant — Prototype")
    st.divider()

    investor_options = [
        f"{row['investor_id']} — {row['investor_name']} ({row['reporting_currency']})"
        for _, row in db.investors[["investor_id", "investor_name", "reporting_currency"]].iterrows()
    ]
    selected = st.selectbox("Authenticated as:", investor_options, index=0)
    investor_id = selected.split(" — ")[0]

    profile = db.get_investor_profile(investor_id)

    if profile:
        st.markdown(f"**{profile['name']}**")
        st.caption(
            f"Currency: {profile['reporting_currency']}  \n"
            f"Tech savviness: {profile['tech_savviness']}  \n"
            f"Deals: {profile['deal_count']}  \n"
            f"KYC: {profile['kyc_status']}"
        )

    st.divider()
    if st.button("Clear conversation"):
        st.session_state.messages = []
        st.session_state.current_investor = investor_id
        st.rerun()

    st.caption("Report date: 25 Jun 2026")

# ── Reset conversation when investor changes ─────────────────────────────────
if "current_investor" not in st.session_state:
    st.session_state.current_investor = investor_id
    st.session_state.messages = []

if st.session_state.current_investor != investor_id:
    st.session_state.messages = []
    st.session_state.current_investor = investor_id

# ── Main chat area ────────────────────────────────────────────────────────────
st.title("Investor Assistant")

if profile:
    st.caption(
        f"Ask me about your portfolio, positions, fees, distributions, or account statement. "
        f"All figures in {profile['reporting_currency']} unless otherwise noted."
    )

# Suggested questions
if not st.session_state.messages:
    st.markdown("**Try asking:**")
    suggestions = [
        "How is my portfolio doing?",
        "What is my position in Forgecraft?",
        "What do I owe in upcoming fees and capital calls?",
        "What distributions have I received?",
        "How has Qubrium's valuation moved?",
        "Show my account statement",
    ]
    cols = st.columns(2)
    for i, s in enumerate(suggestions):
        if cols[i % 2].button(s, key=f"sug_{i}", use_container_width=True):
            st.session_state.messages.append({"role": "user", "content": s})
            st.rerun()

# Render chat history
for msg in st.session_state.messages:
    with st.chat_message(msg["role"]):
        st.write(msg["content"])

# Handle new user input
if prompt := st.chat_input("Ask about your portfolio..."):
    st.session_state.messages.append({"role": "user", "content": prompt})
    with st.chat_message("user"):
        st.write(prompt)

    with st.chat_message("assistant"):
        with st.spinner("Querying portfolio data..."):
            try:
                # Pass only text-content messages to the agent
                agent_messages = [
                    {"role": m["role"], "content": m["content"]}
                    for m in st.session_state.messages
                    if isinstance(m["content"], str)
                ]
                response = agent.chat(investor_id, agent_messages)
            except Exception as e:
                response = f"An error occurred: {str(e)}"

        st.write(response)

    st.session_state.messages.append({"role": "assistant", "content": response})
