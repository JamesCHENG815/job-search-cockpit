"""求职 Agent 入口：uv run streamlit run app.py"""
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

st.set_page_config(page_title="求职 Agent", page_icon="💼", layout="wide")
st.logo(str(ROOT / "assets" / "logo.svg"), size="large")

pages = {
    "工作台": [
        st.Page("views/dashboard.py", title="概览", icon=":material/dashboard:", default=True),
        st.Page("views/applications.py", title="投递管理", icon=":material/work:"),
        st.Page("views/interviews.py", title="面试日程", icon=":material/event:"),
    ],
    "简历": [
        st.Page("views/resume_builder.py", title="项目 → 简历", icon=":material/description:"),
        # 后续模块：AI 模拟面试
    ],
    "设置": [
        st.Page("views/settings.py", title="模型设置", icon=":material/tune:"),
    ],
}
st.navigation(pages).run()
