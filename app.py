"""求职驾驶舱 入口：uv run streamlit run app.py"""
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

from job_agent import paths, resume_ui  # noqa: E402  （src 加进 sys.path 之后才能导入）

st.set_page_config(page_title="求职驾驶舱", page_icon=str(ROOT / "assets" / "icon.png"), layout="wide")
st.logo(str(ROOT / "assets" / "logo.svg"), size="large")

# 多用户模式：没登录只能看到登录页
if paths.MULTIUSER:
    user = st.session_state.get("auth_user")
    if not user:
        st.navigation([st.Page("views/login.py", title="登录", icon=":material/login:")]).run()
        st.stop()
    with st.sidebar:
        c1, c2 = st.columns([3, 2], vertical_alignment="center")
        c1.caption(f"👤 {user['username']}")
        if c2.button("退出", key="auth_logout", width="stretch"):
            st.session_state.clear()
            st.rerun()

pages = {
    "工作台": [
        st.Page("views/dashboard.py", title="概览", icon=":material/dashboard:", default=True),
        st.Page("views/applications.py", title="投递管理", icon=":material/work:"),
        st.Page("views/interviews.py", title="面试日程", icon=":material/event:"),
    ],
    "简历": [
        st.Page("views/resume_generate.py", title="生成项目描述", icon=":material/auto_awesome:"),
        st.Page("views/resume_library.py", title="项目库", icon=":material/folder_special:"),
        st.Page("views/jd_match.py", title="JD 匹配", icon=":material/fact_check:"),
        st.Page("views/resume_assemble.py", title="组装简历", icon=":material/description:"),
        st.Page("views/skill_map.py", title="后缀 → 技能", icon=":material/category:"),
    ],
    "面试": [
        st.Page("views/mock_interview.py", title="AI 模拟面试", icon=":material/record_voice_over:"),
        st.Page("views/mock_history.py", title="面试记录", icon=":material/history:"),
        st.Page("views/recordings.py", title="面试录音复盘", icon=":material/mic:"),
    ],
    "设置": [
        st.Page("views/settings.py", title="模型设置", icon=":material/tune:"),
        st.Page("views/usage.py", title="额度监控", icon=":material/monitoring:"),
        st.Page("views/feedback.py", title="意见反馈", icon=":material/feedback:"),
        *([st.Page("views/account.py", title="账号与数据", icon=":material/account_circle:")] if paths.MULTIUSER else []),
    ],
}
resume_ui.keep_state()  # 切页面时保住「生成项目描述」「AI 模拟面试」页的输入
st.navigation(pages).run()
