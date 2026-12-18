"""多用户模式的登录 / 注册页（没登录时只能看到这一页）"""
import streamlit as st

from job_agent import auth, paths, ui
from job_agent.i18n import is_en, t

ui.setup()
ui.page_header("💼 " + t("求职驾驶舱"), t("管理投递、生成简历、练习面试。登录后数据只有你自己能看到"))

PRIVACY = paths.ROOT / ("PRIVACY.en.md" if is_en() else "PRIVACY.md")


def done(user: dict) -> None:
    st.session_state.clear()  # 换账号时别带着上一个人的页面状态
    st.session_state["auth_user"] = user
    st.rerun()


left, _ = st.columns([2, 1])
with left:
    names = [t("登录")] + ([t("注册")] if auth.can_signup() else [])
    tab = st.tabs(names)
    with tab[0], st.form("login_form"):
        u = st.text_input(t("用户名"))
        p = st.text_input(t("密码"), type="password")
        if st.form_submit_button(t("登录"), type="primary", width="stretch"):
            try:
                done(auth.login(u, p))
            except auth.AuthError as e:
                st.error(str(e))
    if len(tab) > 1:
        with tab[1], st.form("signup_form"):
            first = auth.user_count() == 0
            if first:
                st.info(t("还没有任何账号：这是第一个账号。"))
            u = st.text_input(t("用户名"), help=t("3~32 位字母、数字或 _ . -"))
            p = st.text_input(t("密码（至少 8 位）"), type="password")
            p2 = st.text_input(t("再输一次密码"), type="password")
            code = st.text_input(t("邀请码"), type="password") if auth.needs_invite() else ""
            agree = st.checkbox(t("我已阅读并同意下面的《隐私说明》"))
            if st.form_submit_button(t("注册并登录"), type="primary", width="stretch"):
                if p != p2:
                    st.error(t("两次输入的密码不一样"))
                elif not agree:
                    st.error(t("要先同意隐私说明"))
                else:
                    try:
                        done(auth.register(u, p, code))
                    except auth.AuthError as e:
                        st.error(str(e))
    with st.expander(t("隐私说明")):
        st.markdown(PRIVACY.read_text("utf-8") if PRIVACY.exists() else t("（缺少 PRIVACY.md）"))
