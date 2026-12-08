"""概览：指标卡片、接下来的面试、每日动态、面试进度和转化漏斗"""
from datetime import timedelta

import altair as alt
import pandas as pd
import streamlit as st

from job_agent import db, ui

ui.setup()
data = ui.load()
df, daily, upcoming, today = data["df"], data["daily"], data["upcoming"], data["today"]

t = {name: int(s.get(today, 0)) for name, s in daily.items()}
ui.page_header(
    f"{ui.greeting()} 👋",
    f"{ui.today_str(today)}　今天沟通 {t['沟通公司']} 家、投递 {t['投递简历']} 份，"
    f"未来 7 天有 {len(upcoming)} 场面试")

if df.empty:
    with st.container(border=True):
        st.subheader("从第一条投递开始")
        st.write("上传 JD 截图让 AI 自动填，或者把之前用 Excel 记的投递一次性导进来。")
        c1, c2, _ = st.columns([1, 1, 3])
        c1.page_link("views/applications.py", label="新增投递", icon="➕")
        c2.page_link("views/applications.py", label="导入 Excel", icon="📥")
    st.stop()

# ---------- 指标卡片 ----------
applied = df[df["status"] != "待投递"]
n_applied = len(applied)
n_interview = int(applied[ui.INTERVIEW_COLS].any(axis=1).sum()) if n_applied else 0
week_start = today - timedelta(days=today.weekday())
n_week = int(sum(v for d, v in daily["投递简历"].items() if d >= week_start))

k = st.columns(4)
k[0].metric("已投递", n_applied, delta=f"本周 +{n_week}" if n_week else None, delta_color="off", border=True)
k[1].metric("流程中", int((df["status"] == "流程中").sum()), border=True)
k[2].metric("进面率", f"{n_interview / n_applied:.0%}" if n_applied else "—",
            help="投递后至少进到一面的比例", border=True)
k[3].metric("Offer", int((df["status"] == "Offer").sum()), border=True)

k = st.columns(4)
for col, (name, s) in zip(k, daily.items()):
    y = int(s.get(today - timedelta(days=1), 0))
    col.metric(f"今日{name}", t[name], delta=t[name] - y, help="箭头是和昨天比", border=True)
k[3].metric("未来 7 天面试", len(upcoming), border=True)

# ---------- 每日动态 + 接下来的面试 ----------
left, right = st.columns([3, 2], gap="medium")
with left.container(border=True, height=500):
    h1, h2 = st.columns([1, 1], vertical_alignment="center")
    h1.markdown("##### 📈 每日动态")
    rng = h2.segmented_control("范围", [7, 14, 30, "全部"], default=14,
                               format_func=lambda d: d if d == "全部" else f"{d} 天",
                               label_visibility="collapsed", key="days") or 14
    if rng == "全部":
        first = min([d for s in daily.values() for d in s.index if d and d <= today], default=today)
        n_days = (today - first).days + 1
    else:
        n_days = rng
    days = [today - timedelta(days=i) for i in range(n_days - 1, -1, -1)]
    weekly = n_days > 60  # 跨度太长时按周汇总，不然柱子细得看不见
    if weekly:
        st.caption(f"{days[0]:%Y-%m-%d} 起共 {n_days} 天，按周汇总（标签是每周的周一）")
    rows = {}
    for d in days:
        key = d - timedelta(days=d.weekday()) if weekly else d
        for name, s in daily.items():
            rows.setdefault((key, name), 0)
            rows[(key, name)] += int(s.get(d, 0))
    long = pd.DataFrame([{"日期": f"{k:%m-%d}", "星期": "整周" if weekly else f"周{ui.WEEKDAYS[k.weekday()]}",
                          "指标": name, "数量": v} for (k, name), v in rows.items()])
    n_x = long["日期"].nunique()
    st.altair_chart(
        alt.Chart(long).mark_line(
            strokeWidth=2.5,
            point=alt.OverlayMarkDef(size=45 if n_x <= 40 else 25, filled=True),
        ).encode(
            x=alt.X("日期:N", sort=None, title=None,
                    axis=alt.Axis(labelAngle=0 if n_x <= 14 else -45, grid=False, ticks=False,
                                  labelOverlap=True)),
            y=alt.Y("数量:Q", title=None, axis=alt.Axis(tickMinStep=1, domain=False, ticks=False)),
            color=alt.Color("指标:N", sort=list(ui.METRIC_COLORS), title=None,
                            scale=alt.Scale(domain=list(ui.METRIC_COLORS), range=list(ui.METRIC_COLORS.values())),
                            legend=alt.Legend(orient="top", symbolType="circle")),
            tooltip=["日期", "星期", "指标", "数量"],
        ).properties(height=340 if weekly else 370),
        width="stretch")

