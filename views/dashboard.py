"""概览：指标卡片、接下来的面试、每日动态、面试进度和转化漏斗"""
import os
import re
from datetime import timedelta

import altair as alt
import pandas as pd
import streamlit as st

from job_agent import agent_ui, db, ui
from job_agent.i18n import t, weekday

ui.setup()
data = ui.load()
df, daily, upcoming, today = data["df"], data["daily"], data["upcoming"], data["today"]

today_n = {name: int(s.get(today, 0)) for name, s in daily.items()}
ui.page_header(
    f"{ui.greeting()} 👋",
    f"{ui.today_str(today)}　" + t("今天沟通 {a} 家、投递 {b} 份，未来 7 天有 {c} 场面试",
                                    a=today_n["沟通公司"], b=today_n["投递简历"], c=len(upcoming)))

agent_ui.render()  # 求职助手：放在最上面，没有投递记录时也能用它新增

if df.empty:
    with st.container(border=True):
        st.subheader(t("从第一条投递开始"))
        st.write(t("上传 JD 截图让 AI 自动填，或者把之前用 Excel 记的投递一次性导进来。"))
        c1, c2, _ = st.columns([1, 1, 3])
        c1.page_link("views/applications.py", label=t("新增投递"), icon="➕")
        c2.page_link("views/applications.py", label=t("导入 Excel"), icon="📥")
    st.stop()

# ---------- 指标卡片 ----------
applied = df[df["status"] != "待投递"]
n_applied = len(applied)
n_interview = int(applied[ui.INTERVIEW_COLS].any(axis=1).sum()) if n_applied else 0
week_start = today - timedelta(days=today.weekday())
n_week = int(sum(v for d, v in daily["投递简历"].items() if d >= week_start))

CARD = {"border": True, "height": 156}  # 8 个指标卡片一样高，有没有箭头那行都不变
k = st.columns(4)
k[0].metric(t("已投递"), n_applied, delta=t("本周 +{n}", n=n_week) if n_week else None, delta_color="off", **CARD)
k[1].metric(t("流程中"), int((df["status"] == "流程中").sum()), **CARD)
k[2].metric(t("进面率"), f"{n_interview / n_applied:.0%}" if n_applied else "—",
            help=t("投递后至少进到业务一面的比例"), **CARD)
k[3].metric("Offer", int((df["status"] == "Offer").sum()), **CARD)

k = st.columns(4)
TODAY_LABEL = {"沟通公司": t("今日沟通公司"), "投递简历": t("今日投递简历"), "约到面试": t("今日约到面试")}
for col, (name, s) in zip(k, daily.items()):
    y = int(s.get(today - timedelta(days=1), 0))
    col.metric(TODAY_LABEL[name], today_n[name], delta=today_n[name] - y, **CARD,
               help=t("箭头是和昨天比") + (t("。按公司算：同一家当天约了几轮只算一家，电话面不算")
                                       if name == "约到面试" else ""))
k[3].metric(t("未来 7 天面试"), len(upcoming), **CARD)

