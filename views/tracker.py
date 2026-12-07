from datetime import date

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from job_agent import db, llm

STAGE_COLS = list(db.STAGES)
INTERVIEW_COLS = ["interview1", "interview2", "interview3", "hr_interview"]


def to_date(v):
    if v is None or v == "" or (isinstance(v, float) and pd.isna(v)):
        return None
    try:
        return date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def norm(v):
    """把表格里的值统一成能和数据库比较 / 写入的形式"""
    if v is None:
        return None
    if isinstance(v, (bool, np.bool_)):
        return int(bool(v))
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, (date, pd.Timestamp)):
        return v.isoformat()[:10]
    if isinstance(v, np.integer):
        return int(v)
    return v


def collect_changes(before_df: pd.DataFrame, after_df: pd.DataFrame, cols: list[str]) -> dict:
    """对比编辑前后的表格，返回 {id: {列: 新值}}"""
    orig = before_df.set_index("id")
    out = {}
    for row in after_df.itertuples(index=False):
        row = row._asdict()
        before = orig.loc[row["id"]]
        changes = {c: norm(row[c]) for c in cols if c != "id" and norm(row[c]) != norm(before[c])}
        if changes:
            out[int(row["id"])] = changes
    return out


st.title("📮 投递追踪")

df = db.list_df()

# ---------- 顶部指标 ----------
applied = df[df["status"] != "待投递"]
n_applied = len(applied)
n_interview = int(applied[INTERVIEW_COLS].any(axis=1).sum()) if n_applied else 0
c1, c2, c3, c4 = st.columns(4)
c1.metric("已投递", n_applied)
c2.metric("流程中", int((df["status"] == "流程中").sum()))
c3.metric("进面率", f"{n_interview / n_applied:.0%}" if n_applied else "—")
c4.metric("Offer", int((df["status"] == "Offer").sum()))

tab_list, tab_add, tab_stats = st.tabs(["投递列表", "新增投递", "统计"])

# ---------- 投递列表 ----------
with tab_list:
    if df.empty:
        st.info("还没有记录，去「新增投递」加一条吧。")
    else:
        f1, f2 = st.columns([2, 3])
        status_filter = f1.multiselect("按状态筛选", db.STATUSES)
        keyword = f2.text_input("搜索公司 / 岗位 / 备注")
        view = df.copy()
        if status_filter:
            view = view[view["status"].isin(status_filter)]
        if keyword:
            mask = view[["company", "position", "notes"]].fillna("").apply(
                lambda col: col.str.contains(keyword, case=False, regex=False)).any(axis=1)
            view = view[mask]

        # 下一步日期已到 / 已过的放前面提醒
        today = date.today()
        due = view[view["next_date"].apply(lambda v: (d := to_date(v)) is not None and d <= today)
                   & view["status"].isin(["已投递", "流程中"])]
        if not due.empty:
            st.warning("⏰ 今天或已过期的待办：" + "；".join(
                f"{r.company}·{r.position}：{r.next_step or '跟进'}（{r.next_date}）" for r in due.itertuples()))

        cols = ["id", "company", "position", "status", *STAGE_COLS, "applied_date",
                "resume_version", "channel", "city", "next_step", "next_date", "notes"]
        edit_df = view[cols].copy()
        for c in ("applied_date", "next_date"):
            edit_df[c] = pd.to_datetime(edit_df[c], errors="coerce")

        cfg = {c: st.column_config.Column(db.LABELS[c]) for c in cols}
        cfg["id"] = st.column_config.NumberColumn("ID", disabled=True, width="small")
        cfg["status"] = st.column_config.SelectboxColumn("状态", options=db.STATUSES, required=True)
        for c in STAGE_COLS:
            cfg[c] = st.column_config.CheckboxColumn(db.STAGES[c], width="small")
        cfg["applied_date"] = st.column_config.DateColumn("投递日期", format="YYYY-MM-DD")
        cfg["next_date"] = st.column_config.DateColumn("下一步日期", format="YYYY-MM-DD")

        edited = st.data_editor(edit_df, column_config=cfg, hide_index=True,
                                width="stretch", key="editor")

        if st.button("💾 保存修改", type="primary"):
            all_changes = collect_changes(edit_df, edited, cols)
            for app_id, changes in all_changes.items():
                db.update(app_id, changes)
            n_changed = len(all_changes)
            st.toast(f"已保存 {n_changed} 条修改" if n_changed else "没有改动")
            st.rerun()

        with st.expander("查看 JD / 删除记录"):
            options = {f"#{r.id} {r.company} · {r.position}": r.id for r in view.itertuples()}
            picked = st.selectbox("选择一条记录", list(options))
            if picked:
                rec = df[df["id"] == options[picked]].iloc[0]
                if rec["jd_url"]:
                    st.markdown(f"JD 链接：{rec['jd_url']}")
                st.text_area("JD 原文", rec["jd_text"] or "（未保存）", height=200, disabled=True)
                if st.checkbox("确认删除这条记录（不可恢复）"):
                    if st.button("删除", type="secondary"):
                        db.delete([options[picked]])
                        st.rerun()

        st.download_button("导出 CSV", df.rename(columns=db.LABELS).to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"投递记录_{today}.csv", mime="text/csv")

