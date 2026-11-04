"""Streamlit 진입점. 실행: uv run streamlit run app/main.py --server.address 127.0.0.1"""

import streamlit as st

from oreum import __version__
from oreum.report import messages as msg
from oreum.rules import default_rules

st.set_page_config(page_title=msg.APP_TITLE, page_icon="⛰️", layout="wide")

rules = default_rules()
st.title(f"⛰️ {msg.APP_TITLE}")
st.caption(msg.APP_SUBTITLE)
st.write(" → ".join(msg.STEPS))
st.info(msg.UNDER_CONSTRUCTION)
st.caption(f"{msg.FOOTER_DATA_STAYS} · 앱 {__version__} · 규칙 v{rules.version} ({rules.hash})")
