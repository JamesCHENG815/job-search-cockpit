"""「面试」分组三个页面共用的界面：开始面试 / 对话 / 评分结果渲染。
控件 key 用 mi_ 开头（app.py 的 keep_state() 会在切页时保住；按钮、chat_input 不要用 mi_ 开头）。
进行中的面试放在 session_state["mock"]。"""
from __future__ import annotations

import json

import pandas as pd
import streamlit as st

from . import db, interview, ui

ss = st.session_state

PAGE_MOCK = "views/mock_interview.py"
PAGE_PERSONAS = "views/mock_personas.py"
PAGE_HISTORY = "views/mock_history.py"


def persona_options() -> dict[str, dict]:
    return {("📌 " if p["local"] else "") + p["name"]: p for p in interview.all_personas()}


# ---------- 开始一场 ----------

def start(persona: dict, jd: str, resume: str, company: str, position: str, app_id: int | None,
          thinking: bool) -> None:
    persona = {k: v for k, v in persona.items() if k != "local"}
    mock = {"persona": persona, "jd": jd, "resume": resume, "company": company, "position": position,
            "app_id": app_id, "thinking": thinking, "messages": [], "result": None}
    mock["system"] = interview.system_prompt(persona, jd, resume, position, company)
    mock["id"] = db.save_mock({"app_id": app_id, "company": company, "position": position,
                               "persona_name": persona["name"], "persona": json.dumps(persona, ensure_ascii=False),
                               "jd_text": jd, "resume_text": resume, "messages": "[]"})
    ss["mock"] = mock
    _ask()


def resume_record(rec: dict) -> None:
    """从历史记录继续一场没结束的面试，或打开一场已结束的"""
    persona = json.loads(rec["persona"] or "{}")
    mock = {"id": rec["id"], "persona": persona, "jd": rec["jd_text"], "resume": rec["resume_text"],
            "company": rec["company"], "position": rec["position"], "app_id": rec["app_id"], "thinking": False,
            "messages": json.loads(rec["messages"] or "[]"),
            "result": json.loads(rec["result"]) if rec["result"] else None}
    mock["system"] = interview.system_prompt(persona, mock["jd"], mock["resume"], mock["position"], mock["company"])
    ss["mock"] = mock


def _save_messages() -> None:
    m = ss["mock"]
    db.update_mock(m["id"], {"messages": json.dumps(m["messages"], ensure_ascii=False)})


def _ask() -> None:
    m = ss["mock"]
    try:
        reply = interview.interviewer_reply(m["system"], m["messages"], thinking=m["thinking"])
    except Exception as e:  # noqa: BLE001
        ss["mock_error"] = f"面试官没有回应：{e}"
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
        ss["mock_error"] = f"评分失败：{e}，可以再点一次「结束并评分」"
        return
    ss.pop("mock_error", None)
    m["result"] = res
    db.update_mock(m["id"], {"result": json.dumps(res, ensure_ascii=False), "score": res.get("total"),
                             "status": "已结束"})


# ---------- 评分结果 ----------

