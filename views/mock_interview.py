"""AI 模拟面试：上传 JD + 简历 → 多轮对话（参考上传过的真实面试录音的逻辑）→ 结束后评分"""
import streamlit as st

from job_agent import interview_ui as iu
from job_agent import interview, recording, ui
from job_agent.i18n import t

ss = st.session_state
ui.setup()
mock = ss.get("mock")

if not mock:
    ui.page_header(t("🎤 AI 模拟面试"), t("上传投递公司的 JD 和你的简历，面试官以这家公司的身份一问一答；结束后按维度打分"))
    left, right = st.columns([3, 2], gap="medium")
    with left.container(border=True):
        st.markdown(t("##### 1. 上传 JD"))
        jd, company, position, app_id = iu.setup_jd()
    with left.container(border=True):
        st.markdown(t("##### 2. 上传简历"))
        resume = iu.setup_resume()
    with right.container(border=True):
        st.markdown(t("##### 3. 开始"))
        learned, used = recording.learned_for(company)
        use_learned = False
        if used:
            use_learned = st.toggle(t("参考上传过的真实面试录音（{n} 场）", n=len(used)), value=True,
                                    help=t("面试官会照着录音里面试官的出题顺序、追问方式和原题来问；同公司的录音优先"))
            st.caption(t("、").join(" · ".join(x for x in (r["company"], t(r["stage"] or "")) if x) or t("一场面试")
                                   for r in used))
        else:
            st.caption(t("还没有上传真实面试录音。面过真实面试后可以在「面试录音复盘」上传，下次模拟面试会照着学。"))
        thinking = st.toggle(t("面试官深度思考"), key="mi_thinking", help=t("打开后追问更细，但每轮要多等一会儿、更费额度"))
        missing = [x for x, v in (("JD", jd), (t("简历"), resume)) if not v]
        if missing:
            st.caption(":orange[" + t("先上传{what}，面试官要照着 JD 和简历出题。", what=t("和").join(missing)) + "]")
        st.caption(t("面试官会先自我介绍，再请你自我介绍。随时可以点「结束并评分」。"))
        if st.button(t("🎬 开始面试"), type="primary", width="stretch", disabled=bool(missing)):
            with st.spinner(t("面试官正在入场…")):
                iu.start(jd, resume, company, position, app_id, thinking, use_learned)
            st.rerun()
    st.stop()

# ---------- 面试中 / 面试结束 ----------
title = " · ".join(x for x in (mock["company"], mock["position"]) if x) or t("模拟面试")
done = mock["result"] is not None
step = iu.current_step(mock["messages"])
sub = " · ".join(x for x in (t("模拟面试"), t("当前环节 {step}", step=step) if step and not done else "",
                             t("已结束") if done else "") if x)
ui.page_header(f"🎤 {title}", sub)

bar = st.columns([1.3, 1.3, 4])
if not done:
    if bar[0].button(t("🏁 结束并评分"), type="primary", width="stretch", disabled=len(mock["messages"]) < 2):
        with st.spinner(t("面试官正在整理评分…（深度思考，大约半分钟到一分钟）")):
            iu.finish()
        st.rerun()
    with bar[1].popover(t("放弃这场"), width="stretch"):
        st.caption(t("不评分，对话已经保存在面试记录里，以后可以接着面"))
        if st.button(t("确认放弃")):
            ss.pop("mock")
            st.rerun()
else:
    if bar[0].button(t("🔁 再来一场"), type="primary", width="stretch"):
        ss.pop("mock")
        st.rerun()
    bar[1].page_link(iu.PAGE_HISTORY, label=t("面试记录"), icon=":material/history:")

if ss.get("mock_error"):
    st.error(ss["mock_error"])

if done:
    iu.render_result(mock["result"])
    with st.expander(t("面试对话全文")):
        iu.render_chat(mock["messages"])
    st.stop()

with st.container(border=True):
    iu.render_chat(mock["messages"])
    last = mock["messages"][-1] if mock["messages"] else None
    if last and last["role"] == "user":  # 上次调用失败，面试官还没回
        if st.button(t("重新请面试官回应")):
            with st.spinner(t("面试官在想…")):
                iu._ask()
            st.rerun()
    ended = bool(last and last["role"] == "assistant" and interview.is_finished(last["content"]))
    if ended:
        st.info(t("面试官已经收尾了，点上面的「结束并评分」看结果。"))

if text := st.chat_input(t("输入你的回答（Shift + Enter 换行）"), disabled=ended):
    with st.chat_message("user", avatar="🙋"):
        st.markdown(text)
    with st.spinner(t("面试官在想…")):
        iu.answer(text)
    st.rerun()
