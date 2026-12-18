"""「面试」分组页面共用的界面：开始面试 / 对话 / 评分结果渲染 / 上传 JD 和简历。
控件 key 用 mi_ 开头（app.py 的 keep_state() 会在切页时保住；按钮、chat_input、file_uploader 不要用 mi_ 开头）。
进行中的面试放在 session_state["mock"]。面试逻辑不让用户选：interview.default_persona() 按 JD 自动定，
再加上从真实面试录音里学到的逻辑（recording.learned_for）。"""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from . import db, interview, recording, ui
from .i18n import t

ss = st.session_state

PAGE_MOCK = "views/mock_interview.py"
PAGE_HISTORY = "views/mock_history.py"
PAGE_RECORDINGS = "views/recordings.py"


# ---------- 开始一场 ----------

def start(jd: str, resume: str, company: str, position: str, app_id: int | None, thinking: bool,
          use_learned: bool = True) -> None:
    persona = {k: v for k, v in interview.default_persona(jd, position).items() if k != "local"}
    learned, used = recording.learned_for(company) if use_learned else ("", [])
    persona["learned"] = learned  # 存进记录，继续面试时还能用同一份
    persona["learned_from"] = [r["id"] for r in used]
    mock = {"persona": persona, "jd": jd, "resume": resume, "company": company, "position": position,
            "app_id": app_id, "thinking": thinking, "messages": [], "result": None}
    mock["system"] = interview.system_prompt(persona, jd, resume, position, company, learned)
    mock["id"] = db.save_mock({"app_id": app_id, "company": company, "position": position,
                               "persona_name": persona["name"], "persona": json.dumps(persona, ensure_ascii=False),
                               "jd_text": jd, "resume_text": resume, "messages": "[]"})
    ss["mock"] = mock
    _ask()


def resume_record(rec: dict) -> None:
    """从面试记录继续一场没结束的面试，或打开一场已结束的"""
    persona = json.loads(rec["persona"] or "{}")
    mock = {"id": rec["id"], "persona": persona, "jd": rec["jd_text"], "resume": rec["resume_text"],
            "company": rec["company"], "position": rec["position"], "app_id": rec["app_id"], "thinking": False,
            "messages": json.loads(rec["messages"] or "[]"),
            "result": json.loads(rec["result"]) if rec["result"] else None}
    mock["system"] = interview.system_prompt(persona, mock["jd"], mock["resume"], mock["position"], mock["company"],
                                             persona.get("learned", ""))
    ss["mock"] = mock


def _save_messages() -> None:
    m = ss["mock"]
    db.update_mock(m["id"], {"messages": json.dumps(m["messages"], ensure_ascii=False)})


def _ask() -> None:
    m = ss["mock"]
    try:
        reply = interview.interviewer_reply(m["system"], m["messages"], thinking=m["thinking"])
    except Exception as e:  # noqa: BLE001
        ss["mock_error"] = t("面试官没有回应：{e}", e=e)
        return
    ss.pop("mock_error", None)
    m["messages"].append({"role": "assistant", "content": reply})
    _save_messages()


def answer(text: str) -> None:
    ss["mock"]["messages"].append({"role": "user", "content": text})
    _save_messages()
    _ask()


def finish() -> None:
    """结束并评分"""
    m = ss["mock"]
    try:
        res = interview.evaluate(m["persona"], m["messages"], m["jd"])
    except Exception as e:  # noqa: BLE001
        ss["mock_error"] = t("评分失败：{e}，可以再点一次「结束并评分」", e=e)
        return
    ss.pop("mock_error", None)
    m["result"] = res
    db.update_mock(m["id"], {"result": json.dumps(res, ensure_ascii=False), "score": res.get("total"),
                             "status": "已结束"})


# ---------- 评分结果 ----------

def render_result(res: dict) -> None:
    total = res.get("total")
    with st.container(border=True):
        st.markdown(t("##### 🏁 面试评分"))
        c1, c2, _ = st.columns([1, 1, 2])
        c1.metric(t("加权总分"), "—" if total is None else f"{total:g}", help=t("有分数的维度按权重加权，换算成百分制"))
        c2.metric(t("面试官结论"), res.get("verdict") or "—")
        st.markdown(res.get("summary") or "")
        dims = res.get("dimensions") or []
        if dims:
            c_dim, c_w, c_s, c_r = t("维度"), t("权重"), t("得分"), t("理由")
            df = pd.DataFrame([{c_dim: t(d["name"]), c_w: d.get("weight") or 0,
                                c_s: d["score"], c_r: d["reason"]} for d in dims])
            st.dataframe(df, hide_index=True, width="stretch", column_config={
                c_w: st.column_config.NumberColumn(format="%g", width="small"),
                c_s: st.column_config.ProgressColumn(min_value=0, max_value=10, format="%.1f", width="medium"),
                c_r: st.column_config.TextColumn(width="large")})
    a, b = st.columns(2, gap="medium")
    with a.container(border=True):
        st.markdown(t("##### 👍 答得好的地方"))
        st.markdown("\n".join(f"- {x}" for x in res.get("strengths") or []) or t("（无）"))
    with b.container(border=True):
        st.markdown(t("##### ⚠️ 问题"))
        st.markdown("\n".join(f"- {x}" for x in res.get("issues") or []) or t("（无）"))
    with st.container(border=True):
        st.markdown(t("##### ✍️ 回答示范（可以直接改着用）"))
        for r in res.get("rewrites") or []:
            with st.expander(f"**{r.get('question', '')}**", expanded=True):
                st.markdown(":gray[" + t("你原来的回答：{v}", v=r.get("original", "")) + "]")
                st.markdown(r.get("better", ""))
                st.caption(t("为什么更好：{v}", v=r.get("why", "")))
        if res.get("next_steps"):
            st.markdown(t("###### 接下来准备"))
            st.markdown("\n".join(f"- {x}" for x in res["next_steps"]))


