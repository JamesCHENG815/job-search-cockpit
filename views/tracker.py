from datetime import date, datetime, time, timedelta

import altair as alt
import numpy as np
import pandas as pd
import streamlit as st

from job_agent import db, excel_io, llm

STAGE_COLS = list(db.STAGES)
INTERVIEW_COLS = ["interview1", "interview2", "interview3", "hr_interview"]
STAGE_BY_LABEL = {v: k for k, v in db.STAGES.items()}
ACTIVE = ["已投递", "流程中"]
WEEKDAYS = "一二三四五六日"
METRIC_COLORS = {"沟通公司": "#4C78A8", "投递简历": "#F58518", "约到面试": "#54A24B"}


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


def collect_changes(before_df: pd.DataFrame, after_df: pd.DataFrame, cols: list[str], conv=norm) -> dict:
    """对比编辑前后的表格，返回 {id: {列: 新值}}"""
    orig = before_df.set_index("id")
    out = {}
    for row in after_df.itertuples(index=False):
        row = row._asdict()
        before = orig.loc[row["id"]]
        changes = {c: conv(row[c]) for c in cols if c != "id" and conv(row[c]) != conv(before[c])}
        if changes:
            out[int(row["id"])] = changes
    return out


def progress(row) -> str:
    """当前进度：走到的最后一个环节"""
    if row["status"] == "Offer":
        return "Offer"
    for c in reversed(STAGE_COLS):
        if row[c]:
            return db.STAGES[c]
    return "未进面" if row["status"] in ACTIVE else "—"


def fmt_slot(s) -> str:
    """'2026-12-10 14:00' -> '12-10 周四 14:00'"""
    ts = pd.to_datetime(s, errors="coerce")
    if pd.isna(ts):
        return "时间未定"
    return f"{ts:%m-%d} 周{WEEKDAYS[ts.weekday()]} {ts:%H:%M}"


def day_counts(dates: pd.Series, keys: pd.Series | None = None) -> pd.Series:
    """按天计数；给了 keys 就按天数不重复的 key（同一天沟通同一家公司的多个岗位只算一家）"""
    d = pd.to_datetime(dates, errors="coerce").dt.date
    if keys is None:
        return d.value_counts()
    return pd.DataFrame({"d": d, "k": keys}).dropna().groupby("d")["k"].nunique()


st.title("📮 投递追踪")

df = db.list_df()
ivs = db.interviews_df()
df["progress"] = df.apply(progress, axis=1) if not df.empty else pd.Series(dtype=str)

today = date.today()
daily = {
    "沟通公司": day_counts(df["contact_date"], df["company"]),
    "投递简历": day_counts(df.loc[df["status"] != "待投递", "applied_date"]),
    "约到面试": day_counts(ivs["booked_date"]),
}

# ---------- 顶部指标 ----------
applied = df[df["status"] != "待投递"]
n_applied = len(applied)
n_interview = int(applied[INTERVIEW_COLS].any(axis=1).sum()) if n_applied else 0
# 未来 7 天的面试
upcoming = ivs[ivs["result"] == "待面试"].copy()
upcoming["ts"] = pd.to_datetime(upcoming["scheduled_at"], errors="coerce")
upcoming = upcoming[(upcoming["ts"] >= pd.Timestamp(today)) & (upcoming["ts"] < pd.Timestamp(today + timedelta(days=8)))]

m = st.columns(4)
m[0].metric("已投递", n_applied)
m[1].metric("流程中", int((df["status"] == "流程中").sum()))
m[2].metric("进面率", f"{n_interview / n_applied:.0%}" if n_applied else "—")
m[3].metric("Offer", int((df["status"] == "Offer").sum()))
m = st.columns(4)
for col, (name, s) in zip(m, daily.items()):
    t, y = int(s.get(today, 0)), int(s.get(today - timedelta(days=1), 0))
    col.metric(f"今日{name[:2]}", t, delta=t - y, help=f"今天{name}数，箭头是和昨天比")
m[3].metric("未来 7 天面试", len(upcoming))
if not upcoming.empty:
    st.info("📅 **接下来的面试**\n\n" + "\n".join(
        f"- **{fmt_slot(r.scheduled_at)}** · {r.company} · {r.position} · {db.STAGES.get(r.stage, r.stage)}"
        + (f" · {r.mode}" if r.mode else "") + (f" · {r.location}" if r.location else "")
        for r in upcoming.sort_values("ts").itertuples()))

