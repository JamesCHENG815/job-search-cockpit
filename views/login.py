"""多用户模式的登录 / 注册页（没登录时只能看到这一页）"""
import streamlit as st

from job_agent import auth, paths, ui

ui.setup()
ui.page_header("💼 求职 Agent", "管理投递、生成简历、练习面试。登录后数据只有你自己能看到")

PRIVACY = paths.ROOT / "PRIVACY.md"


def done(user: dict) -> None:
    st.session_state.clear()  # 换账号时别带着上一个人的页面状态
    st.session_state["auth_user"] = user
    st.rerun()


left, _ = st.columns([2, 1])
with left:
    tabs = ["登录"] + (["注册"] if auth.can_signup() else [])
    t = st.tabs(tabs)
    with t[0], st.form("login_form"):
        u = st.text_input("用户名")
        p = st.text_input("密码", type="password")
        if st.form_submit_button("登录", type="primary", width="stretch"):
            try:
                done(auth.login(u, p))
            except auth.AuthError as e:
                st.error(str(e))
    if len(t) > 1:
        with t[1], st.form("signup_form"):
            first = auth.user_count() == 0
            if first:
                st.info("还没有任何账号：这是第一个账号。")
            u = st.text_input("用户名", help="3~32 位字母、数字或 _ . -")
            p = st.text_input("密码（至少 8 位）", type="password")
            p2 = st.text_input("再输一次密码", type="password")
            code = st.text_input("邀请码", type="password") if auth.needs_invite() else ""
            agree = st.checkbox("我已阅读并同意下面的《隐私说明》")
            if st.form_submit_button("注册并登录", type="primary", width="stretch"):
                if p != p2:
                    st.error("两次输入的密码不一样")
                elif not agree:
                    st.error("要先同意隐私说明")
                else:
                    try:
                        done(auth.register(u, p, code))
                    except auth.AuthError as e:
                        st.error(str(e))
    with st.expander("隐私说明"):
        st.markdown(PRIVACY.read_text("utf-8") if PRIVACY.exists() else "（缺少 PRIVACY.md）")
