"""概览页上的「求职助手」对话卡片：显示对话和每一步调了什么工具，写操作弹确认"""
from __future__ import annotations

import streamlit as st

from . import agent
from .i18n import t

EXAMPLES = ["这周有哪些面试？", "哪些投递该跟进了？", "我现在进面率多少？各状态有几个？", "本月 AI 花了多少钱？"]  # 显示时 t()


def _args_brief(args: dict) -> str:
    # 内部编号（app_id、interview_id）不给用户看
    s = t("，").join(f"{k}={v}" for k, v in args.items()
                    if v not in ("", None) and k != "jd_text" and not k.endswith("id"))
    return t("（{s}）", s=s[:60] + ("…" if len(s) > 60 else "")) if s else ""


def _turns(messages: list[dict]) -> list[list[dict]]:
    """按「一问 + 它引出的所有回复 / 工具步骤」分成一轮一轮"""
    turns: list[list[dict]] = []
    for m in messages:
        if m["role"] == "user" or not turns:
            turns.append([])
        turns[-1].append(m)
    return turns


def _render_turn(turn: list[dict]) -> None:
    block = [m for m in turn if m["role"] != "user"]
    for m in turn:
        if m["role"] == "user":
            with st.chat_message("user"):
                st.markdown(m["content"])
    if not block:
        return
    with st.chat_message("assistant"):
        for m in block:
            if m["role"] == "tool":
                label = t(agent.TOOL_LABELS.get(m["_name"], m["_name"]))
                st.caption(f"🔧 {label}{_args_brief(m.get('_args', {}))} → {m['_summary']}")
                if m.get("_link"):
                    st.page_link(m["_link"]["page"], label=t("去「{page}」", page=t(m["_link"]["label"]))
                                 + (t("：{reason}", reason=m["_link"]["reason"]) if m["_link"]["reason"] else ""),
                                 icon=":material/arrow_forward:")
            elif m.get("content"):
                st.markdown(agent.hide_ids(m["content"]))


def _render(state: dict) -> None:
    """最新一轮完整显示在输入框下面；更早的收进折叠区，新的在上。
    不用固定高度的滚动框：Streamlit 会把它自动滚到底，最新的问答反而看不到"""
    turns = _turns(state["messages"])
    if not turns:
        return
    _render_turn(turns[-1])
    older = turns[:-1]
    if older:
        with st.expander(t("更早的对话（{n} 轮）", n=len(older)), icon=":material/history:"):
            for i, turn in enumerate(reversed(older)):
                if i:
                    st.divider()
                _render_turn(turn)


def _run(state: dict, decision: str | None = None) -> None:
    with st.status(t("求职助手在处理…"), expanded=False) as status:
        try:
            agent.advance(state, decision, on_step=lambda s: status.update(label=s))
        except Exception as e:  # noqa: BLE001  模型调用失败：把错误显示在对话里，不卡住
            state["pending"] = []
            state["messages"].append({"role": "assistant",
                                      "content": t("调用模型失败：{e}（可以去「模型设置」检测一下）", e=e)})
    st.rerun()


def render() -> None:
    ss = st.session_state
    state = ss.setdefault("agent_state", agent.new_state())
    with st.container(border=True, key="agent_card"):
        h1, h2 = st.columns([6, 1], vertical_alignment="center")
        h1.markdown("##### 🤖 " + t("求职助手"))
        if state["messages"] and h2.button(t("清空对话"), key="agent_clear", width="stretch"):
            ss["agent_state"] = agent.new_state()
            st.rerun()
        if not state["messages"]:
            st.caption(t("直接说要做什么：查投递、看面试、找该跟进的、算 JD 匹配度、新增投递、记一场面试…"
                         "它会自己决定查哪些数据；改数据之前会先让你确认。"))
        picked = None
        if not state["messages"]:
            cols = st.columns(len(EXAMPLES))
            for i, (c, q) in enumerate(zip(cols, EXAMPLES)):
                if c.button(t(q), key=f"agent_ex_{i}", width="stretch"):
                    picked = t(q)
        text = st.chat_input(t("问求职助手，比如：把示例公司的数据分析岗状态改成流程中，下周三下午两点业务一面"),
                             key="agent_input")
        if text or picked:
            agent.user_says(state, (text or picked).strip())
            _run(state)
        pw = agent.pending_write(state)
        if pw and "lines" in pw:
            with st.container(border=True):
                st.markdown("**🟡 " + t("要执行这个操作吗？") + "**")
                st.markdown("\n".join(f"- {x}" for x in pw["lines"]))
                c1, c2, _ = st.columns([1, 1, 4])
                if c1.button(t("确认"), type="primary", key="agent_yes", width="stretch"):
                    _run(state, "yes")
                if c2.button(t("取消"), key="agent_no", width="stretch"):
                    _run(state, "no")
        _render(state)