def render_result(res: dict) -> None:
    total = res.get("total")
    with st.container(border=True):
        st.markdown("##### 🏁 面试评分")
        c1, c2, _ = st.columns([1, 1, 2])
        c1.metric("加权总分", "—" if total is None else f"{total:g}", help="有分数的维度按权重加权，换算成百分制")
        c2.metric("面试官结论", res.get("verdict") or "—")
        st.markdown(res.get("summary") or "")
        dims = res.get("dimensions") or []
        if dims:
            df = pd.DataFrame([{"维度": d["name"], "权重": d.get("weight") or 0,
                                "得分": d["score"], "理由": d["reason"]} for d in dims])
            st.dataframe(df, hide_index=True, width="stretch", column_config={
                "权重": st.column_config.NumberColumn(format="%g", width="small"),
                "得分": st.column_config.ProgressColumn(min_value=0, max_value=10, format="%.1f", width="medium"),
                "理由": st.column_config.TextColumn(width="large")})
    a, b = st.columns(2, gap="medium")
    with a.container(border=True):
        st.markdown("##### 👍 答得好的地方")
        st.markdown("\n".join(f"- {x}" for x in res.get("strengths") or []) or "（无）")
    with b.container(border=True):
        st.markdown("##### ⚠️ 问题")
        st.markdown("\n".join(f"- {x}" for x in res.get("issues") or []) or "（无）")
    with st.container(border=True):
        st.markdown("##### ✍️ 回答示范（可以直接改着用）")
        for r in res.get("rewrites") or []:
            with st.expander(f"**{r.get('question', '')}**", expanded=True):
                st.markdown(f":gray[你原来的回答：{r.get('original', '')}]")
                st.markdown(r.get("better", ""))
                st.caption(f"为什么更好：{r.get('why', '')}")
        if res.get("next_steps"):
            st.markdown("###### 接下来准备")
            st.markdown("\n".join(f"- {x}" for x in res["next_steps"]))


def render_chat(messages: list[dict]) -> None:
    for msg in messages:
        avatar = "🧑‍💼" if msg["role"] == "assistant" else "🙋"
        with st.chat_message(msg["role"], avatar=avatar):
            st.markdown(interview.strip_end(msg["content"]))


def current_step(messages: list[dict]) -> str:
    for msg in reversed(messages):
        if msg["role"] == "assistant" and (s := interview.step_label(msg["content"])):
            return s
    return ""


def app_label(r) -> str:
    return f"#{r['id']} {r['company']} · {r['position']}（{r['status']}）"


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
        ss["mi_up_err"] = f"识别失败：{e}"
        return
    ss.pop("mi_up_err", None)
    ss.update(mi_up_company=info["company"], mi_up_position=info["position"], mi_up_jd=info["jd_text"])
    apps = applications()
    match = apps[apps["company"].str.strip() == info["company"].strip()] if info["company"] and not apps.empty else apps.iloc[:0]
    ss["mi_up_app"] = app_label(match.iloc[0]) if not match.empty else "不关联"


def _upload_jd() -> tuple[str, str, str, int | None]:
    files = st.file_uploader("上传投递公司的 JD（截图可多张，或 PDF / Word / 文本）", accept_multiple_files=True,
                             type=["png", "jpg", "jpeg", "webp", "pdf", "docx", "txt", "md"], key="jd_files")
    if st.button("🔍 识别 JD", disabled=not files):
        with st.spinner("正在识别 JD…（截图要多等一会儿）"):
            _read_jd(files)
    if ss.get("mi_up_err"):
        st.error(ss["mi_up_err"])
    c1, c2 = st.columns(2)
    company = c1.text_input("公司", key=_seed("mi_up_company", ""), placeholder="识别后自动填，可以改")
    position = c2.text_input("岗位", key=_seed("mi_up_position", ""), placeholder="识别后自动填，可以改")
    jd = st.text_area("JD 原文（识别结果，可以改错字）", height=180, key=_seed("mi_up_jd", ""))
    apps = applications()
    app_id = None
    if not apps.empty:
        opts = {"不关联": None, **{app_label(r): int(r["id"]) for r in apps.to_dict("records")}}
        if ss.get("mi_up_app") not in opts:
            ss["mi_up_app"] = "不关联"
        app_id = opts[st.selectbox("关联到投递记录（可选，方便在面试记录里复盘）", list(opts), key="mi_up_app")]
    return jd.strip(), company.strip(), position.strip(), app_id