# ---------- 新增投递 ----------
with tab_add:
    with st.expander("✨ 粘贴 JD，让 AI 填公司 / 岗位 / 城市（可选）"):
        jd_input = st.text_area("JD 原文", height=200, key="jd_input")
        if st.button("AI 识别", disabled=not jd_input.strip()):
            with st.spinner("识别中…"):
                try:
                    info = llm.extract_jd(jd_input)
                    st.session_state["prefill"] = {**info, "jd_text": jd_input}
                    st.success("已填入下方表单，检查一下再保存")
                except Exception as e:  # noqa: BLE001
                    st.error(f"识别失败：{e}（可以去「模型设置」测试连接）")

    pre = st.session_state.get("prefill", {})
    versions = db.resume_versions()

    with st.form("add_form", clear_on_submit=True):
        a1, a2, a3 = st.columns(3)
        company = a1.text_input("公司 *", value=pre.get("company", ""))
        position = a2.text_input("岗位 *", value=pre.get("position", ""))
        city = a3.text_input("城市", value=pre.get("city", "") or "上海")

        b1, b2, b3 = st.columns(3)
        channel = b1.selectbox("渠道", ["BOSS直聘", "官网", "猎聘", "智联", "前程无忧", "LinkedIn", "内推", "其他"])
        applied_date = b2.date_input("投递日期", value=date.today())
        status = b3.selectbox("状态", db.STATUSES, index=1)

        r1, r2 = st.columns(2)
        resume_pick = r1.selectbox("简历版本（resumes 文件夹里的文件）", ["", *versions])
        resume_new = r2.text_input("或手动填写版本名", placeholder="例：数据分析版 v2")

        jd_url = st.text_input("JD 链接")
        notes = st.text_area("备注", value=pre.get("summary", ""), height=120)

        n1, n2 = st.columns(2)
        next_step = n1.text_input("下一步", placeholder="例：周五前做完笔试")
        next_date = n2.date_input("下一步日期", value=None)

        if st.form_submit_button("添加", type="primary"):
            if not company.strip() or not position.strip():
                st.error("公司和岗位必填")
            else:
                db.add({
                    "company": company.strip(), "position": position.strip(), "city": city.strip(),
                    "channel": channel, "applied_date": applied_date.isoformat() if applied_date else None,
                    "status": status, "resume_version": resume_new.strip() or resume_pick,
                    "jd_url": jd_url.strip(), "jd_text": pre.get("jd_text", ""), "notes": notes.strip(),
                    "next_step": next_step.strip(), "next_date": next_date.isoformat() if next_date else None,
                })
                st.session_state.pop("prefill", None)
                st.toast(f"已添加：{company} · {position}")
                st.rerun()

# ---------- 统计 ----------
with tab_stats:
    if n_applied == 0:
        st.info("有投递记录后这里会显示转化漏斗。")
    else:
        funnel = pd.DataFrame({
            "环节": ["投递", *db.STAGES.values(), "Offer"],
            "数量": [n_applied, *[int(applied[c].sum()) for c in STAGE_COLS],
                   int((applied["status"] == "Offer").sum())],
        })
        st.subheader("转化漏斗")
        st.altair_chart(
            alt.Chart(funnel).mark_bar().encode(
                x=alt.X("环节", sort=None, axis=alt.Axis(labelAngle=0)), y="数量", tooltip=["环节", "数量"]),
            width="stretch")

        def rate_table(by: str) -> pd.DataFrame:
            g = applied.assign(进面=applied[INTERVIEW_COLS].any(axis=1)).groupby(
                applied[by].replace("", "（未填）"))
            t = pd.DataFrame({"投递数": g.size(), "进面数": g["进面"].sum().astype(int)})
            t["进面率"] = (t["进面数"] / t["投递数"]).map("{:.0%}".format)
            return t.sort_values("投递数", ascending=False)

        s1, s2 = st.columns(2)
        s1.subheader("按简历版本")
        s1.dataframe(rate_table("resume_version"), width="stretch")
        s2.subheader("按渠道")
        s2.dataframe(rate_table("channel"), width="stretch")