# ---------- 每日动态 + 转化漏斗（两张都高，放一行） ----------
ROW_TALL, ROW_LIST = 590, 360
left, right = st.columns([3, 2], gap="medium")
with left.container(border=True, height=ROW_TALL):
    h1, h2 = st.columns([1, 1], vertical_alignment="center")
    h1.markdown("##### 📈 " + t("每日动态"))
    rng = h2.segmented_control(t("范围"), [7, 14, 30, "全部"], default=14,
                               format_func=lambda d: t("全部") if d == "全部" else t("{n} 天", n=d),
                               label_visibility="collapsed", key="days") or 14
    if rng == "全部":
        first = min([d for s in daily.values() for d in s.index if d and d <= today], default=today)
        n_days = (today - first).days + 1
    else:
        n_days = rng
    days = [today - timedelta(days=i) for i in range(n_days - 1, -1, -1)]
    weekly = n_days > 60  # 跨度太长时按周汇总，不然柱子细得看不见
    if weekly:
        st.caption(t("{start} 起共 {n} 天，按周汇总（标签是每周的周一）", start=f"{days[0]:%Y-%m-%d}", n=n_days))
    rows = {}
    for d in days:
        key = d - timedelta(days=d.weekday()) if weekly else d
        for name, s in daily.items():
            rows.setdefault((key, name), 0)
            rows[(key, name)] += int(s.get(d, 0))
    long = pd.DataFrame([{"日期": f"{k:%m-%d}", "星期": t("整周") if weekly else weekday(k),
                          "指标": name, "数量": v} for (k, name), v in rows.items()])
    n_x = long["日期"].nunique()

    # 这段时间的合计：彩色胶囊，可以点——点某一项只看这一项；点「约到面试」按环节展开
    totals = long.groupby("指标")["数量"].sum()
    span = t("全部") if rng == "全部" else t("近 {n} 天", n=n_days)
    p1, p2 = st.columns([1.3, 6], vertical_alignment="center")
    p1.caption(t("{span}合计", span=span))
    with p2.container(key="ja_metric_pills"):
        focus = st.pills(t("只看"), list(ui.METRIC_COLORS), selection_mode="single", key="metric_focus",
                         format_func=lambda n: f"{t(n)}  {int(totals.get(n, 0))}", label_visibility="collapsed")
    # 勾了面试环节、但面试日程里没有记录的：「约到面试」算不上，提醒去补录
    missing = ui.backfill_rows(df, data["ivs"])
    missing = missing[~missing["stage"].isin(db.NOT_INTERVIEW)]
    if not missing.empty:
        m1, m2 = st.columns([3, 1], vertical_alignment="center")
        m1.caption("⚠️ " + t("有 {a} 条投递勾了面试环节、但没有面试记录（共 {b} 场），「约到面试」没算上",
                             a=missing["app_id"].nunique(), b=len(missing)))
        m2.page_link("views/interviews.py", label=t("去补录 →"))
    chart_h = (400 if weekly else 430) - (40 if not missing.empty else 0)

    def rgba(hex_color: str, a: float) -> str:
        h = hex_color.lstrip("#")
        return f"rgba({int(h[0:2], 16)}, {int(h[2:4], 16)}, {int(h[4:6], 16)}, {a})"

    x = alt.X("日期:N", sort=None, title=None,
              axis=alt.Axis(labelAngle=0 if n_x <= 14 else -45, grid=False, ticks=False, domain=False,
                            labelOverlap=True, labelPadding=8))
    y_axis = alt.Axis(tickMinStep=1, domain=False, ticks=False, gridDash=[3, 4], gridOpacity=0.6)
    hover = alt.selection_point(fields=["日期"], nearest=True, on="pointerover", empty=False, clear="pointerout")
    tip_day = [alt.Tooltip("日期:N", title=t("日期")), alt.Tooltip("星期:N", title=t("星期"))]

    if focus == "约到面试":
        # 按环节展开：左边环形图看占比、右边各环节场数，下面是按时间的堆叠面积（电话面不算）
        iv_real = data["ivs"][~data["ivs"]["stage"].isin(db.NOT_INTERVIEW)].assign(
            d=lambda v: pd.to_datetime(v["booked_date"], errors="coerce").dt.date)
        stage_names = [t(n) for n in ui.STAGE_COLORS]  # 显示名（英文界面是英文）
        stage_colors = dict(zip(stage_names, ui.STAGE_COLORS.values()))
        cnt = {}
        for r in iv_real.itertuples():
            if r.d in days:
                k = r.d - timedelta(days=r.d.weekday()) if weekly else r.d
                name = t(db.STAGES.get(r.stage, r.stage))
                if name in stage_colors:
                    cnt[(k, name)] = cnt.get((k, name), 0) + 1
        per_stage = {n: sum(v for (_, m), v in cnt.items() if m == n) for n in stage_names}
        n_total = sum(per_stage.values())
        if not n_total:
            st.info(t("这段时间没有约到面试。"))
        else:
            c1, c2 = st.columns([1, 1.3], vertical_alignment="center")
            share = pd.DataFrame({"环节": stage_names, "场数": [per_stage[n] for n in stage_names]})
            share = share[share["场数"] > 0]
            share["占比"] = share["场数"] / n_total
            arc = alt.Chart(share).encode(
                theta=alt.Theta("场数:Q", stack=True),
                color=alt.Color("环节:N", legend=None, sort=stage_names,
                                scale=alt.Scale(domain=stage_names, range=list(stage_colors.values()))),
                order=alt.Order("序:Q"),
                tooltip=[alt.Tooltip("环节:N", title=t("环节")), alt.Tooltip("场数:Q", title=t("场数")),
                         alt.Tooltip("占比:Q", title=t("占比"), format=".0%")],
            ).transform_calculate(序=f"indexof({stage_names}, datum.环节)")
            donut = arc.mark_arc(innerRadius=58, outerRadius=88, cornerRadius=5, padAngle=0.025)
            center = alt.Chart(pd.DataFrame({"t": [str(n_total)], "s": [t("场面试")]}))
            big = center.mark_text(fontSize=30, fontWeight="bold", dy=-8, color=ui.text_color()).encode(text="t:N")
            small = center.mark_text(fontSize=12, dy=18, color="#94A3B8").encode(text="s:N")
            c1.altair_chart(alt.layer(donut, big, small).properties(height=200).configure_view(strokeWidth=0),
                            width="stretch")
            top = max(per_stage.values())
            items = "".join(
                f'<div class="ja-st"><span class="ja-st-dot" style="background:{c}"></span>'
                f'<span class="ja-st-name">{n}</span>'
                f'<span class="ja-st-bar"><i style="width:{per_stage[n] / top * 100:.0f}%;background:{c}"></i></span>'
                f'<b>{per_stage[n]}</b><span class="ja-st-pct">{per_stage[n] / n_total:.0%}</span></div>'
                for n, c in stage_colors.items())
            c2.html(f'<div class="ja-stlist">{items}</div>')

            # 按时间：各环节堆叠的平滑面积
            keys = sorted({d - timedelta(days=d.weekday()) if weekly else d for d in days})
            trend = pd.DataFrame([
                {"日期": f"{k:%m-%d}", "星期": t("整周") if weekly else weekday(k),
                 "环节": n, "场数": cnt.get((k, n), 0)} for k in keys for n in stage_names])
            area = alt.Chart(trend).mark_area(interpolate="monotone", opacity=0.85, line={"strokeWidth": 1.2}).encode(
                x=x, y=alt.Y("场数:Q", stack=True, title=None, axis=y_axis),
                color=alt.Color("环节:N", legend=None, sort=stage_names,
                                scale=alt.Scale(domain=stage_names, range=list(stage_colors.values()))),
                order=alt.Order("序:Q"),
            ).transform_calculate(序=f"indexof({stage_names}, datum.环节)")
            rule = alt.Chart(trend).transform_pivot("环节", value="场数", groupby=["日期", "星期"]).mark_rule(
                color="#94A3B8", strokeWidth=1.5, strokeDash=[4, 3]).encode(
                x=x, opacity=alt.condition(hover, alt.value(0.9), alt.value(0)),
                tooltip=[*tip_day, *[alt.Tooltip(f"{n}:Q", title=n) for n in stage_names]],
            ).add_params(hover)
            st.altair_chart(alt.layer(area, rule).properties(height=max(chart_h - 250, 120))
                            .configure_view(strokeWidth=0), width="stretch")
    else:
        shown = {n: c for n, c in ui.METRIC_COLORS.items() if focus in (None, n)}
        data_l = long[long["指标"].isin(shown)]
        y = alt.Y("数量:Q", title=None, scale=alt.Scale(nice=True), axis=y_axis)
        color = alt.Color("指标:N", sort=list(shown), title=None, legend=None,
                          scale=alt.Scale(domain=list(shown), range=list(shown.values())))
        base = alt.Chart(data_l).encode(x=x, y=y)
        # 每条线下面一层渐变面积：越往下越透明
        areas = [
            base.transform_filter(alt.datum.指标 == name).mark_area(
                interpolate="monotone",
                color=alt.Gradient(gradient="linear", x1=1, x2=1, y1=1, y2=0,
                                   stops=[alt.GradientStop(color=rgba(c, 0.0), offset=0),
                                          alt.GradientStop(color=rgba(c, 0.28), offset=1)]))
            for name, c in shown.items()]
        lines = base.mark_line(interpolate="monotone", strokeWidth=3, strokeCap="round").encode(color=color)
        nonzero = base.transform_filter(alt.datum.数量 > 0)
        dots = nonzero.mark_circle(size=90 if n_x <= 40 else 45, opacity=1, stroke="white",
                                   strokeWidth=2).encode(color=color)
        labels = nonzero.mark_text(dy=-14, fontSize=12, fontWeight="bold").encode(text="数量:Q", color=color)
        # 鼠标移到哪天：竖线 + 一次显示各项的数
        rule = alt.Chart(data_l).transform_pivot("指标", value="数量", groupby=["日期", "星期"]).mark_rule(
            color="#94A3B8", strokeWidth=1.5, strokeDash=[4, 3]).encode(
            x=x, opacity=alt.condition(hover, alt.value(0.9), alt.value(0)),
            tooltip=[*tip_day, *[alt.Tooltip(f"{n}:Q", title=t(n)) for n in shown]],
        ).add_params(hover)
        st.altair_chart(
            alt.layer(*areas, lines, rule, dots, labels).properties(height=chart_h).configure_view(strokeWidth=0),
            width="stretch")