# ---------- 顶部图表 ----------
if not df.empty:
    g1, g2 = st.columns([3, 2])
    with g1:
        st.markdown("**每日动态**")
        n_days = st.segmented_control("范围", [7, 14, 30], default=14, format_func=lambda d: f"近{d}天",
                                      label_visibility="collapsed") or 14
        days = [today - timedelta(days=i) for i in range(n_days - 1, -1, -1)]
        long = pd.DataFrame([{"日期": f"{d:%m-%d}", "星期": f"周{WEEKDAYS[d.weekday()]}", "指标": name,
                              "数量": int(s.get(d, 0))} for d in days for name, s in daily.items()])
        st.altair_chart(
            alt.Chart(long).mark_bar(cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(
                x=alt.X("日期:N", sort=None, title=None, axis=alt.Axis(labelAngle=0 if n_days <= 14 else -45)),
                xOffset=alt.XOffset("指标:N", sort=list(METRIC_COLORS)),
                y=alt.Y("数量:Q", title=None, axis=alt.Axis(tickMinStep=1)),
                color=alt.Color("指标:N", sort=list(METRIC_COLORS), title=None,
                                scale=alt.Scale(domain=list(METRIC_COLORS), range=list(METRIC_COLORS.values())),
                                legend=alt.Legend(orient="top")),
                tooltip=["日期", "星期", "指标", "数量"],
            ).properties(height=260),
            width="stretch")
    with g2:
        st.markdown("**当前面试进度**（已投递 / 流程中的岗位）")
        order = ["未进面", *db.STAGES.values()]
        active = df[df["status"].isin(ACTIVE)]
        prog = active["progress"].value_counts().reindex(order, fill_value=0).rename_axis("进度").reset_index(
            name="岗位数")
        bars = alt.Chart(prog).encode(
            y=alt.Y("进度:N", sort=order, title=None),
            x=alt.X("岗位数:Q", title=None, axis=alt.Axis(tickMinStep=1)),
            tooltip=["进度", "岗位数"])
        st.altair_chart((bars.mark_bar(color="#4C78A8", cornerRadiusEnd=2)
                         + bars.mark_text(align="left", dx=4).encode(text="岗位数:Q")).properties(height=260),
                        width="stretch")

tab_list, tab_add, tab_iv, tab_import, tab_stats = st.tabs(["投递列表", "新增投递", "面试安排", "导入 Excel", "统计"])

# ---------- 投递列表 ----------
with tab_list:
    if df.empty:
        st.info("还没有记录，去「新增投递」加一条，或者在「导入 Excel」导入已有的表格。")
    else:
        f1, f2, f3, f4 = st.columns([2, 2, 2, 3])
        status_filter = f1.multiselect("状态", db.STATUSES)
        channel_filter = f2.multiselect("渠道", sorted(c for c in df["channel"].dropna().unique() if c))
        applied_dates = pd.to_datetime(df["applied_date"], errors="coerce")
        date_range = f3.date_input("投递日期范围", value=(), format="YYYY-MM-DD")
        keyword = f4.text_input("搜索公司 / 岗位 / 备注")
        view = df.copy()
        if status_filter:
            view = view[view["status"].isin(status_filter)]
        if channel_filter:
            view = view[view["channel"].isin(channel_filter)]
        if len(date_range) == 2:
            d = applied_dates.loc[view.index].dt.date
            view = view[(d >= date_range[0]) & (d <= date_range[1])]
        if keyword:
            mask = view[["company", "position", "notes"]].fillna("").apply(
                lambda col: col.str.contains(keyword, case=False, regex=False)).any(axis=1)
            view = view[mask]

        # 下一步日期已到 / 已过的放前面提醒
        due = view[view["next_date"].apply(lambda v: (d := to_date(v)) is not None and d <= today)
                   & view["status"].isin(ACTIVE)]
        if not due.empty:
            st.warning("⏰ 今天或已过期的待办：" + "；".join(
                f"{r.company}·{r.position}：{r.next_step or '跟进'}（{r.next_date}）" for r in due.itertuples()))

        cols = ["id", "company", "position", "status", *STAGE_COLS, "contact_date", "applied_date",
                "resume_version", "channel", "city", "next_step", "next_date", "notes"]
        edit_df = view[cols].copy()
        edit_df.insert(4, "progress", view["progress"])
        for c in ("contact_date", "applied_date", "next_date"):
            edit_df[c] = pd.to_datetime(edit_df[c], errors="coerce")

        cfg = {c: st.column_config.Column(db.LABELS[c]) for c in cols}
        cfg["id"] = st.column_config.NumberColumn("ID", disabled=True, width="small")
        cfg["progress"] = st.column_config.TextColumn("当前进度", disabled=True, width="small")
        cfg["status"] = st.column_config.SelectboxColumn("状态", options=db.STATUSES, required=True)
        for c in STAGE_COLS:
            cfg[c] = st.column_config.CheckboxColumn(db.STAGES[c], width="small")
        for c in ("contact_date", "applied_date", "next_date"):
            cfg[c] = st.column_config.DateColumn(db.LABELS[c], format="YYYY-MM-DD")

        st.caption(f"共 {len(view)} 条（全部 {len(df)} 条）")
        edited = st.data_editor(edit_df, column_config=cfg, hide_index=True,
                                width="stretch", key="editor")

        b1, b2, b3, _ = st.columns([1, 1, 1, 3])
        if b1.button("💾 保存修改", type="primary"):
            all_changes = collect_changes(edit_df, edited, cols)
            for app_id, changes in all_changes.items():
                db.update(app_id, changes)
            n_changed = len(all_changes)
            st.toast(f"已保存 {n_changed} 条修改" if n_changed else "没有改动")
            st.rerun()

        # 导出当前筛选结果，附上面试安排
        slots = ivs.groupby("app_id").apply(
            lambda g: "；".join(f"{db.STAGES.get(r.stage, r.stage)} {fmt_slot(r.scheduled_at)} {r.result}"
                               for r in g.itertuples()), include_groups=False) if not ivs.empty else pd.Series()
        export = view.drop(columns=["progress"]).assign(
            当前进度=view["progress"], 面试安排=view["id"].map(slots).fillna("")).drop(
            columns=["created_at", "updated_at"]).rename(columns=db.LABELS)
        b2.download_button("导出 Excel", excel_io.to_xlsx(export), file_name=f"投递记录_{today}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           help="导出上面筛选出来的记录")
        b3.download_button("导出 CSV", export.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"投递记录_{today}.csv", mime="text/csv", help="导出上面筛选出来的记录")

        with st.expander("查看 JD / 删除记录"):
            options = {f"#{r.id} {r.company} · {r.position}": r.id for r in view.itertuples()}
            picked = st.selectbox("选择一条记录", list(options))
            if picked:
                rec = df[df["id"] == options[picked]].iloc[0]
                if rec["jd_url"]:
                    st.markdown(f"JD 链接：{rec['jd_url']}")
                st.text_area("JD 原文", rec["jd_text"] or "（未保存）", height=200, disabled=True)
                if st.checkbox("确认删除这条记录（不可恢复，面试安排也会一起删掉）"):
                    if st.button("删除", type="secondary"):
                        db.delete([options[picked]])
                        st.rerun()

# ---------- 新增投递 ----------
with tab_add:
    with st.expander("✨ 上传 JD 截图或粘贴 JD，让 AI 填公司 / 岗位 / 城市（可选）", expanded=True):
        t_img, t_text = st.tabs(["📷 上传截图", "📋 粘贴文字"])
        with t_img:
            shots = st.file_uploader("JD 截图（一个岗位截了好几张可以一起传，按顺序选）",
                                     type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True,
                                     key=f"jd_shots_{st.session_state.get('shots_gen', 0)}")
            if shots:
                st.image([f.getvalue() for f in shots], width=160)
            if st.button("识别截图", disabled=not shots, type="primary"):
                with st.spinner("识别中…"):
                    try:
                        info = llm.extract_jd_images([(f.getvalue(), f.type or "image/png") for f in shots])
                        st.session_state["prefill"] = info
                        st.success("已填入下方表单，检查一下再保存")
                    except Exception as e:  # noqa: BLE001
                        st.error(f"识别失败：{e}（可以去「模型设置」测试连接）")
            st.caption("截图比粘贴文字更费额度（一张图约 1000 token，同样的文字约 200 token）")
        with t_text:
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

        b1, b2, b3, b4 = st.columns(4)
        channel = b1.selectbox("渠道", ["BOSS直聘", "官网", "猎聘", "智联", "前程无忧", "LinkedIn", "内推", "其他"])
        contact_date = b2.date_input("沟通日期", value=date.today(), help="第一次和 HR 沟通 / 打招呼的日期")
        applied_date = b3.date_input("投递日期", value=date.today(), help="发出简历的日期，还没投可以清空")
        status = b4.selectbox("状态", db.STATUSES, index=1)

        r1, r2 = st.columns(2)
        resume_pick = r1.selectbox("简历版本（resumes 文件夹里的文件）", ["", *versions])
        resume_new = r2.text_input("或手动填写版本名", placeholder="例：数据分析版 v2")

        jd_url = st.text_input("JD 链接")
        jd_text = st.text_area("JD 原文（截图识别的结果可以在这里改错字）", value=pre.get("jd_text", ""), height=150)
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
                    "channel": channel, "contact_date": contact_date.isoformat() if contact_date else None,
                    "applied_date": applied_date.isoformat() if applied_date else None,
                    "status": status, "resume_version": resume_new.strip() or resume_pick,
                    "jd_url": jd_url.strip(), "jd_text": jd_text.strip(), "notes": notes.strip(),
                    "next_step": next_step.strip(), "next_date": next_date.isoformat() if next_date else None,
                })
                st.session_state.pop("prefill", None)
                st.session_state["shots_gen"] = st.session_state.get("shots_gen", 0) + 1  # 清空已上传的截图
                st.toast(f"已添加：{company} · {position}")
                st.rerun()

