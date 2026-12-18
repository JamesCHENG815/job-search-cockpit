"""面试录音复盘：上传真实面试录音（或转写好的文字稿）→ 转文字 → 分析表现、总结面试官的出题和追问逻辑；
学到的逻辑在下一次 AI 模拟面试时会被参考"""
import json

import streamlit as st

from job_agent import db, recording, ui
from job_agent import interview_ui as iu
from job_agent.i18n import t

ss = st.session_state
ui.setup()
recs = db.list_real()
ui.page_header(t("🎙️ 面试录音复盘"), t("上传真实面试录音，分析你的表现，并让 AI 模拟面试学会这位面试官的问法 · 已上传 {n} 场",
                                         n=len(recs)))

STAGES = ["一面", "二面", "三面", "HR面", "其他"]  # 存中文，显示时 t()


def reanalyze(rid: int) -> None:
    """按存好的转写稿分析（失败时抛异常）"""
    r = next(x for x in db.list_real() if x["id"] == rid)
    app = next((a for a in iu.applications().to_dict("records") if a["id"] == r["app_id"]), None)
    res = recording.analyze(r["transcript"], r["company"], r["position"], r["stage"], (app or {}).get("jd_text", ""))
    db.update_real(rid, {"analysis": json.dumps(res, ensure_ascii=False), "logic": res["logic"]})

with st.container(border=True):
    st.markdown(t("##### ⬆️ 上传一场真实面试"))
    st.caption(t("录音只在本机切段后发给模型转文字，转写稿和分析存在本机数据库里。"
               "已经有转写好的文字稿（如会议软件导出的 .txt / .srt / .docx）也可以直接传。"))
    can_asr = ui.capability_note("asr", t("当前模型不能转写录音，只能上传文字稿（.txt / .srt / .docx）"))
    f = st.file_uploader(t("面试录音或文字稿") if can_asr else t("面试文字稿"),
                         type=(recording.AUDIO_TYPES if can_asr else []) + recording.TEXT_TYPES, key="rec_file")
    app_id = iu.app_select(t("关联到投递记录（可选，会带出公司、岗位和 JD）"), "rc_app")
    app = next((r for r in iu.applications().to_dict("records") if r["id"] == app_id), None) if app_id else None
    c1, c2, c3 = st.columns([2, 2, 1])
    k = app_id or 0
    company = c1.text_input(t("公司"), key=f"rc_company_{k}", value=(app or {}).get("company", ""))
    position = c2.text_input(t("岗位"), key=f"rc_position_{k}", value=(app or {}).get("position", ""))
    stage = c3.selectbox(t("环节"), STAGES, key="rc_stage", format_func=t)
    is_audio = bool(f) and f.name.lower().rsplit(".", 1)[-1] in recording.AUDIO_TYPES
    if is_audio and not recording.has_ffmpeg():
        st.warning(t("这台电脑没装 ffmpeg，录音没法切段转文字：先安装 ffmpeg（winget install Gyan.FFmpeg），或上传文字稿。"))
    if st.button("🎧 " + t("转写并分析") if is_audio else "📝 " + t("分析"), type="primary", disabled=not f):
        try:
            with st.status(t("正在处理…"), expanded=True) as status:
                if is_audio:
                    bar = st.progress(0.0, text=t("切段、转文字…"))
                    text = recording.transcribe(
                        f.name, f.getvalue(),
                        progress=lambda i, n: bar.progress(i / max(n, 1), text=t("转文字：第 {i} / {n} 段", i=min(i + 1, n), n=n)))
                else:
                    text = recording.read_transcript(f.name, f.getvalue())
                if not text.strip():
                    raise RuntimeError(t("没有识别出文字，检查一下录音或文字稿"))
                # 先存转写稿：分析失败了也不用重新转写，在下面点「重新分析」
                rid = db.save_real({"app_id": app_id, "company": company.strip(), "position": position.strip(),
                                    "stage": stage, "filename": f.name, "transcript": text})
                ss["rc_open"] = rid
                st.write(t("转写完成：{n} 字。正在分析面试表现和面试官的逻辑（深度思考，约一两分钟）…", n=len(text)))
                reanalyze(rid)
                status.update(label=t("分析完成"), state="complete")
            st.rerun()
        except Exception as e:  # noqa: BLE001
            st.error(t("处理失败：{e}", e=e))


def render_record(r: dict) -> None:
    if not r["analysis"]:
        st.warning(t("这场还没有分析结果（上次分析失败了）。转写稿已经存好，可以直接重新分析。"))
        if st.button(t("🔁 重新分析"), type="primary"):
            with st.spinner(t("正在分析（深度思考，约一两分钟）…")):
                try:
                    reanalyze(r["id"])
                except Exception as e:  # noqa: BLE001
                    st.error(t("分析失败：{e}", e=e))
                else:
                    st.rerun()
        with st.expander(t("转写全文")):
            st.text(r["transcript"])
        return
    a = json.loads(r["analysis"])
    iu.render_result(a)
    with st.container(border=True):
        st.markdown(t("##### 🧭 面试官的逻辑"))
        cols = st.columns(2)
        cols[0].markdown(t("**环节顺序**") + "\n" + "\n".join(f"{i + 1}. {x}" for i, x in enumerate(a.get("structure") or [])))
        cols[1].markdown(t("**最看重**") + "\n" + "\n".join(f"- {x}" for x in a.get("focus") or []))
        st.markdown(t("**追问方式**：{v}", v=a.get("followup_style", "")) + "　\n"
                    + t("**风格**：{v}", v=a.get("tone", "")))
        st.caption(t("下面这段会在下一次 AI 模拟面试时交给面试官参考，可以按你的记忆改得更准，比如补上转写漏掉的题。"))
        logic = st.text_area(t("学到的面试逻辑"), r["logic"] or "", height=200, key=f"rc_logic_{r['id']}")
        use = st.checkbox(t("下次模拟面试参考这场"), value=bool(r["use_in_mock"]), key=f"rc_use_{r['id']}")
        if st.button(t("保存"), key=f"rc_save_{r['id']}"):
            db.update_real(r["id"], {"logic": logic.strip(), "use_in_mock": int(use)})
            st.toast(t("已保存"))
            st.rerun()
    with st.container(border=True):
        st.markdown(t("##### ❓ 面试官问了什么"))
        for q in a.get("qa") or []:
            with st.expander(q.get("question", "")):
                if q.get("followups"):
                    st.markdown(t("追问：") + "\n" + "\n".join(f"- {x}" for x in q["followups"]))
                st.markdown(t("你的回答：{v}", v=q.get("answer", "")))
                st.caption(q.get("comment", ""))
    with st.expander(t("转写全文")):
        st.text(r["transcript"])


if not recs:
    st.info(t("还没有上传过面试录音。"))
    st.stop()

with st.container(border=True):
    st.markdown(t("##### 🗂️ 已上传的面试"))
    labels = {r["id"]: " · ".join(x for x in (r["company"], r["position"], t(r["stage"] or "")) if x) + f"　{r['created_at'][:10]}"
              + ("" if r["use_in_mock"] else t("（不参考）")) for r in recs}
    ids = list(labels)
    if ss.get("rc_open") not in ids:
        ss["rc_open"] = ids[0]
    pick = st.selectbox(t("查看"), ids, format_func=labels.get, key="rc_open")
    with st.popover(t("删除这场")):
        st.caption(t("删除转写稿和分析，不可恢复；模拟面试也不会再参考它"))
        if st.button(t("确认删除"), type="primary"):
            db.delete_real([pick])
            ss.pop("rc_open")
            st.rerun()

render_record(next(r for r in recs if r["id"] == pick))
