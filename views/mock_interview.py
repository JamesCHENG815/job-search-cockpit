"""AI 模拟面试：选投递（JD）+ 简历 + 面试官人设 → 多轮对话 → 结束后评分"""
import streamlit as st

from job_agent import interview_ui as iu
from job_agent import interview, ui

ss = st.session_state
ui.setup()
mock = ss.get("mock")

if not mock:
    ui.page_header("🎤 AI 模拟面试", "上传投递公司的 JD 和你的简历，面试官以这家公司的身份按选定的面试逻辑一问一答；结束后按维度打分")
    left, right = st.columns([3, 2], gap="medium")
    with left.container(border=True):
        st.markdown("##### 1. 岗位和 JD")
        jd, company, position, app_id = iu.setup_jd()
    with left.container(border=True):
        st.markdown("##### 2. 简历")
        resume = iu.setup_resume()
    with right.container(border=True):
        st.markdown("##### 3. 面试逻辑")
        st.caption("决定面试官怎么出题、追问和打分；面试官的公司身份以上传的 JD 为准")
        opts = iu.persona_options()
        name = st.selectbox("按哪类面试官的逻辑面试", list(opts), key="mi_persona", help="📌 是你本地保存的人设")
        p = opts[name]
        with st.expander("题型和轮次", expanded=True):
            st.markdown(p["structure"])
        with st.expander("评分维度"):
            st.markdown("\n".join(f"- {d['name']}（{d['weight']:g}）：{d['desc']}" for d in p.get("scoring", [])))
        st.page_link(iu.PAGE_PERSONAS, label="编辑 / 新建面试官人设", icon=":material/edit:")
        thinking = st.toggle("面试官深度思考", key="mi_thinking",
                             help="打开后追问更细，但每轮要多等一会儿、更费额度")
    with right.container(border=True):
        st.markdown("##### 开始")
        missing = [x for x, v in (("JD", jd), ("简历", resume)) if not v]
        if missing:
            st.caption(f":orange[先上传{'和'.join(missing)}，面试官要照着 JD 和简历出题。]")
        st.caption("面试官会先自我介绍，再请你自我介绍。随时可以点「结束并评分」。")
        if st.button("🎬 开始面试", type="primary", width="stretch", disabled=bool(missing)):
            with st.spinner("面试官正在入场…"):
                iu.start(p, jd, resume, company, position, app_id, thinking)
            st.rerun()
    st.stop()

# ---------- 面试中 / 面试结束 ----------
title = " · ".join(x for x in (mock["company"], mock["position"]) if x) or "模拟面试"
done = mock["result"] is not None
step = iu.current_step(mock["messages"])
sub = " · ".join(x for x in ("模拟面试", f"当前环节 {step}" if step and not done else "", "已结束" if done else "") if x)
ui.page_header(f"🎤 {title}", sub)

bar = st.columns([1.3, 1.3, 4])
if not done:
    if bar[0].button("🏁 结束并评分", type="primary", width="stretch", disabled=len(mock["messages"]) < 2):
        with st.spinner("面试官正在整理评分…（深度思考，大约半分钟到一分钟）"):
            iu.finish()
        st.rerun()
    with bar[1].popover("放弃这场", width="stretch"):
        st.caption("不评分，对话已经保存在面试记录里，以后可以接着面")
        if st.button("确认放弃"):
            ss.pop("mock")
            st.rerun()
else:
    if bar[0].button("🔁 再来一场", type="primary", width="stretch"):
        ss.pop("mock")
        st.rerun()
    bar[1].page_link(iu.PAGE_HISTORY, label="面试记录", icon=":material/history:")

if ss.get("mock_error"):
    st.error(ss["mock_error"])

if done:
    iu.render_result(mock["result"])
    with st.expander("面试对话全文"):
        iu.render_chat(mock["messages"])
    st.stop()

with st.container(border=True):
    iu.render_chat(mock["messages"])
    last = mock["messages"][-1] if mock["messages"] else None
    if last and last["role"] == "user":  # 上次调用失败，面试官还没回
        if st.button("重新请面试官回应"):
            with st.spinner("面试官在想…"):
                iu._ask()
            st.rerun()
    ended = bool(last and last["role"] == "assistant" and interview.is_finished(last["content"]))
    if ended:
        st.info("面试官已经收尾了，点上面的「结束并评分」看结果。")

if text := st.chat_input("输入你的回答（Shift + Enter 换行）", disabled=ended):
    with st.chat_message("user", avatar="🙋"):
        st.markdown(text)
    with st.spinner("面试官在想…"):
        iu.answer(text)
    st.rerun()
