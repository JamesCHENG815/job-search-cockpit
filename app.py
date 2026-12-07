"""求职 Agent 入口：uv run streamlit run app.py"""
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).parent / "src"))

st.set_page_config(page_title="求职 Agent", page_icon="💼", layout="wide")

pages = [
    st.Page("views/tracker.py", title="投递追踪", icon="📮", default=True),
    # 后续模块：项目文件夹 → 简历、AI 模拟面试
    st.Page("views/settings.py", title="模型设置", icon="⚙️"),
]
st.navigation(pages).run()