# ---------- 面试安排 ----------
with tab_iv:
    if df.empty:
        st.info("先添加投递记录，再来记约到的面试。")
    else:
        st.markdown("**记一场约到的面试**（会自动勾上对应环节、状态改成流程中）")
        pool = pd.concat([df[df["status"].isin(ACTIVE)], df[~df["status"].isin(ACTIVE)]])
        app_opts = {f"#{r.id} {r.company} · {r.position}（{r.progress}）": r.id for r in pool.itertuples()}
        picked = st.selectbox("哪个岗位", list(app_opts), key="iv_app")
        cur = pool[pool["id"] == app_opts[picked]].iloc[0]
        # 默认选当前进度的下一个环节
        labels = list(db.STAGES.values())
        nxt = labels.index(cur["progress"]) + 1 if cur["progress"] in labels else 1
        with st.form("iv_form", clear_on_submit=True):
            i1, i2, i3, i4 = st.columns(4)
            stage = i1.selectbox("环节", labels, index=min(nxt, len(labels) - 1))
            iv_date = i2.date_input("面试日期", value=today + timedelta(days=1))
            iv_time = i3.time_input("面试时间", value=time(14, 0), step=900)
            booked = i4.date_input("哪天约到的", value=today, help="用来统计每日约到几场面试")
            j1, j2 = st.columns([1, 3])
            mode = j1.selectbox("形式", db.INTERVIEW_MODES)
            location = j2.text_input("地点 / 会议链接")
            iv_notes = st.text_input("备注", placeholder="例：面试官是业务负责人，准备项目复盘")
            if st.form_submit_button("添加面试", type="primary"):
                db.add_interview(app_opts[picked], STAGE_BY_LABEL[stage],
                                 datetime.combine(iv_date, iv_time).strftime("%Y-%m-%d %H:%M"),
                                 booked.isoformat() if booked else None, mode, location.strip(), iv_notes.strip())
                st.toast(f"已添加：{cur['company']} · {stage} · {iv_date:%m-%d} {iv_time:%H:%M}")
                st.rerun()

        st.divider()
        if ivs.empty:
            st.caption("还没有面试安排。")
        else:
            st.markdown("**全部面试安排**（可以直接改时间、结果）")
            iv_cols = ["stage", "scheduled_at", "booked_date", "mode", "location", "result", "notes"]
            iv_edit = ivs[["id", "company", "position", *iv_cols]].copy()
            iv_edit["stage"] = iv_edit["stage"].map(db.STAGES)
            iv_edit["scheduled_at"] = pd.to_datetime(iv_edit["scheduled_at"], errors="coerce")
            iv_edit["booked_date"] = pd.to_datetime(iv_edit["booked_date"], errors="coerce")
            iv_cfg = {
                "id": st.column_config.NumberColumn("ID", disabled=True, width="small"),
                "company": st.column_config.TextColumn("公司", disabled=True),
                "position": st.column_config.TextColumn("岗位", disabled=True),
                "stage": st.column_config.SelectboxColumn("环节", options=labels, required=True),
                "scheduled_at": st.column_config.DatetimeColumn("面试时间", format="YYYY-MM-DD HH:mm", step=900),
                "booked_date": st.column_config.DateColumn("约到日期", format="YYYY-MM-DD"),
                "mode": st.column_config.SelectboxColumn("形式", options=db.INTERVIEW_MODES),
                "location": st.column_config.TextColumn("地点 / 链接"),
                "result": st.column_config.SelectboxColumn("结果", options=db.INTERVIEW_RESULTS, required=True),
                "notes": st.column_config.TextColumn("备注"),
            }
            iv_after = st.data_editor(iv_edit, column_config=iv_cfg, hide_index=True, width="stretch",
                                      key="iv_editor")

            def iv_norm(v):
                if isinstance(v, (pd.Timestamp, datetime)) and not pd.isna(v):
                    return v.strftime("%Y-%m-%d %H:%M")
                return norm(v)

            c1, c2 = st.columns([1, 3])
            if c1.button("💾 保存面试修改", type="primary"):
                changes = collect_changes(iv_edit, iv_after, iv_cols, conv=iv_norm)
                for iv_id, ch in changes.items():
                    if "stage" in ch:
                        ch["stage"] = STAGE_BY_LABEL[ch["stage"]]
                    if "booked_date" in ch and ch["booked_date"]:
                        ch["booked_date"] = ch["booked_date"][:10]
                    db.update_interview(iv_id, ch)
                st.toast(f"已保存 {len(changes)} 条修改" if changes else "没有改动")
                st.rerun()
            with c2.popover("删除面试安排"):
                del_opts = {f"#{r.id} {r.company} · {db.STAGES.get(r.stage, r.stage)} · {fmt_slot(r.scheduled_at)}": r.id
                            for r in ivs.itertuples()}
                to_del = st.multiselect("选择要删除的", list(del_opts))
                if st.button("删除所选", disabled=not to_del):
                    db.delete_interviews([del_opts[k] for k in to_del])
                    st.rerun()

