"""投递管理：投递列表（筛选 / 编辑 / 导出）、新增投递（JD 截图或文字识别）、导入 Excel"""
from datetime import date

import pandas as pd
import streamlit as st

from job_agent import db, excel_io, llm, ui
from job_agent.i18n import is_en, t

ui.setup()
data = ui.load()
df, ivs, today = data["df"], data["ivs"], data["today"]

ui.page_header("📮 " + t("投递管理"), t("共 {n} 条投递记录 · 上传 JD 截图自动填表，或导入已有的 Excel", n=len(df)))

tab_list, tab_add, tab_import = st.tabs(["📋 " + t("投递列表"), "➕ " + t("新增投递"), "📥 " + t("导入 Excel")])
# 下拉框里的状态 / 当前进度：数据库存中文，表格里显示当前语言，保存前换回来
CHOICES = {"status": db.STATUSES, "progress": ui.PROGRESS_OPTIONS}
BACK = {c: {t(v): v for v in opts} for c, opts in CHOICES.items()}
CHANNELS = (["LinkedIn", "Seek", "Indeed", "Company website", "Referral", "Recruiter", "Other"] if is_en() else
            ["BOSS直聘", "官网", "猎聘", "智联", "前程无忧", "LinkedIn", "内推", "其他"])

# ---------- 投递列表 ----------
with tab_list:
    if df.empty:
        st.info(t("还没有记录，去「新增投递」加一条，或者在「导入 Excel」导入已有的表格。"))
    else:
        with st.container(border=True):
            f1, f2, f3, f4 = st.columns([2, 2, 2, 3])
            status_filter = f1.multiselect(t("状态"), db.STATUSES, placeholder=t("全部"), format_func=t)
            channel_filter = f2.multiselect(t("渠道"), sorted(c for c in df["channel"].dropna().unique() if c),
                                            placeholder=t("全部"))
            date_range = f3.date_input(t("投递日期范围"), value=(), format="YYYY-MM-DD")
            keyword = f4.text_input(t("搜索"), placeholder=t("公司 / 岗位 / 备注"))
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
            st.warning("⏰ " + t("今天或已过期的待办：") + t("；").join(
                t("{who}：{what}（{when}）", who=f"{r.company}·{r.position}", what=r.next_step or t("跟进"),
                  when=r.next_date) for r in due.itertuples()))

        cols = ["id", "company", "position", "status", *ui.STAGE_COLS, "contact_date", "applied_date",
                "resume_version", "channel", "city", "next_step", "next_date", "notes"]
        edit_df = view[cols].copy()
        edit_df.insert(4, "progress", view["progress"])
        for c in ("contact_date", "applied_date", "next_date"):
            edit_df[c] = pd.to_datetime(edit_df[c], errors="coerce")
        for c in CHOICES:
            edit_df[c] = edit_df[c].map(t)

        cfg = {c: st.column_config.Column(t(db.LABELS[c])) for c in cols}
        cfg["company"] = st.column_config.TextColumn(t("公司"), width="medium")
        cfg["position"] = st.column_config.TextColumn(t("岗位"), width="medium")
        cfg["id"] = st.column_config.NumberColumn("ID", disabled=True, width="small")
        cfg["progress"] = st.column_config.SelectboxColumn(
            t("当前进度"), options=[t(v) for v in ui.PROGRESS_OPTIONS], required=True, width="small",
            help=t("选「自我放弃」= 状态改成放弃；选某个环节 = 勾上它（后面的环节取消）。也可以直接勾右边的环节"))
        cfg["status"] = st.column_config.SelectboxColumn(t("状态"), options=[t(v) for v in db.STATUSES],
                                                         required=True)
        for c in ui.STAGE_COLS:
            cfg[c] = st.column_config.CheckboxColumn(t(db.STAGES[c]), width="small")
        for c in ("contact_date", "applied_date", "next_date"):
            cfg[c] = st.column_config.DateColumn(t(db.LABELS[c]), format="YYYY-MM-DD")

        st.caption(t("筛选出 {n} 条（全部 {total} 条），表格里可以直接改，改完点保存", n=len(view), total=len(df)))
        edited = st.data_editor(edit_df, column_config=cfg, hide_index=True, width="stretch", key="editor")
        # 换回数据库里的中文值，再比较改了什么
        before_df, after_df = edit_df.copy(), edited.copy()
        for c, m in BACK.items():
            before_df[c] = before_df[c].map(lambda v, m=m: m.get(v, v))
            after_df[c] = after_df[c].map(lambda v, m=m: m.get(v, v))

        # 导出当前筛选结果，附上面试安排
        slots = ivs.groupby("app_id").apply(
            lambda g: t("；").join(f"{t(db.STAGES.get(r.stage, r.stage))} {ui.fmt_slot(r.scheduled_at)} {t(r.result)}"
                                  for r in g.itertuples()), include_groups=False) if not ivs.empty else pd.Series()
        export = view.drop(columns=["progress"]).assign(
            status=view["status"].map(t), 当前进度=view["progress"].map(t),
            面试安排=view["id"].map(slots).fillna("")).drop(
            columns=["created_at", "updated_at"]).rename(
            columns={**{k: t(v) for k, v in db.LABELS.items()}, "当前进度": t("当前进度"), "面试安排": t("面试安排")})

        b1, b2, b3, _ = st.columns([1.2, 1, 1, 3])
        if b1.button("💾 " + t("保存修改"), type="primary", width="stretch"):
            all_changes = ui.collect_changes(before_df, after_df, cols)
            # 「当前进度」改了的，换算成状态 / 环节勾选；和同一行手动改的冲突时以当前进度为准
            before = before_df.set_index("id")
            for r in after_df.itertuples(index=False):
                old = before.loc[r.id]
                if r.progress != old["progress"]:
                    ch = ui.progress_changes(old.to_dict(), r.progress)
                    if ch:
                        all_changes.setdefault(int(r.id), {}).update(ch)
            for app_id, changes in all_changes.items():
                db.update(app_id, changes)
            n_changed = len(all_changes)
            st.toast(t("已保存 {n} 条修改", n=n_changed) if n_changed else t("没有改动"))
            st.rerun()
        fname = t("投递记录")
        b2.download_button(t("导出 Excel"), excel_io.to_xlsx(export), file_name=f"{fname}_{today}.xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           help=t("导出上面筛选出来的记录"), width="stretch")
        b3.download_button(t("导出 CSV"), export.to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"{fname}_{today}.csv", mime="text/csv",
                           help=t("导出上面筛选出来的记录"), width="stretch")

        with st.expander(t("查看 JD / 删除记录")):
            options = {f"#{r.id} {r.company} · {r.position}": r.id for r in view.itertuples()}
            picked = st.selectbox(t("选择一条记录"), list(options))
            if picked:
                rec = df[df["id"] == options[picked]].iloc[0]
                if rec["jd_url"]:
                    st.markdown(t("JD 链接：{url}", url=rec["jd_url"]))
                st.text_area(t("JD 原文"), rec["jd_text"] or t("（未保存）"), height=200, disabled=True)
                if st.checkbox(t("确认删除这条记录（不可恢复，面试安排也会一起删掉）")):
                    if st.button(t("删除"), type="secondary"):
                        db.delete([options[picked]])
                        st.rerun()

# ---------- 新增投递 ----------
with tab_add:
    left, right = st.columns([2, 3], gap="medium")
    with left.container(border=True):
        st.markdown("##### ✨ " + t("AI 识别 JD"))
        st.caption(t("上传截图或粘贴文字，自动填右边的表单"))
        t_img, t_text = st.tabs(["📷 " + t("截图"), "📋 " + t("文字")])
        with t_img:
            can_see = ui.capability_note("vision", t("当前模型不能看图，识别不了截图：换个能看图的模型，或用「文字」粘贴 JD"))
            shots = st.file_uploader(t("JD 截图（一个岗位截了好几张可以一起传，按顺序选）"),
                                     type=["png", "jpg", "jpeg", "webp"], accept_multiple_files=True,
                                     key=f"jd_shots_{st.session_state.get('shots_gen', 0)}", disabled=not can_see)
            if shots:
                st.image([f.getvalue() for f in shots], width=96)
            if st.button(t("识别截图"), disabled=not shots, type="primary", width="stretch"):
                with st.spinner(t("识别中…")):
                    try:
                        st.session_state["prefill"] = llm.extract_jd_images(
                            [(f.getvalue(), f.type or "image/png") for f in shots])
                        st.success(t("已填入表单，检查一下再保存"))
                    except Exception as e:  # noqa: BLE001
                        st.error(t("识别失败：{e}（可以去「模型设置」测试连接）", e=e))
            st.caption(t("截图比文字更费额度：一张图约 1000 token，同样的文字约 200 token"))
        with t_text:
            jd_input = st.text_area(t("JD 原文"), height=220, key="jd_input")
            if st.button(t("AI 识别"), disabled=not jd_input.strip(), width="stretch"):
                with st.spinner(t("识别中…")):
                    try:
                        info = llm.extract_jd(jd_input)
                        st.session_state["prefill"] = {**info, "jd_text": jd_input}
                        st.success(t("已填入表单，检查一下再保存"))
                    except Exception as e:  # noqa: BLE001
                        st.error(t("识别失败：{e}（可以去「模型设置」测试连接）", e=e))

    pre = st.session_state.get("prefill", {})
    versions = db.resume_versions()

    with right.form("add_form", clear_on_submit=True):
        st.markdown("##### 📝 " + t("投递信息"))
        a1, a2, a3 = st.columns([2, 2, 1])
        company = a1.text_input(t("公司") + " *", value=pre.get("company", ""))
        position = a2.text_input(t("岗位") + " *", value=pre.get("position", ""))
        city = a3.text_input(t("城市"), value=pre.get("city", "") or ("" if is_en() else "上海"))

        b1, b2, b3, b4 = st.columns(4)
        channel = b1.selectbox(t("渠道"), CHANNELS)
        contact_date = b2.date_input(t("沟通日期"), value=date.today(), help=t("第一次和 HR 沟通 / 打招呼的日期"))
        applied_date = b3.date_input(t("投递日期"), value=date.today(), help=t("发出简历的日期，还没投可以清空"))
        status = b4.selectbox(t("状态"), db.STATUSES, index=1, format_func=t)

        r1, r2 = st.columns(2)
        resume_pick = r1.selectbox(t("简历版本（resumes 文件夹里的文件）"), ["", *versions])
        resume_new = r2.text_input(t("或手动填写版本名"), placeholder=t("例：数据分析版 v2"))

        jd_url = st.text_input(t("JD 链接"))
        jd_text = st.text_area(t("JD 原文（截图识别的结果可以在这里改错字）"), value=pre.get("jd_text", ""), height=140)
        notes = st.text_area(t("备注"), value=pre.get("summary", ""), height=110)

        n1, n2 = st.columns(2)
        next_step = n1.text_input(t("下一步"), placeholder=t("例：周五前做完笔试"))
        next_date = n2.date_input(t("下一步日期"), value=None)

        if st.form_submit_button(t("添加投递"), type="primary", width="stretch"):
            if not company.strip() or not position.strip():
                st.error(t("公司和岗位必填"))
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
                st.toast(t("已添加：{name}", name=f"{company} · {position}"))
                st.rerun()

# ---------- 导入 Excel ----------
with tab_import:
    with st.container(border=True):
        c1, c2 = st.columns([3, 1], vertical_alignment="center")
        c1.markdown("##### 📥 " + t("导入已有的投递表格") + "\n" + t("列名不用和系统一样，导入前可以调整对应关系。"))
        c2.download_button(t("下载导入模板"), excel_io.template_xlsx(), file_name=t("投递记录导入模板") + ".xlsx",
                           mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                           width="stretch")
        up = st.file_uploader(t("上传 Excel / CSV"), type=["xlsx", "xlsm", "csv"],
                              key=f"import_{st.session_state.get('import_gen', 0)}")
    if up:
        try:
            sheets = excel_io.read_file(up.name, up.getvalue())
            if not sheets:
                st.warning(t("表格里没有数据。"))
        except Exception as e:  # noqa: BLE001
            st.error(t("读取失败：{e}", e=e))
            sheets = {}
        if sheets:
            sheet = st.selectbox(t("工作表"), list(sheets)) if len(sheets) > 1 else next(iter(sheets))
            raw = sheets[sheet]
            with st.expander(t("原始表格（{n} 行）", n=len(raw)), expanded=False):
                st.dataframe(raw.head(50), width="stretch", hide_index=True)

            with st.container(border=True):
                st.markdown("##### " + t("列对应关系"))
                st.caption(t("左边是系统字段，选你表格里对应的列（已自动猜好，不对就改）"))
                guess = excel_io.guess_mapping(list(raw.columns))
                none = t("（不导入）")
                mapping = {}
                grid = st.columns(4)
                for i, f in enumerate(excel_io.IMPORT_FIELDS):
                    opts = [none, *raw.columns]
                    label = t(db.LABELS[f]) + (" *" if f in excel_io.REQUIRED else "")
                    sel = grid[i % 4].selectbox(label, opts, index=opts.index(guess[f]) if guess[f] else 0,
                                                key=f"map_{f}_{up.file_id}_{sheet}")
                    mapping[f] = None if sel == none else sel

            if not mapping["company"] or not mapping["position"]:
                st.error(t("公司和岗位必须对应到一列。"))
            else:
                records, skipped = excel_io.convert(raw, mapping)
                dedup = st.checkbox(t("跳过系统里已有的（公司 + 岗位相同）"), value=True)
                keys = db.existing_keys()
                dup = [r for r in records if (r["company"], r["position"]) in keys]
                to_import = [r for r in records if (r["company"], r["position"]) not in keys] if dedup else records
                st.markdown(t("**预览**：可导入 {n} 条", n=len(to_import))
                            + (t("，跳过重复 {n} 条", n=len(dup)) if dedup and dup else "")
                            + (t("，跳过无效 {n} 行", n=len(skipped)) if skipped else ""))
                if skipped:
                    st.caption(t("；").join(skipped[:10]) + ("…" if len(skipped) > 10 else ""))
                if to_import:
                    prev = pd.DataFrame(to_import).drop(columns=["_stage_dates"], errors="ignore")
                    for c in ui.STAGE_COLS:
                        prev[c] = prev[c].astype(bool)
                    prev["status"] = prev["status"].map(t)
                    st.dataframe(prev.rename(columns={k: t(v) for k, v in db.LABELS.items()}),
                                 width="stretch", hide_index=True)
                    n_ticked = sum(any(r[c] for c in ui.STAGE_COLS) for r in to_import)
                    make_iv = st.checkbox(
                        t("同时生成面试记录（{n} 条投递勾了环节）", n=n_ticked), value=True, disabled=not n_ticked,
                        help=t("每个勾上的环节记一场面试，「约到面试」才会算上。环节列里填的是日期就当面试日期，"
                               "约到日期取它（晚于今天的取今天）；只写了「是 / ✓」的，约到日期用投递日期估算。电话面会记录，但不算约到面试"))
                    if st.button(t("导入 {n} 条", n=len(to_import)), type="primary"):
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
                                             "result": result, "notes": t("导入 Excel 时按勾选生成")})
                            n_iv = db.bulk_add_interviews(rows)
                        st.session_state["import_gen"] = st.session_state.get("import_gen", 0) + 1
                        st.toast(t("已导入 {n} 条", n=len(to_import)) + (t("，生成 {n} 条面试记录", n=n_iv) if n_iv else ""))
                        st.rerun()