with right.container(border=True, height=ROW_TALL):
    st.markdown("##### 🔻 " + t("转化漏斗"))
    st.caption(t("每层 = 至少走到这一步（三面 / 终面算进业务二面）；括号是占投递的比例，「转化」是较上一步"))
    funnel = ui.funnel(applied)
    funnel["环节"] = funnel["环节"].map(t)
    funnel["标签"] = funnel.apply(
        lambda r: t("{n}（{pct}）", n=r["数量"], pct=f"{r['比例']:.0%}")
        + ("" if pd.isna(r["转化"]) else t("　转化 {pct}", pct=f"{r['转化']:.0%}")), axis=1)
    fb = alt.Chart(funnel).encode(
        y=alt.Y("环节:N", sort=None, title=None, axis=alt.Axis(ticks=False, domain=False)),
        x=alt.X("数量:Q", title=None, axis=None, scale=alt.Scale(domainMax=max(n_applied, 1) * 1.6)),
        tooltip=[alt.Tooltip("环节:N", title=t("环节")), alt.Tooltip("数量:Q", title=t("数量")),
                 alt.Tooltip("比例:Q", title=t("占投递"), format=".0%"),
                 alt.Tooltip("转化:Q", title=t("较上一步"), format=".0%")])
    st.altair_chart(
        (fb.mark_bar(cornerRadiusEnd=4, height=18, color="#10B981")
         + fb.mark_text(align="left", dx=5, color=ui.text_color()).encode(text="标签:N")).properties(height=230),
        width="stretch")

    # 笔试：不放进主线，单独看通过情况
    wr = ui.written_results(applied, data["ivs"])
    st.markdown("###### 📝 " + t("笔试"))
    if wr.empty:
        st.caption(t("还没有带笔试的投递。在投递列表里勾「笔试」，或在面试日程里把笔试记成一场（结果选通过 / 未通过）。"))
    else:
        cnt = wr.value_counts()
        passed, failed, pending = (int(cnt.get(x, 0)) for x in ("通过", "未通过", "待结果"))
        done = passed + failed
        reached = applied[applied["id"].isin(wr[wr == "通过"].index)]
        n_next = int(reached[ui.FUNNEL_STEPS[0][1]].any(axis=1).sum())
        rate = f"{passed / done:.0%}" if done else "—"
        st.markdown(t("有笔试 **{n}** 条 · 通过 **{a}** · 未通过 **{b}** · 待结果 **{c}**　笔试通过率 **{rate}**",
                      n=len(wr), a=passed, b=failed, c=pending, rate=rate))
        st.caption(t("笔试通过后进业务一面 {a} / {b}", a=n_next, b=passed),
                   help=t("通过率只算出了结果的。结果以面试日程里记的为准；没记的，走到业务一面算通过，状态是未通过算没过"))
        with st.popover(t("看是哪几条")):
            names = applied.set_index("id").loc[wr.index, ["company", "position"]]
            st.dataframe(pd.DataFrame({t("公司"): names["company"], t("岗位"): names["position"],
                                       t("笔试"): [t(v) for v in wr.values]}),
                         hide_index=True, width="stretch")

