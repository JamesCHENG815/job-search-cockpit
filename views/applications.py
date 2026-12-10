"""投递管理：投递列表（筛选 / 编辑 / 导出）、新增投递（JD 截图或文字识别）、导入 Excel"""
from datetime import date

import pandas as pd
import streamlit as st

from job_agent import db, excel_io, llm, ui

ui.setup()
data = ui.load()
df, ivs, today = data["df"], data["ivs"], data["today"]

ui.page_header("📮 投递管理", f"共 {len(df)} 条投递记录 · 上传 JD 截图自动填表，或导入已有的 Excel")

tab_list, tab_add, tab_import = st.tabs(["📋 投递列表", "➕ 新增投递", "📥 导入 Excel"])

# ---------- 投递列表 ----------
with tab_list:
    if df.empty:
        st.info("还没有记录，去「新增投递」加一条，或者在「导入 Excel」导入已有的表格。")
    else:
        with st.container(border=True):
            f1, f2, f3, f4 = st.columns([2, 2, 2, 3])
            status_filter = f1.multiselect("状态", db.STATUSES, placeholder="全部")
            channel_filter = f2.multiselect("渠道", sorted(c for c in df["channel"].dropna().unique() if c),
                                            placeholder="全部")
            date_range = f3.date_input("投递日期范围", value=(), format="YYYY-MM-DD")
            keyword = f4.text_input("搜索", placeholder="公司 / 岗位 / 备注")
        view = df.copy()
        if status_filter:
            view = view[view["status"].isin(status_filter)]
        if channel_filter:
            view = view[view["channel"].isin(channel_filter)]
        if len(date_range) == 2:
            d = pd.to_datetime(view["applied_date"], errors="coerce").dt.date
            view = view[(d >= date_range[0]) & (d <= date_range[1])]
        if keyword:
            mask = view[["company", "position", "notes"]].fillna("").apply(
                lambda col: col.str.contains(keyword, case=False, regex=False)).any(axis=1)
            view = view[mask]

        # 下一步日期已到 / 已过的放前面提醒
        due = view[view["next_date"].apply(lambda v: (d := ui.to_date(v)) is not None and d <= today)
                   & view["status"].isin(ui.ACTIVE)]
        if not due.empty:
            st.warning("⏰ 今天或已过期的待办：" + "；".join(
                f"{r.company}·{r.position}：{r.next_step or '跟进'}（{r.next_date}）" for r in due.itertuples()))

        cols = ["id", "company", "position", "status", *ui.STAGE_COLS, "contact_date", "applied_date",
                "resume_version", "channel", "city", "next_step", "next_date", "notes"]
        edit_df = view[cols].copy()
        edit_df.insert(4, "progress", view["progress"])
        for c in ("contact_date", "applied_date", "next_date"):
            edit_df[c] = pd.to_datetime(edit_df[c], errors="coerce")

        cfg = {c: st.column_config.Column(db.LABELS[c]) for c in cols}
        cfg["company"] = st.column_config.TextColumn("公司", width="medium")
        cfg["position"] = st.column_config.TextColumn("岗位", width="medium")
        cfg["id"] = st.column_config.NumberColumn("ID", disabled=True, width="small")
        cfg["progress"] = st.column_config.SelectboxColumn(
            "当前进度", options=ui.PROGRESS_OPTIONS, required=True, width="small",
            help="选「自我放弃」= 状态改成放弃；选某个环节 = 勾上它（后面的环节取消）。也可以直接勾右边的环节")
        cfg["status"] = st.column_config.SelectboxColumn("状态", options=db.STATUSES, required=True)
        for c in ui.STAGE_COLS:
            cfg[c] = st.column_config.CheckboxColumn(db.STAGES[c], width="small")
        for c in ("contact_date", "applied_date", "next_date"):
            cfg[c] = st.column_config.DateColumn(db.LABELS[c], format="YYYY-MM-DD")

        st.caption(f"筛选出 {len(view)} 条（全部 {len(df)} 条），表格里可以直接改，改完点保存")
        edited = st.data_editor(edit_df, column_config=cfg, hide_index=True, width="stretch", key="editor")

        # 导出当前筛选结果，附上面试安排
        slots = ivs.groupby("app_id").apply(
            lambda g: "；".join(f"{db.STAGES.get(r.stage, r.stage)} {ui.fmt_slot(r.scheduled_at)} {r.result}"
                               for r in g.itertuples()), include_groups=False) if not ivs.empty else pd.Series()
        export = view.drop(columns=["progress"]).assign(
            当前进度=view["progress"], 面试安排=view["id"].map(slots).fillna("")).drop(
            columns=["created_at", "updated_at"]).rename(columns=db.LABELS)

        b1, b2, b3, _ = st.columns([1.2, 1, 1, 3])
        if b1.button("💾 保存修改", type="primary", width="stretch"):
            all_changes = ui.collect_changes(edit_df, edited, cols)
            # 「当前进度」改了的，换算成状态 / 环节勾选；和同一行手动改的冲突时以当前进度为准
            before = edit_df.set_index("id")
            for r in edited.itertuples(index=False):
                old = before.loc[r.id]
                if r.progress != old["progress"]:
                    ch = ui.progress_changes(old.to_dict(), r.progress)
                    if ch:
                        all_changes.setdefault(int(r.id), {}).update(ch)
            for app_id, changes in all_changes.items():
                db.update(app_id, changes)
            n_changed = len(all_changes)
            st.toast(f"已保存 {n_changed} 条修改" if n_changed else "没有改动")
            st.rerun()
        b2.download_button("导出 Excel", excel_io.to_xlsx(export), file_name=f"投递记录_{today}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           help="导出上面筛选出来的记录", width="stretch")
        b3.download_button("导出 CSV", export.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"投递记录_{today}.csv", mime="text/csv",
                           help="导出上面筛选出来的记录", width="stretch")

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
    left, right = st.columns([2, 3], gap="medium")
    with left.container(border=True):
        st.markdown("##### ✨ AI 识别 JD")
        st.caption("上传截图或粘贴文字，自动填右边的表单")
        t_img, t_text = st.tabs(["📷 截图", "📋 文字"])
        with t_img:
            can_see = ui.capability_note("vision", "当前模型不能看图，识别不了截图：换个能看图的模型，或用「文字」粘贴 JD")
            shots = st.file_uploader("JD 截图（一个岗位截了好几张可以一起传，按顺序选）",
                                     type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True,
                                     key=f"jd_shots_{st.session_state.get('shots_gen', 0)}", disabled=not can_see)
            if shots:
                st.image([f.getvalue() for f in shots], width=96)
            if st.button("识别截图", disabled=not shots, type="primary", width="stretch"):
                with st.spinner("识别中…"):
                    try:
                        st.session_state["prefill"] = llm.extract_jd_images(
                            [(f.getvalue(), f.type or "image/png") for f in shots])
                        st.success("已填入表单，检查一下再保存")
                    except Exception as e:  # noqa: BLE001
                        st.error(f"识别失败：{e}（可以去「模型设置」测试连接）")
            st.caption("截图比文字更费额度：一张图约 1000 token，同样的文字约 200 token")
        with t_text:
            jd_input = st.text_area("JD 原文", height=220, key="jd_input")
            if st.button("AI 识别", disabled=not jd_input.strip(), width="stretch"):
                with st.spinner("识别中…"):
                    try:
                        info = llm.extract_jd(jd_input)
                        st.session_state["prefill"] = {**info, "jd_text": jd_input}
                        st.success("已填入表单，检查一下再保存")
                    except Exception as e:  # noqa: BLE001
                        st.error(f"识别失败：{e}（可以去「模型设置」测试连接）")

    pre = st.session_state.get("prefill", {})
    versions = db.resume_versions()

    with right.form("add_form", clear_on_submit=True):
        st.markdown("##### 📝 投递信息")
        a1, a2, a3 = st.columns([2, 2, 1])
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
        jd_text = st.text_area("JD 原文（截图识别的结果可以在这里改错字）", value=pre.get("jd_text", ""), height=140)
        notes = st.text_area("备注", value=pre.get("summary", ""), height=110)

        n1, n2 = st.columns(2)
        next_step = n1.text_input("下一步", placeholder="例：周五前做完笔试")
        next_date = n2.date_input("下一步日期", value=None)

        if st.form_submit_button("添加投递", type="primary", width="stretch"):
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

# ---------- 导入 Excel ----------
with tab_import:
    with st.container(border=True):
        c1, c2 = st.columns([3, 1], vertical_alignment="center")
        c1.markdown("##### 📥 导入已有的投递表格\n列名不用和系统一样，导入前可以调整对应关系。")
        c2.download_button("下载导入模板", excel_io.template_xlsx(), file_name="投递记录导入模板.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           width="stretch")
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

            with st.container(border=True):
                st.markdown("##### 列对应关系")
                st.caption("左边是系统字段，选你表格里对应的列（已自动猜好，不对就改）")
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
                    prev = pd.DataFrame(to_import).drop(columns=["_stage_dates"], errors="ignore")
                    for c in ui.STAGE_COLS:
                        prev[c] = prev[c].astype(bool)
                    st.dataframe(prev.rename(columns=db.LABELS), width="stretch", hide_index=True)
                    n_ticked = sum(any(r[c] for c in ui.STAGE_COLS) for r in to_import)
                    make_iv = st.checkbox(
                        f"同时生成面试记录（{n_ticked} 条投递勾了环节）", value=True, disabled=not n_ticked,
                        help="每个勾上的环节记一场面试，「约到面试」才会算上。环节列里填的是日期就当面试日期，"
                             "约到日期取它（晚于今天的取今天）；只写了「是 / ✓」的，约到日期用投递日期估算。电话面会记录，但不算约到面试")
                    if st.button(f"导入 {len(to_import)} 条", type="primary"):
                        added = [(db.add(r), r.get("_stage_dates", {})) for r in to_import]
                        n_iv = 0
                        if make_iv and n_ticked:
                            dates = dict(added)
                            new = db.list_df()
                            new = new[new["id"].isin(dates)]
                            rows = []
                            for r in ui.backfill_rows(new, pd.DataFrame()).itertuples():
                                d = dates[r.app_id].get(r.stage)
                                result = r.结果
                                if d and d >= today.isoformat() and result == "已面待结果":
                                    result = "待面试"  # 填的面试日期还没到
                                rows.append({"app_id": r.app_id, "stage": r.stage, "scheduled_at": d,
                                             # 约到日期：填了面试日期就用它，但不晚于今天（还没面的，至少今天已经约到了）
                                             "booked_date": min(d, today.isoformat()) if d else (
                                                 r.约到日期.isoformat() if r.约到日期 else None),
                                             "result": result, "notes": "导入 Excel 时按勾选生成"})
                            n_iv = db.bulk_add_interviews(rows)
                        st.session_state["import_gen"] = st.session_state.get("import_gen", 0) + 1
                        st.toast(f"已导入 {len(to_import)} 条" + (f"，生成 {n_iv} 条面试记录" if n_iv else ""))
                        st.rerun()
