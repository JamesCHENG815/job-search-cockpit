"""面试日程：接下来的面试、记一场约到的面试、全部面试安排（可编辑）"""
from datetime import datetime, time, timedelta

import pandas as pd
import streamlit as st

from job_agent import db, ui

ui.setup()
data = ui.load()
df, ivs, upcoming, today = data["df"], data["ivs"], data["upcoming"], data["today"]

ui.page_header("📅 面试日程", f"未来 7 天 {len(upcoming)} 场面试 · 共记录 {len(ivs)} 场")

if df.empty:
    st.info("先在「投递管理」添加投递记录，再来记约到的面试。")
    st.page_link("views/applications.py", label="去投递管理", icon="📮")
    st.stop()

todo = ui.pending_results(ivs)
TOP_H = 440  # 上面两张卡片一样高（左边条目多时在卡片里滚动）
left, right = st.columns([2, 3], gap="medium")
with left.container(border=True, height=TOP_H):
    st.markdown("##### ⏰ 接下来 7 天")
    ui.timeline(upcoming, today, limit=3)
    st.markdown(f"##### ⏳ 待填结果 · {len(todo)}" if len(todo) else "##### ⏳ 待填结果")
    if len(todo):
        st.caption("面过了还没记结果的，在下面表格的「结果」列改")
    ui.result_todo(todo, limit=3)

with right.container(border=True, height=TOP_H):
    st.markdown("##### ➕ 记一场约到的面试")
    st.caption("会自动勾上对应环节，状态改成「流程中」")
    pool = pd.concat([df[df["status"].isin(ui.ACTIVE)], df[~df["status"].isin(ui.ACTIVE)]])
    app_opts = {f"{r.company} · {r.position}（{r.progress}）· #{r.id}": r.id for r in pool.itertuples()}
    labels = list(db.STAGES.values())
    a1, a2 = st.columns([3, 1])
    picked = a1.selectbox("哪个岗位", list(app_opts), key="iv_app",
                          help="进行中的岗位排在前面，括号里是当前进度")
    cur = pool[pool["id"] == app_opts[picked]].iloc[0]
    nxt = labels.index(cur["progress"]) + 1 if cur["progress"] in labels else 1  # 默认下一个环节
    # 环节放在岗位旁边、表单外面：换岗位时默认环节跟着变（key 带岗位 id）
    stage = a2.selectbox("环节", labels, index=min(nxt, len(labels) - 1), key=f"iv_stage_{cur['id']}")
    with st.form("iv_form", clear_on_submit=True, border=False):
        i1, i2, i3, i4 = st.columns(4)
        iv_date = i1.date_input("面试日期", value=today + timedelta(days=1))
        iv_time = i2.time_input("面试时间", value=time(14, 0), step=900)
        mode = i3.selectbox("形式", db.INTERVIEW_MODES)
        booked = i4.date_input("哪天约到的", value=today, help="用来统计每日约到几场面试")
        j1, j2 = st.columns(2)
        location = j1.text_input("地点 / 会议链接")
        iv_notes = j2.text_input("备注", placeholder="例：面试官是业务负责人")
        if st.form_submit_button("添加面试", type="primary", width="stretch"):
            db.add_interview(app_opts[picked], ui.STAGE_BY_LABEL[stage],
                             datetime.combine(iv_date, iv_time).strftime("%Y-%m-%d %H:%M"),
                             booked.isoformat() if booked else None, mode, location.strip(), iv_notes.strip())
            st.toast(f"已添加：{cur['company']} · {stage} · {iv_date:%m-%d} {iv_time:%H:%M}")
            st.rerun()

with st.container(border=True):
    st.markdown("##### 🗂️ 全部面试安排")
    if ivs.empty:
        st.caption("还没有面试安排。")
    else:
        st.caption("最近的排在上面。可以直接改时间、结果，改完点保存")
        iv_cols = ["stage", "scheduled_at", "booked_date", "mode", "location", "result", "notes"]
        iv_edit = ivs[["id", "company", "position", *iv_cols]].copy()
        iv_edit = iv_edit.sort_values("scheduled_at", ascending=False)  # 最近的排上面
        iv_edit["stage"] = iv_edit["stage"].map(db.STAGES)
        iv_edit["scheduled_at"] = pd.to_datetime(iv_edit["scheduled_at"], errors="coerce")
        iv_edit["booked_date"] = pd.to_datetime(iv_edit["booked_date"], errors="coerce")
        iv_cfg = {
            "id": st.column_config.NumberColumn("ID", disabled=True, width="small"),
            "company": st.column_config.TextColumn("公司", disabled=True, width="medium"),
            "position": st.column_config.TextColumn("岗位", disabled=True, width="medium"),
            "stage": st.column_config.SelectboxColumn("环节", options=labels, required=True),
            "scheduled_at": st.column_config.DatetimeColumn("面试时间", format="YYYY-MM-DD HH:mm", step=900),
            "booked_date": st.column_config.DateColumn("约到日期", format="YYYY-MM-DD"),
            "mode": st.column_config.SelectboxColumn("形式", options=db.INTERVIEW_MODES),
            "location": st.column_config.TextColumn("地点 / 链接"),
            "result": st.column_config.SelectboxColumn("结果", options=db.INTERVIEW_RESULTS, required=True),
            "notes": st.column_config.TextColumn("备注"),
        }
        iv_after = st.data_editor(iv_edit, column_config=iv_cfg, hide_index=True, width="stretch", key="iv_editor")

        def iv_norm(v):
            if isinstance(v, (pd.Timestamp, datetime)) and not pd.isna(v):
                return v.strftime("%Y-%m-%d %H:%M")
            return ui.norm(v)

        c1, c2, _ = st.columns([1.2, 1.2, 3])
        if c1.button("💾 保存修改", type="primary", width="stretch"):
            changes = ui.collect_changes(iv_edit, iv_after, iv_cols, conv=iv_norm)
            for iv_id, ch in changes.items():
                if "stage" in ch:
                    ch["stage"] = ui.STAGE_BY_LABEL[ch["stage"]]
                if "booked_date" in ch and ch["booked_date"]:
                    ch["booked_date"] = ch["booked_date"][:10]
                db.update_interview(iv_id, ch)
            st.toast(f"已保存 {len(changes)} 条修改" if changes else "没有改动")
            st.rerun()
        with c2.popover("删除面试", width="stretch"):
            del_opts = {f"#{r.id} {r.company} · {db.STAGES.get(r.stage, r.stage)} · {ui.fmt_slot(r.scheduled_at)}": r.id
                        for r in ivs.itertuples()}
            to_del = st.multiselect("选择要删除的", list(del_opts))
            if st.button("删除所选", disabled=not to_del):
                db.delete_interviews([del_opts[k] for k in to_del])
                st.rerun()
