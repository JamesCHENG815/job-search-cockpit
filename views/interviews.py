"""面试日程：接下来的面试、记一场约到的面试、全部面试安排（可编辑）"""
from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

from job_agent import db, ui
from job_agent.i18n import t

ui.setup()
data = ui.load()
df, ivs, upcoming, today = data["df"], data["ivs"], data["upcoming"], data["today"]

ui.page_header("📅 " + t("面试日程"), t("未来 7 天 {n} 场面试 · 共记录 {total} 场", n=len(upcoming), total=len(ivs)))
# 表格里的下拉值：数据库存中文，显示当前语言，保存前换回来
RESULT_BACK = {t(v): v for v in db.INTERVIEW_RESULTS}
MODE_BACK = {t(v): v for v in db.INTERVIEW_MODES}

if df.empty:
    st.info(t("先在「投递管理」添加投递记录，再来记约到的面试。"))
    st.page_link("views/applications.py", label=t("去投递管理"), icon="📮")
    st.stop()

todo = ui.pending_results(ivs)
TOP_H = 440  # 上面两张卡片一样高（左边条目多时在卡片里滚动）
left, right = st.columns([2, 3], gap="medium")
with left.container(border=True, height=TOP_H):
    st.markdown("##### ⏰ " + t("接下来 7 天"))
    ui.timeline(upcoming, today, limit=3)
    st.markdown("##### ⏳ " + t("待填结果") + (f" · {len(todo)}" if len(todo) else ""))
    if len(todo):
        st.caption(t("面过了还没记结果的，在下面表格的「结果」列改"))
    ui.result_todo(todo, limit=3)

with right.container(border=True, height=TOP_H):
    st.markdown("##### ➕ " + t("记一场约到的面试"))
    st.caption(t("会自动勾上对应环节，状态改成「流程中」"))
    pool = pd.concat([df[df["status"].isin(ui.ACTIVE)], df[~df["status"].isin(ui.ACTIVE)]])
    app_opts = {t("{name}（{progress}）· #{id}", name=f"{r.company} · {r.position}", progress=t(r.progress), id=r.id): r.id
                for r in pool.itertuples()}
    labels = list(db.STAGES.values())
    a1, a2 = st.columns([3, 1])
    picked = a1.selectbox(t("哪个岗位"), list(app_opts), key="iv_app",
                          help=t("进行中的岗位排在前面，括号里是当前进度"))
    cur = pool[pool["id"] == app_opts[picked]].iloc[0]
    # 默认下一个环节；还没进面（或只有电话面）的默认业务一面
    nxt = (labels.index(cur["progress"]) + 1 if cur["progress"] in labels and cur["progress"] != "电话面"
           else labels.index(db.STAGES["interview1"]))
    # 环节放在岗位旁边、表单外面：换岗位时默认环节跟着变（key 带岗位 id）
    stage = a2.selectbox(t("环节"), labels, index=min(nxt, len(labels) - 1), key=f"iv_stage_{cur['id']}",
                         format_func=t)
    with st.form("iv_form", clear_on_submit=True, border=False):
        i1, i2, i3, i4 = st.columns(4)
        iv_date = i1.date_input(t("面试日期"), value=today + timedelta(days=1))
        iv_time = i2.time_input(t("面试时间"), value=time(14, 0), step=900)
        mode = i3.selectbox(t("形式"), db.INTERVIEW_MODES, format_func=t)
        booked = i4.date_input(t("哪天约到的"), value=today, help=t("用来统计每日约到几场面试"))
        j1, j2 = st.columns(2)
        location = j1.text_input(t("地点 / 会议链接"))
        iv_notes = j2.text_input(t("备注"), placeholder=t("例：面试官是业务负责人"))
        if st.form_submit_button(t("添加面试"), type="primary", width="stretch"):
            db.add_interview(app_opts[picked], ui.STAGE_BY_LABEL[stage],
                             datetime.combine(iv_date, iv_time).strftime("%Y-%m-%d %H:%M"),
                             booked.isoformat() if booked else None, mode, location.strip(), iv_notes.strip())
            st.toast(t("已添加：{name}", name=f"{cur['company']} · {t(stage)} · {iv_date:%m-%d} {iv_time:%H:%M}"))
            st.rerun()

