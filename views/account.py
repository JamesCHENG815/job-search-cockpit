"""账号与数据（多用户模式）：导出全部数据、删除数据、改密码、注销账号、隐私说明"""
import io
import zipfile
from datetime import datetime

import streamlit as st

from job_agent import auth, paths, ui
from job_agent.i18n import is_en, t

ui.setup()
user = st.session_state["auth_user"]
ui.page_header("👤 " + t("账号与数据"), t("当前账号：{name}", name=user["username"]))
ss = st.session_state
home = paths.data_dir()
SKIP = {"model.env", "embeddings.db"}  # 加密的 Key 导出了也解不开；向量缓存可以重算


def size_of(d) -> int:
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.exists() else 0


with st.container(border=True):
    st.markdown("##### 📦 " + t("导出我的数据"))
    st.caption(t("目前占用 {a} MB（含上传的项目 {b} MB）。", a=f"{size_of(home) / 1024 / 1024:.1f}",
                 b=f"{size_of(paths.upload_dir()) / 1024 / 1024:.1f}")
               + t("导出内容：数据库（投递、面试、项目库、模拟面试、录音转写）、简历文件、各项设置；不含 API Key 和缓存。"))
    with_uploads = st.checkbox(t("连上传的项目文件一起导出"), key="acct_with_uploads")
    if st.button(t("生成导出文件"), key="acct_export"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in home.rglob("*") if home.exists() else []:
                rel = f.relative_to(home)
                if f.is_file() and rel.name not in SKIP and (with_uploads or rel.parts[0] != "uploads"):
                    z.write(f, rel.as_posix())
        ss["acct_zip"] = buf.getvalue()
    if ss.get("acct_zip"):
        st.download_button("⬇️ " + t("下载 zip"), ss["acct_zip"],
                           file_name=t("求职驾驶舱数据") + f"_{datetime.now():%Y%m%d}.zip",
                           mime="application/zip", key="acct_dl")

with st.container(border=True):
    st.markdown("##### 🔑 " + t("修改密码"))
    with st.form("acct_pw"):
        old = st.text_input(t("原密码"), type="password")
        new = st.text_input(t("新密码（至少 8 位）"), type="password")
        new2 = st.text_input(t("再输一次新密码"), type="password")
        if st.form_submit_button(t("修改")):
            if new != new2:
                st.error(t("两次输入的新密码不一样"))
            else:
                try:
                    auth.change_password(user["id"], old, new)
                    st.success(t("已修改"))
                except auth.AuthError as e:
                    st.error(str(e))

with st.container(border=True):
    st.markdown("##### 🗑️ " + t("删除数据 / 注销账号"))
    st.warning(t("删除后无法恢复，建议先导出。"))
    what = st.radio(t("要删除什么"), ["data", "account"], key="acct_what", format_func=lambda k: {
        "data": t("只删除全部数据（保留账号，可以重新开始用）"), "account": t("注销账号（账号和全部数据都删掉）")}[k])
    confirm = st.text_input(t("输入你的用户名「{name}」确认", name=user["username"]), key="acct_confirm")
    pw = st.text_input(t("输入密码"), type="password", key="acct_pw_del") if what == "account" else ""
    if st.button(t("永久删除"), type="primary", disabled=confirm != user["username"], key="acct_delete"):
        try:
            if what == "account":
                auth.delete_account(user["id"], pw)
            else:
                auth.delete_data(user["id"])
            ss.clear()
            if what != "account":
                ss["auth_user"] = user
            st.rerun()
        except auth.AuthError as e:
            st.error(str(e))

with st.expander(t("隐私说明")):
    p = paths.ROOT / ("PRIVACY.en.md" if is_en() else "PRIVACY.md")
    st.markdown(p.read_text("utf-8") if p.exists() else "")