# ---------- 接下来的面试 + 当前面试进度（两张都是列表，放一行） ----------
left, right = st.columns(2, gap="medium")
with left.container(border=True, height=ROW_LIST):
    h1, h2 = st.columns([3, 2], vertical_alignment="center")
    h1.markdown("##### 📅 " + t("接下来的面试"))
    h2.page_link("views/interviews.py", label=t("全部日程 →"))
    ui.timeline(upcoming, today, limit=4)

with right.container(border=True, height=ROW_LIST):
    st.markdown("##### 🎯 " + t("当前面试进度"))
    active = df[df["status"].isin(ui.ACTIVE)]
    in_iv = active[active["progress"] != "未进面"]
    st.caption(t("还在进行中的 {n} 条投递：{a} 条还没进入面试流程，{b} 条已在流程中（按走到的最后一步排，越往后越靠前）",
                 n=len(active), a=len(active) - len(in_iv), b=len(in_iv)))
    if in_iv.empty:
        st.info(t("还没有走到笔试或面试的投递。在投递列表里勾上面试环节，或在面试日程里记一场面试。"))
    else:
        rank = {name: i for i, name in enumerate(db.STAGES.values())}
        nxt = upcoming.groupby("app_id")["scheduled_at"].first() if not upcoming.empty else pd.Series(dtype=str)
        tbl = in_iv.assign(_r=in_iv["progress"].map(rank)).sort_values(["_r", "id"], ascending=[False, True])
        st.dataframe(pd.DataFrame({
            t("进度"): [t(v) for v in tbl["progress"]],
            t("公司"): tbl["company"].values,
            t("岗位"): tbl["position"].values,
            t("下一场面试"): [ui.fmt_slot(nxt[i]) if i in nxt.index else "—" for i in tbl["id"]],
        }), hide_index=True, width="stretch", height=min(36 * (len(tbl) + 1) + 2, 220))