def render_chat(messages: list[dict]) -> None:
    for msg in messages:
        avatar = "🧑‍💼" if msg["role"] == "assistant" else "🙋"
        with st.chat_message(msg["role"], avatar=avatar):
            st.markdown(interview.display(msg["content"]) if msg["role"] == "assistant" else msg["content"])


def current_step(messages: list[dict]) -> str:
    for msg in reversed(messages):
        if msg["role"] == "assistant" and (s := interview.step_label(msg["content"])):
            return s
    return ""


def app_label(r) -> str:
    return f"#{r['id']} {r['company']} · {r['position']}" + t("（{s}）", s=t(r["status"]))


def applications() -> pd.DataFrame:
    df = db.list_df()
    if df.empty:
        return df
    # 流程中、已投递的排前面
    order = {s: i for i, s in enumerate(["流程中", "已投递", "待投递", "未通过", "Offer", "放弃"])}
    return df.assign(_o=df["status"].map(order).fillna(9)).sort_values(["_o", "id"], ascending=[True, False])


def _seed(key: str, value):
    """控件的初始值写进 session_state（不用 value= 参数，避免和 keep_state() 冲突）"""
    if key not in ss:
        ss[key] = value
    return key


def _read_jd(files) -> None:
    try:
        info = interview.read_jd_upload([(f.name, f.getvalue()) for f in files])
    except Exception as e:  # noqa: BLE001
        ss["mi_up_err"] = t("识别失败：{e}", e=e)
        return
    ss.pop("mi_up_err", None)
    ss.update(mi_up_company=info["company"], mi_up_position=info["position"], mi_up_jd=info["jd_text"])
    apps = applications()
    if apps.empty:
        return
    match = apps[apps["company"].str.strip() == info["company"].strip()] if info["company"] and not apps.empty else apps.iloc[:0]
    ss["mi_up_app"] = app_label(match.iloc[0]) if not match.empty else "不关联"


def app_select(label: str, key: str) -> int | None:
    """可选：关联到一条投递记录"""
    apps = applications()
    if apps.empty:
        return None
    opts = {"不关联": None, **{app_label(r): int(r["id"]) for r in apps.to_dict("records")}}
    if ss.get(key) not in opts:
        ss[key] = "不关联"
    return opts[st.selectbox(label, list(opts), key=key, format_func=t)]


def setup_jd() -> tuple[str, str, str, int | None]:
    """上传 JD → (JD, 公司, 岗位, app_id)"""
    ui.capability_note("vision", t("当前模型不能看图，不收截图：请传 PDF / Word / 文本"))
    files = st.file_uploader(t("上传投递公司的 JD（截图可多张，或 PDF / Word / 文本）"), accept_multiple_files=True,
                             type=ui.jd_upload_types(), key="jd_files")
    if st.button(t("🔍 识别 JD"), disabled=not files):
        with st.spinner(t("正在识别 JD…（截图要多等一会儿）")):
            _read_jd(files)
    if ss.get("mi_up_err"):
        st.error(ss["mi_up_err"])
    c1, c2 = st.columns(2)
    company = c1.text_input(t("公司"), key=_seed("mi_up_company", ""), placeholder=t("识别后自动填，可以改"))
    position = c2.text_input(t("岗位"), key=_seed("mi_up_position", ""), placeholder=t("识别后自动填，可以改"))
    jd = st.text_area(t("JD 原文（识别结果，可以改错字）"), height=180, key=_seed("mi_up_jd", ""))
    app_id = app_select(t("关联到投递记录（可选，方便在面试记录里复盘）"), "mi_up_app")
    return jd.strip(), company.strip(), position.strip(), app_id


def setup_resume() -> str:
    f = st.file_uploader(t("上传简历（PDF / Word / Markdown / 文本）"), type=["pdf", "docx", "md", "txt"],
                         key="resume_file")
    if not f:
        return ""
    try:
        text = interview.file_text(f.name, f.getvalue())
    except Exception as e:  # noqa: BLE001
        st.error(t("读不了这个文件：{e}", e=e))
        return ""
    if not text:
        st.warning(t("没从文件里读到文字（可能是扫描版 PDF），请换成 Word 版再上传。"))
    return st.text_area(t("简历内容（从文件里读出来的，可以改）"), height=200,
                        key=_seed(f"mi_res_up_{f.file_id}", text)).strip()
