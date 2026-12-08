"""面试记录：模拟面试的对话、评分，可以继续没面完的、删除"""
import json

import streamlit as st

from job_agent import db, ui
from job_agent import interview_ui as iu

ss = st.session_state
ui.setup()
rows = db.list_mocks()
done = [r for r in rows if r["status"] == "已结束"]
avg = sum(r["score"] for r in done if r["score"] is not None) / max(1, sum(r["score"] is not None for r in done))
ui.page_header("🗂️ 面试记录", f"共 {len(rows)} 场 · 已评分 {len(done)} 场" + (f" · 平均 {avg:.1f} 分" if done else ""))

if not rows:
    st.info("还没有模拟面试记录。")
    st.page_link(iu.PAGE_MOCK, label="去模拟面试", icon=":material/arrow_forward:")
    st.stop()

apps = {r["id"]: r for r in db.list_df().to_dict("records")}
with st.container(border=True):
    f1, f2 = st.columns([2, 3])
    status = f1.segmented_control("状态", ["全部", "已结束", "进行中"], default="全部", key="mh_status") or "全部"
    kw = f2.text_input("搜索公司 / 岗位 / 人设", key="mh_kw").strip()
    view = [r for r in rows if (status == "全部" or r["status"] == status)
            and (not kw or kw in f"{r['company']} {r['position']} {r['persona_name']}")]
    for r in view:
        score = f"{r['score']:g} 分" if r["score"] is not None else r["status"]
        title = " · ".join(x for x in (r["company"], r["position"]) if x) or "未填岗位"
        n = sum(m["role"] == "user" for m in json.loads(r["messages"] or "[]"))
        with st.expander(f"**{title}** · {score}　:gray[{r['created_at'][:16].replace('T', ' ')} · "
                         f"{r['persona_name']} · {n} 轮回答]"):
            app = apps.get(r["app_id"])
            if app:
                st.caption(f"关联投递：#{app['id']} {app['company']} · {app['position']}（{app['status']}）")
            c1, c2, _ = st.columns([1.3, 1, 3])
            if c1.button("继续面试" if r["status"] == "进行中" else "打开", key=f"mh_open_{r['id']}", width="stretch"):
                iu.resume_record(r)
                st.switch_page(iu.PAGE_MOCK)
            with c2.popover("删除", width="stretch"):
                st.caption("删除这场面试记录，不可恢复")
                if st.button("确认删除", type="primary", key=f"mh_del_{r['id']}"):
                    db.delete_mocks([r["id"]])
                    st.rerun()
            if r["result"]:
                res = json.loads(r["result"])
                st.markdown(f"**{res.get('verdict', '')}** · {res.get('summary', '')}")
                st.markdown("\n".join(f"- {d['name']}：{'—' if d['score'] is None else f'{d['score']:g}'} / 10"
                                      for d in res.get("dimensions", [])))