def setup_jd() -> tuple[str, str, str, int | None]:
    """返回 (JD, 公司, 岗位, app_id)"""
    apps = applications()
    src = st.segmented_control("JD 从哪来", ["上传 JD", "从投递记录选", "直接粘贴"],
                               key=_seed("mi_jd_src", "上传 JD")) or "上传 JD"
    if src == "上传 JD":
        return _upload_jd()
    if src == "从投递记录选":
        if apps.empty:
            st.caption("还没有投递记录，先去「投递管理」添加，或者直接粘贴 JD。")
            return "", "", "", None
        opts = {app_label(r): r for r in apps.to_dict("records")}
        rec = opts[st.selectbox("投递记录", list(opts), key="mi_app")]
        jd_default = rec["jd_text"] or ""
        if not jd_default.strip():
            st.caption(":orange[这条投递没有保存 JD 原文，下面先用备注代替，可以粘贴补上。]")
            jd_default = rec["notes"] or ""
        jd = st.text_area("JD（可以改）", height=180, key=_seed(f"mi_jd_{rec['id']}", jd_default))
        return jd.strip(), rec["company"], rec["position"], int(rec["id"])
    c1, c2 = st.columns(2)
    company = c1.text_input("公司", key="mi_company", placeholder="示例公司")
    position = c2.text_input("岗位", key="mi_position", placeholder="数据分析师")
    jd = st.text_area("粘贴 JD", height=180, key="mi_jd_paste")
    return jd.strip(), company.strip(), position.strip(), None


def setup_resume() -> str:
    src = st.segmented_control("简历从哪来", ["上传简历", "项目库 + 工作经历", "简历文件（.md）", "直接粘贴"],
                               key=_seed("mi_res_src", "上传简历")) or "上传简历"
    if src == "上传简历":
        f = st.file_uploader("上传简历（PDF / Word / Markdown / 文本）", type=["pdf", "docx", "md", "txt"],
                             key="resume_file")
        if not f:
            return ""
        try:
            text = interview.file_text(f.name, f.getvalue())
        except Exception as e:  # noqa: BLE001
            st.error(f"读不了这个文件：{e}")
            return ""
        if not text:
            st.warning("没从文件里读到文字（可能是扫描版 PDF），请换成 Word 或直接粘贴。")
        key = f"mi_res_up_{f.file_id}"
        return st.text_area("简历内容（从文件里读出来的，可以改）", height=200, key=_seed(key, text)).strip()
    if src == "项目库 + 工作经历":
        lib = db.list_projects()
        works = db.list_work()
        strengths = db.list_strengths()
        if not lib and not works:
            st.caption("项目库和工作经历都是空的：先在「简历」分组里生成项目 / 填工作经历，或者直接粘贴简历。")
            return ""
        proj_lab = {f"{p['name']} · {p['company'] or '个人项目'}（{p['target_role']}）": p for p in lib}
        work_lab = {f"{w['company']} · {w['title']}".strip(" ·"): w for w in works}
        c1, c2 = st.columns(2)
        pw = c1.multiselect("工作经历", list(work_lab), key=_seed("mi_works", list(work_lab)))
        pp = c2.multiselect("项目（面试官会挑着深挖）", list(proj_lab), key=_seed("mi_projs", list(proj_lab)[:3]))
        ps = st.selectbox("核心优势", ["不放", *strengths], key="mi_strength")
        text = interview.resume_from_library([work_lab[x] for x in pw], [proj_lab[x] for x in pp],
                                             strengths.get(ps, []))
        key = "mi_res_" + str(abs(hash((tuple(pw), tuple(pp), ps))))
        return st.text_area("简历内容（可以改）", height=200, key=_seed(key, text)).strip()
    if src == "简历文件（.md）":
        files = sorted(p for p in db.RESUME_DIR.glob("*.md")) if db.RESUME_DIR.exists() else []
        if not files:
            st.caption("resumes 文件夹里没有 .md 简历。")
            return ""
        f = st.selectbox("简历文件", files, format_func=lambda p: p.name, key="mi_res_file")
        return st.text_area("简历内容（可以改）", height=200,
                            key=_seed(f"mi_res_md_{f.name}", f.read_text("utf-8", errors="ignore"))).strip()
    return st.text_area("粘贴简历文本", height=200, key="mi_res_paste").strip()
