"""求职驾驶舱 入口：uv run streamlit run app.py"""
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT / "src"))

from job_agent import paths, resume_ui  # noqa: E402  （src 加进 sys.path 之后才能导入）
from job_agent.i18n import LANGS, lang, set_lang, t  # noqa: E402

st.set_page_config(page_title=t("求职驾驶舱"), page_icon=str(ROOT / "assets" / "icon.png"), layout="wide")
st.logo(str(ROOT / "assets" / ("logo_en.svg" if lang() == "en" else "logo.svg")), size="large")


def language_switch() -> None:
    """侧边栏底部：中文 / English"""
    st.session_state["ui_lang_pick"] = lang()
    st.sidebar.segmented_control(
        "🌐 Language", list(LANGS), format_func=LANGS.get, key="ui_lang_pick", label_visibility="collapsed",
        on_change=lambda: set_lang(st.session_state["ui_lang_pick"] or lang()))


# 多用户模式：没登录只能看到登录页
if paths.MULTIUSER:
    user = st.session_state.get("auth_user")
    if not user:
        language_switch()
        st.navigation([st.Page("views/login.py", title=t("登录"), icon=":material/login:")]).run()
        st.stop()
    with st.sidebar:
        c1, c2 = st.columns([3, 2], vertical_alignment="center")
        c1.caption(f"👤 {user['username']}")
        if c2.button(t("退出"), key="auth_logout", width="stretch"):
            st.session_state.clear()
            st.rerun()

pages = {
    t("工作台"): [
        st.Page("views/dashboard.py", title=t("概览"), icon=":material/dashboard:", default=True),
        st.Page("views/applications.py", title=t("投递管理"), icon=":material/work:"),
        st.Page("views/interviews.py", title=t("面试日程"), icon=":material/event:"),
    ],
    t("简历"): [
        st.Page("views/resume_generate.py", title=t("生成项目描述"), icon=":material/auto_awesome:"),
        st.Page("views/resume_library.py", title=t("项目库"), icon=":material/folder_special:"),
        st.Page("views/jd_match.py", title=t("JD 匹配"), icon=":material/fact_check:"),
        st.Page("views/resume_assemble.py", title=t("组装简历"), icon=":material/description:"),
        st.Page("views/skill_map.py", title=t("后缀 → 技能"), icon=":material/category:"),
    ],
    t("面试"): [
        st.Page("views/mock_interview.py", title=t("AI 模拟面试"), icon=":material/record_voice_over:"),
        st.Page("views/mock_history.py", title=t("面试记录"), icon=":material/history:"),
        st.Page("views/recordings.py", title=t("面试录音复盘"), icon=":material/mic:"),
    ],
    t("设置"): [
        st.Page("views/settings.py", title=t("模型设置"), icon=":material/tune:"),
        st.Page("views/usage.py", title=t("额度监控"), icon=":material/monitoring:"),
        st.Page("views/feedback.py", title=t("意见反馈"), icon=":material/feedback:"),
        *([st.Page("views/account.py", title=t("账号与数据"), icon=":material/account_circle:")] if paths.MULTIUSER else []),
    ],
}
resume_ui.keep_state()  # 切页面时保住「生成项目描述」「AI 模拟面试」页的输入
language_switch()
st.navigation(pages, expanded=True).run()  # 侧边栏有语言切换时默认会折叠一部分页面