with right.container(border=True, height=500):
    h1, h2 = st.columns([3, 2], vertical_alignment="center")
    h1.markdown("##### 📅 接下来的面试")
    h2.page_link("views/interviews.py", label="全部日程 →")
    ui.timeline(upcoming, today, limit=5)

# ---------- 面试进度 + 转化漏斗 ----------
left, right = st.columns(2, gap="medium")
with left.container(border=True):
    st.markdown("##### 🎯 当前面试进度")
    st.caption("已投递 / 流程中的岗位，各自走到了哪一步")
    order = ["未进面", *db.STAGES.values()]
    active = df[df["status"].isin(ui.ACTIVE)]
    prog = active["progress"].value_counts().reindex(order, fill_value=0).rename_axis("进度").reset_index(
        name="岗位数")
    bars = alt.Chart(prog).encode(
        y=alt.Y("进度:N", sort=order, title=None, axis=alt.Axis(ticks=False, domain=False)),
        x=alt.X("岗位数:Q", title=None, axis=None),
        tooltip=["进度", "岗位数"])
    st.altair_chart(
        (bars.mark_bar(cornerRadiusEnd=4, height=18).encode(
            color=alt.condition(alt.datum.进度 == "未进面", alt.value("#A3A9C2"), alt.value(ui.PRIMARY)))
         + bars.mark_text(align="left", dx=5, color=ui.text_color()).encode(text="岗位数:Q")).properties(height=300),
        width="stretch")

with right.container(border=True):
    st.markdown("##### 🔻 转化漏斗")
    st.caption("从投递到 Offer，每一步还剩多少，以及相对投递数的比例")
    funnel = pd.DataFrame({
        "环节": ["投递", *db.STAGES.values(), "Offer"],
        "数量": [n_applied, *[int(applied[c].sum()) for c in ui.STAGE_COLS],
               int((applied["status"] == "Offer").sum())],
    })
    funnel["比例"] = funnel["数量"] / max(n_applied, 1)
    funnel["标签"] = funnel.apply(lambda r: f"{r['数量']}（{r['比例']:.0%}）", axis=1)
    fb = alt.Chart(funnel).encode(
        y=alt.Y("环节:N", sort=None, title=None, axis=alt.Axis(ticks=False, domain=False)),
        x=alt.X("数量:Q", title=None, axis=None),
        tooltip=["环节", "数量", alt.Tooltip("比例:Q", format=".0%")])
    st.altair_chart(
        (fb.mark_bar(cornerRadiusEnd=4, height=18, color="#10B981")
         + fb.mark_text(align="left", dx=5, color=ui.text_color()).encode(text="标签:N")).properties(height=300),
        width="stretch")

# ---------- 按简历版本 / 渠道 ----------
def rate_table(by: str) -> pd.DataFrame:
    g = applied.assign(进面=applied[ui.INTERVIEW_COLS].any(axis=1)).groupby(
        applied[by].fillna("").replace("", "（未填）"))
    t = pd.DataFrame({"投递数": g.size(), "进面数": g["进面"].sum().astype(int)})
    t["进面率"] = t["进面数"] / t["投递数"]
    return t.sort_values("投递数", ascending=False).rename_axis(db.LABELS[by])


rate_cfg = {"进面率": st.column_config.ProgressColumn("进面率", format="percent", min_value=0, max_value=1)}
if n_applied:
    # 简历版本名字长、种类多：单独占一整行，表格高度跟着行数走
    by_resume = rate_table("resume_version")
    with st.container(border=True):
        st.markdown("##### 📄 按简历版本")
        st.dataframe(by_resume, width="stretch", column_config=rate_cfg,
                     height=min(36 * (len(by_resume) + 1) + 3, 560))
    with st.container(border=True):
        st.markdown("##### 🧭 按渠道")
        by_channel = rate_table("channel")
        st.dataframe(by_channel, width="stretch", column_config=rate_cfg,
                     height=36 * (len(by_channel) + 1) + 3)
