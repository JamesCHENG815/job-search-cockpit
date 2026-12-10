"""账号与数据（多用户模式）：导出全部数据、删除数据、改密码、注销账号、隐私说明"""
import io
import zipfile
from datetime import datetime

import streamlit as st

from job_agent import auth, paths, ui

ui.setup()
user = st.session_state["auth_user"]
ui.page_header("👤 账号与数据", f"当前账号：{user['username']}")
ss = st.session_state
home = paths.data_dir()
SKIP = {"model.env", "embeddings.db"}  # 加密的 Key 导出了也解不开；向量缓存可以重算


def size_of(d) -> int:
    return sum(f.stat().st_size for f in d.rglob("*") if f.is_file()) if d.exists() else 0


with st.container(border=True):
    st.markdown("##### 📦 导出我的数据")
    st.caption(f"目前占用 {size_of(home) / 1024 / 1024:.1f} MB（含上传的项目 {size_of(paths.upload_dir()) / 1024 / 1024:.1f} MB）。"
               "导出内容：数据库（投递、面试、项目库、模拟面试、录音转写）、简历文件、各项设置；不含 API Key 和缓存。")
    with_uploads = st.checkbox("连上传的项目文件一起导出", key="acct_with_uploads")
    if st.button("生成导出文件", key="acct_export"):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
            for f in home.rglob("*") if home.exists() else []:
                rel = f.relative_to(home)
                if f.is_file() and rel.name not in SKIP and (with_uploads or rel.parts[0] != "uploads"):
                    z.write(f, rel.as_posix())
        ss["acct_zip"] = buf.getvalue()
    if ss.get("acct_zip"):
        st.download_button("⬇️ 下载 zip", ss["acct_zip"], file_name=f"求职Agent数据_{datetime.now():%Y%m%d}.zip",
                           mime="application/zip", key="acct_dl")

with st.container(border=True):
    st.markdown("##### 🔑 修改密码")
    with st.form("acct_pw"):
        old = st.text_input("原密码", type="password")
        new = st.text_input("新密码（至少 8 位）", type="password")
        new2 = st.text_input("再输一次新密码", type="password")
        if st.form_submit_button("修改"):
            if new != new2:
                st.error("两次输入的新密码不一样")
            else:
                try:
                    auth.change_password(user["id"], old, new)
                    st.success("已修改")
                except auth.AuthError as e:
                    st.error(str(e))

with st.container(border=True):
    st.markdown("##### 🗑️ 删除数据 / 注销账号")
    st.warning("删除后无法恢复，建议先导出。")
    what = st.radio("要删除什么", ["只删除全部数据（保留账号，可以重新开始用）", "注销账号（账号和全部数据都删掉）"],
                    key="acct_what")
    confirm = st.text_input(f"输入你的用户名「{user['username']}」确认", key="acct_confirm")
    pw = st.text_input("输入密码", type="password", key="acct_pw_del") if what.startswith("注销") else ""
    if st.button("永久删除", type="primary", disabled=confirm != user["username"], key="acct_delete"):
        try:
            if what.startswith("注销"):
                auth.delete_account(user["id"], pw)
            else:
                auth.delete_data(user["id"])
            ss.clear()
            if not what.startswith("注销"):
                ss["auth_user"] = user
            st.rerun()
        except auth.AuthError as e:
            st.error(str(e))

with st.expander("隐私说明"):
    p = paths.ROOT / "PRIVACY.md"
    st.markdown(p.read_text("utf-8") if p.exists() else "")