# ---------- 按简历版本 / 渠道 ----------
def short_names(names: pd.Index) -> pd.Index:
    """简历文件名太长：去掉扩展名、结尾的「_简历」，以及大多数版本共有的开头（如「姓名_」）"""
    stems = [re.sub(r"\.(pdf|docx?|md)$", "", n, flags=re.I) for n in names]
    heads = pd.Series([n.split("_", 1)[0] + "_" for n in stems if "_" in n])
    head = heads.mode()[0] if not heads.empty else ""
    if not head or (heads == head).sum() < len(stems) / 2:  # 不到一半的版本有这个开头，就不去
        head = ""
    out = []
    for n in stems:
        if n != t("（未填）"):
            if head and n.startswith(head) and len(n) > len(head):
                n = n[len(head):]
            n = re.sub(r"[_\-]?简历$", "", n) or n
        out.append(n)
    return pd.Index(out)


def rate_table(by: str) -> pd.DataFrame:
    g = applied.assign(进面=applied[ui.INTERVIEW_COLS].any(axis=1)).groupby(
        applied[by].fillna("").replace("", t("（未填）")))
    out = pd.DataFrame({"投递": g.size(), "进面": g["进面"].sum().astype(int)})
    out["进面率"] = out["进面"] / out["投递"] * 100
    # 有进面的排前面，再按投递数
    return out.sort_values(["进面", "投递"], ascending=False)


def rate_view(tbl: pd.DataFrame, name: str, height: int, name_width: str = "medium"):
    st.dataframe(
        tbl.rename_axis(name).reset_index(), hide_index=True, width="stretch", height=height,
        column_config={
            name: st.column_config.TextColumn(name, width=name_width),
            "投递": st.column_config.NumberColumn(t("投递"), width="small"),
            "进面": st.column_config.NumberColumn(t("进面"), width="small"),
            "进面率": st.column_config.ProgressColumn(t("进面率"), format="%.0f%%", min_value=0, max_value=100,
                                                   width="small"),
        })


if n_applied:
    by_resume = rate_table("resume_version")
    by_resume.index = short_names(by_resume.index)
    by_resume = by_resume.groupby(level=0, sort=False).sum().assign(
        进面率=lambda d: d["进面"] / d["投递"] * 100)  # 缩短后同名的版本合并
    by_channel = rate_table("channel")
    # 两张表一样高：跟着行数多的那张走，最多 300（再多就在表里滚动）
    table_h = min(36 * (max(len(by_resume), len(by_channel)) + 1) + 3, 300)
    left, right = st.columns([3, 2], gap="medium")
    with left.container(border=True, height=table_h + 140):
        st.markdown("##### 📄 " + t("按简历版本"))
        few = int((by_resume["投递"] < 3).sum())
        st.caption(t("共 {n} 个版本，有进面的排在前面", n=len(by_resume))
                   + (t("；{n} 个版本投递不到 3 份，进面率仅供参考", n=few) if few else ""))
        rate_view(by_resume, t("简历版本"), table_h)
    with right.container(border=True, height=table_h + 140):
        st.markdown("##### 🧭 " + t("按渠道"))
        st.caption(t("共 {n} 个渠道", n=len(by_channel)))
        rate_view(by_channel, t("渠道"), min(36 * (len(by_channel) + 1) + 3, table_h), name_width="small")