# ---------- 导入 Excel ----------
with tab_import:
    st.markdown("已经用 Excel 记过投递的，可以直接导进来。列名不用和系统一样，导入前可以调整对应关系。")
    st.download_button("下载导入模板（.xlsx）", excel_io.template_xlsx(), file_name="投递记录导入模板.xlsx",
                       mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    up = st.file_uploader("上传 Excel / CSV", type=["xlsx", "xlsm", "csv"],
                          key=f"import_{st.session_state.get('import_gen', 0)}")
    if up:
        try:
            sheets = excel_io.read_file(up.name, up.getvalue())
            if not sheets:
                st.warning("表格里没有数据。")
        except Exception as e:  # noqa: BLE001
            st.error(f"读取失败：{e}")
            sheets = {}
        if sheets:
            sheet = st.selectbox("工作表", list(sheets)) if len(sheets) > 1 else next(iter(sheets))
            raw = sheets[sheet]
            with st.expander(f"原始表格（{len(raw)} 行）", expanded=False):
                st.dataframe(raw.head(50), width="stretch", hide_index=True)

            st.markdown("**列对应关系**：左边是系统字段，选你表格里对应的列（自动猜的，不对就改）")
            guess = excel_io.guess_mapping(list(raw.columns))
            none = "（不导入）"
            mapping = {}
            grid = st.columns(4)
            for i, f in enumerate(excel_io.IMPORT_FIELDS):
                opts = [none, *raw.columns]
                label = db.LABELS[f] + (" *" if f in excel_io.REQUIRED else "")
                sel = grid[i % 4].selectbox(label, opts, index=opts.index(guess[f]) if guess[f] else 0,
                                            key=f"map_{f}_{up.file_id}_{sheet}")
                mapping[f] = None if sel == none else sel

            if not mapping["company"] or not mapping["position"]:
                st.error("公司和岗位必须对应到一列。")
            else:
                records, skipped = excel_io.convert(raw, mapping)
                dedup = st.checkbox("跳过系统里已有的（公司 + 岗位相同）", value=True)
                keys = db.existing_keys()
                dup = [r for r in records if (r["company"], r["position"]) in keys]
                to_import = [r for r in records if (r["company"], r["position"]) not in keys] if dedup else records
                st.markdown(f"**预览**：可导入 {len(to_import)} 条"
                            + (f"，跳过重复 {len(dup)} 条" if dedup and dup else "")
                            + (f"，跳过无效 {len(skipped)} 行" if skipped else ""))
                if skipped:
                    st.caption("；".join(skipped[:10]) + ("…" if len(skipped) > 10 else ""))
                if to_import:
                    prev = pd.DataFrame(to_import)
                    for c in STAGE_COLS:
                        prev[c] = prev[c].astype(bool)
                    st.dataframe(prev.rename(columns=db.LABELS), width="stretch", hide_index=True)
                    if st.button(f"导入 {len(to_import)} 条", type="primary"):
                        for r in to_import:
                            db.add(r)
                        st.session_state["import_gen"] = st.session_state.get("import_gen", 0) + 1
                        st.toast(f"已导入 {len(to_import)} 条")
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