# ---------- 从投递列表的勾选补录 ----------
backfill = ui.backfill_rows(df, ivs)
if not backfill.empty:
    with st.container(border=True):
        st.markdown("##### 📥 " + t("从投递列表补录 · {n} 条", n=len(backfill)))
        st.caption(t("投递列表里勾了环节、但这里还没有记录的，按规则生成。约到日期先用投递日期估算，可以改；"
                     "不想要的取消「导入」。电话面也会补录，但不算进「约到面试」"))
        with st.expander(t("补录规则")):
            st.markdown(t(
                "- **约到日期**：投递日期 → 没有就用沟通日期 → 再没有用这条投递的创建日期\n"
                "- **结果**：后面还有环节被勾上、或状态是 Offer → 通过；这是最后一环且状态是未通过 → 未通过；"
                "最后一环且状态是放弃 → 取消；其余 → 已面待结果\n"
                "- **面试时间**留空（显示「时间未定」），备注写「按勾选补录」\n"
                "- 只新增面试记录，不改投递列表；补过的环节下次不会再出现"))
        bf = backfill.assign(约到日期=pd.to_datetime(backfill["约到日期"], errors="coerce"),
                             环节=backfill["环节"].map(t), 结果=backfill["结果"].map(t))
        bf_after = st.data_editor(
            bf, hide_index=True, width="stretch", key="bf_editor",
            height=min(36 * (len(bf) + 1) + 3, 320),
            disabled=["公司", "岗位", "环节"],
            column_config={
                "导入": st.column_config.CheckboxColumn(t("导入"), width="small"),
                "app_id": None, "stage": None,
                "公司": st.column_config.TextColumn(t("公司"), width="medium"),
                "岗位": st.column_config.TextColumn(t("岗位"), width="medium"),
                "环节": st.column_config.TextColumn(t("环节")),
                "约到日期": st.column_config.DateColumn(t("约到日期"), format="YYYY-MM-DD"),
                "结果": st.column_config.SelectboxColumn(t("结果"), options=list(RESULT_BACK), required=True),
            })
        chosen = bf_after[bf_after["导入"]]
        if st.button("📥 " + t("导入 {n} 条", n=len(chosen)), type="primary", disabled=chosen.empty):
            n = db.bulk_add_interviews([{
                "app_id": int(r.app_id), "stage": r.stage, "result": RESULT_BACK.get(r.结果, r.结果),
                "notes": t("按勾选补录"),
                "booked_date": None if pd.isna(r.约到日期) else r.约到日期.strftime("%Y-%m-%d"),
            } for r in chosen.itertuples()])
            st.toast(t("已补录 {n} 条面试记录", n=n))
            st.rerun()

with st.container(border=True):
    st.markdown("##### 🗂️ " + t("全部面试安排"))
    if ivs.empty:
        st.caption(t("还没有面试安排。"))
    else:
        st.caption(t("最近的排在上面。可以直接改时间、结果，改完点保存"))
        iv_cols = ["stage", "scheduled_at", "booked_date", "mode", "location", "result", "notes"]
        iv_edit = ivs[["id", "company", "position", *iv_cols]].copy()
        iv_edit = iv_edit.sort_values("scheduled_at", ascending=False)  # 最近的排上面
        stage_back = {t(v): k for k, v in db.STAGES.items()}
        iv_edit["stage"] = iv_edit["stage"].map(lambda s: t(db.STAGES.get(s, s)))
        iv_edit["mode"] = iv_edit["mode"].map(t)
        iv_edit["result"] = iv_edit["result"].map(t)
        iv_edit["scheduled_at"] = pd.to_datetime(iv_edit["scheduled_at"], errors="coerce")
        iv_edit["booked_date"] = pd.to_datetime(iv_edit["booked_date"], errors="coerce")
        iv_cfg = {
            "id": st.column_config.NumberColumn("ID", disabled=True, width="small"),
            "company": st.column_config.TextColumn(t("公司"), disabled=True, width="medium"),
            "position": st.column_config.TextColumn(t("岗位"), disabled=True, width="medium"),
            "stage": st.column_config.SelectboxColumn(t("环节"), options=list(stage_back), required=True),
            "scheduled_at": st.column_config.DatetimeColumn(t("面试时间"), format="YYYY-MM-DD HH:mm", step=900),
            "booked_date": st.column_config.DateColumn(t("约到日期"), format="YYYY-MM-DD"),
            "mode": st.column_config.SelectboxColumn(t("形式"), options=list(MODE_BACK)),
            "location": st.column_config.TextColumn(t("地点 / 链接")),
            "result": st.column_config.SelectboxColumn(t("结果"), options=list(RESULT_BACK), required=True),
            "notes": st.column_config.TextColumn(t("备注")),
        }
        iv_after = st.data_editor(iv_edit, column_config=iv_cfg, hide_index=True, width="stretch", key="iv_editor")

        def iv_norm(v):
            if isinstance(v, (pd.Timestamp, datetime)) and not pd.isna(v):
                return v.strftime("%Y-%m-%d %H:%M")
            return ui.norm(v)

        c1, c2, _ = st.columns([1.2, 1.2, 3])
        if c1.button("💾 " + t("保存修改"), type="primary", width="stretch"):
            changes = ui.collect_changes(iv_edit, iv_after, iv_cols, conv=iv_norm)
            for iv_id, ch in changes.items():
                if "stage" in ch:
                    ch["stage"] = stage_back[ch["stage"]]
                if "mode" in ch:
                    ch["mode"] = MODE_BACK.get(ch["mode"], ch["mode"])
                if "result" in ch:
                    ch["result"] = RESULT_BACK.get(ch["result"], ch["result"])
                if "booked_date" in ch and ch["booked_date"]:
                    ch["booked_date"] = ch["booked_date"][:10]
                db.update_interview(iv_id, ch)
            st.toast(t("已保存 {n} 条修改", n=len(changes)) if changes else t("没有改动"))
            st.rerun()
        with c2.popover(t("删除面试"), width="stretch"):
            del_opts = {f"#{r.id} {r.company} · {t(db.STAGES.get(r.stage, r.stage))} · {ui.fmt_slot(r.scheduled_at)}": r.id
                        for r in ivs.itertuples()}
            to_del = st.multiselect(t("选择要删除的"), list(del_opts))
            if st.button(t("删除所选"), disabled=not to_del):
                db.delete_interviews([del_opts[k] for k in to_del])
                st.rerun()
