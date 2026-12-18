"""额度监控：每次调用大模型的 tokens 和估算费用——按功能、按天、按月、按模型，以及调用明细和单价设置"""
import calendar
import html
from datetime import date, timedelta

import altair as alt
import pandas as pd
import streamlit as st

from job_agent import ui, usage
from job_agent.i18n import is_en, t

ui.setup()
ui.page_header("📊 " + t("额度监控"), t("每次调用大模型都会记下用在哪、花了多少 tokens；费用按下面的单价估算，以控制台账单为准"))

cfg = usage.load_config()
df = usage.add_cost(usage.load(), cfg["prices"])
# 功能名按当前语言显示（数据库里存的是中文）
df = df.assign(group=df["group"].map(t), task=df["task"].map(usage.task_label))
today = date.today()
month = today.strftime("%Y-%m")
COLORS = {t(g): c for g, c in usage.GROUP_COLORS.items()}
GROUPS = list(COLORS)


def fmt_tok(n: float) -> str:
    n = int(n)
    if is_en():
        return f"{n / 1e9:.2f}B" if n >= 1e9 else f"{n / 1e6:.2f}M" if n >= 1e6 else f"{n / 1e3:.1f}K" if n >= 1e4 else f"{n:,}"
    return f"{n / 1e8:.2f} 亿" if n >= 1e8 else f"{n / 1e4:.1f} 万" if n >= 1e4 else f"{n:,}"


def fmt_cost(x: float) -> str:
    return f"¥{x:,.2f}" if x >= 1 or x == 0 else f"¥{x:.4f}"


def color_scale(domain=None):
    d = domain or GROUPS
    return alt.Scale(domain=d, range=[COLORS.get(g, "#94A3B8") for g in d])


AXIS_X = dict(grid=False, ticks=False, domain=False, labelPadding=8, labelOverlap=True)
AXIS_Y = dict(domain=False, ticks=False, gridDash=[3, 4], gridOpacity=0.6)
METRICS = {"费用": ("cost", t("元")), "tokens": ("total_tokens", "tokens")}


# ---------- 指标卡片 ----------
def total(d: pd.DataFrame, col: str) -> float:
    return float(d[col].sum()) if len(d) else 0.0


d_today, d_yday = df[df["date"] == today], df[df["date"] == today - timedelta(days=1)]
d_month = df[df["month"] == month]
days_in_month = calendar.monthrange(today.year, today.month)[1]
month_cost = total(d_month, "cost")
forecast = month_cost / today.day * days_in_month
budget = float(cfg["budget_month"] or 0)

CARD = {"border": True, "height": 150}
k = st.columns(4)
k[0].metric(t("今日费用"), fmt_cost(total(d_today, "cost")), help=t("和昨天比；箭头向上是红色（花得更多）"),
            delta=t("{x} 元", x=f"{total(d_today, 'cost') - total(d_yday, 'cost'):+.2f}"), delta_color="inverse", **CARD)
k[1].metric(t("今日 tokens"), fmt_tok(total(d_today, "total_tokens")), **CARD,
            delta=t("{n} 次调用", n=len(d_today)), delta_color="off")
k[2].metric(t("本月费用"), fmt_cost(month_cost), **CARD,
            delta=t("月底预计 {x}", x=fmt_cost(forecast)), delta_color="off",
            help=t("月底预计 = 本月已花 ÷ 已过天数 × 本月天数"))
k[3].metric(t("本月 tokens"), fmt_tok(total(d_month, "total_tokens")), **CARD,
            delta=t("{n} 次，失败 {f} 次", n=len(d_month), f=int((d_month["ok"] == 0).sum())), delta_color="off")

if budget > 0:
    ratio = month_cost / budget
    with st.container(border=True):
        b1, b2 = st.columns([5, 2], vertical_alignment="center")
        b1.progress(min(ratio, 1.0), text=t("本月预算 {b}，已用 {r}，剩 {left}", b=fmt_cost(budget), r=f"{ratio:.0%}",
                                            left=fmt_cost(max(budget - month_cost, 0))))
        if ratio >= 1:
            b2.error(t("本月已超预算"), icon="🚨")
        elif forecast > budget:
            b2.warning(t("按现在的速度，月底会超预算（预计 {x}）", x=fmt_cost(forecast)), icon="⚠️")
        else:
            b2.success(t("在预算内"), icon="✅")

if df.empty:
    st.info(t("还没有调用记录。之后每次用到 AI（识别 JD、生成项目描述、JD 匹配、模拟面试、录音复盘…）都会记在这里。"))

# ---------- 每日消耗 ----------
else:
    with st.container(border=True):
        h1, h2, h3 = st.columns([2, 2, 1.2], vertical_alignment="center")
        h1.markdown("##### 📈 " + t("每日消耗"))
        n_days = h2.segmented_control(t("范围"), [7, 14, 30, 90], default=30, format_func=lambda d: t("{n} 天", n=d),
                                      label_visibility="collapsed", key="usg_days") or 30
        metric = h3.segmented_control(t("指标"), list(METRICS), default="费用", label_visibility="collapsed",
                                      key="usg_metric", format_func=t) or "费用"
        metric_name = t(metric)
        col, unit = METRICS[metric]
        days = [today - timedelta(days=i) for i in range(n_days - 1, -1, -1)]
        grid = pd.MultiIndex.from_product([days, GROUPS], names=["date", "group"])
        daily = (df[df["date"].isin(days)].groupby(["date", "group"])[[col, "id"]]
                 .agg({col: "sum", "id": "count"}).reindex(grid, fill_value=0).reset_index())
        daily["日期"] = pd.to_datetime(daily["date"]).dt.strftime("%m-%d")
        daily = daily.rename(columns={col: "值", "id": "次数", "group": "功能"})
        span = daily.groupby("功能")["值"].sum()
        shown = [g for g in GROUPS if span.get(g, 0) > 0] or GROUPS
        daily = daily[daily["功能"].isin(shown)]
        st.caption(t("近 {n} 天合计 ", n=n_days)
                   + (fmt_cost(span.sum()) if metric == "费用" else f"{fmt_tok(span.sum())} tokens")
                   + "　｜　" + "　".join(f"{g} {fmt_cost(v) if metric == '费用' else fmt_tok(v)}"
                                         for g, v in span[shown].sort_values(ascending=False).items()))
        bars = alt.Chart(daily).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3).encode(
            x=alt.X("日期:N", sort=None, title=None, axis=alt.Axis(labelAngle=0 if n_days <= 14 else -45, **AXIS_X)),
            y=alt.Y("值:Q", stack=True, title=unit, axis=alt.Axis(**AXIS_Y)),
            color=alt.Color("功能:N", scale=color_scale(shown), sort=shown,
                            legend=alt.Legend(orient="top", title=None, labelColor=ui.text_color())),
            order=alt.Order("功能:N"),
            tooltip=[alt.Tooltip("日期:N", title=t("日期")), alt.Tooltip("功能:N", title=t("功能")),
                     alt.Tooltip("值:Q", title=metric_name, format=".4f" if metric == "费用" else ",d"),
                     alt.Tooltip("次数:Q", title=t("调用次数"))])
        st.altair_chart(bars.properties(height=300).configure_view(strokeWidth=0), width="stretch")

    # ---------- 每月消耗 + 按模型 ----------
    left, right = st.columns([3, 2], gap="medium")
    with left.container(border=True, height=400):
        st.markdown("##### 🗓️ " + t("每月消耗（{m}）", m=metric_name))
        monthly = (df.groupby(["month", "group"])[col].sum().reset_index()
                   .rename(columns={"month": "月份", "group": "功能", col: "值"}))
        months = sorted(monthly["月份"].unique())[-12:]
        monthly = monthly[monthly["月份"].isin(months)]
        m_shown = [g for g in GROUPS if g in set(monthly["功能"])]
        mbars = alt.Chart(monthly).mark_bar(cornerRadiusTopLeft=3, cornerRadiusTopRight=3, size=36).encode(
            x=alt.X("月份:N", title=None, axis=alt.Axis(labelAngle=0, **AXIS_X)),
            y=alt.Y("值:Q", stack=True, title=unit, axis=alt.Axis(**AXIS_Y)),
            color=alt.Color("功能:N", scale=color_scale(m_shown), sort=m_shown,
                            legend=alt.Legend(orient="top", title=None, columns=4, labelColor=ui.text_color())),
            order=alt.Order("功能:N"),
            tooltip=[alt.Tooltip("月份:N", title=t("月份")), alt.Tooltip("功能:N", title=t("功能")),
                     alt.Tooltip("值:Q", title=metric_name, format=".4f" if metric == "费用" else ",d")])
        totals = monthly.groupby("月份", as_index=False)["值"].sum()
        totals["标签"] = totals["值"].map(fmt_cost if metric == "费用" else fmt_tok)
        labels = alt.Chart(totals).mark_text(dy=-8, fontSize=12, color=ui.text_color()).encode(
            x="月份:N", y="值:Q", text="标签:N")
        st.altair_chart(alt.layer(mbars, labels).properties(height=300).configure_view(strokeWidth=0), width="stretch")

    with right.container(border=True, height=400):
        st.markdown("##### 🧩 " + t("按模型（本月{m}）", m=metric_name))
        by_model = d_month.groupby("model", as_index=False).agg(值=(col, "sum"), 次数=("id", "count"))
        by_model = by_model[by_model["值"] > 0]
        if by_model.empty:
            st.caption(t("本月还没有消耗。"))
        else:
            by_model["占比"] = by_model["值"] / by_model["值"].sum()
            pie = alt.Chart(by_model).mark_arc(innerRadius=62, cornerRadius=4, padAngle=0.02).encode(
                theta=alt.Theta("值:Q"), color=alt.Color("model:N", title=None,
                                                          legend=alt.Legend(orient="bottom", columns=1,
                                                                            labelColor=ui.text_color())),
                tooltip=[alt.Tooltip("model:N", title=t("模型")), alt.Tooltip("值:Q", title=metric_name,
                                                                           format=".4f" if metric == "费用" else ",d"),
                         alt.Tooltip("占比:Q", title=t("占比"), format=".0%"), alt.Tooltip("次数:Q", title=t("次数"))])
            st.altair_chart(pie.properties(height=300).configure_view(strokeWidth=0), width="stretch")

    # ---------- 各功能明细 ----------
    with st.container(border=True):
        h1, h2 = st.columns([2, 3], vertical_alignment="center")
        h1.markdown("##### 🔍 " + t("用在哪：各功能消耗"))
        scope = h2.segmented_control(t("统计范围"), ["今日", "本月", "近 30 天", "全部"], default="本月",
                                     label_visibility="collapsed", key="usg_scope", format_func=t) or "本月"
        part = {"今日": d_today, "本月": d_month, "全部": df,
                "近 30 天": df[df["date"] >= today - timedelta(days=29)]}[scope]
        if part.empty:
            st.caption(t("{scope}没有调用。", scope=t(scope)))
        else:
            by_task = part.groupby(["group", "task"], as_index=False).agg(
                次数=("id", "count"), 失败=("ok", lambda s: int((s == 0).sum())),
                输入=("prompt_tokens", "sum"), 输出=("completion_tokens", "sum"), 思考=("reasoning_tokens", "sum"),
                合计=("total_tokens", "sum"), 音频秒数=("seconds", "sum"), 费用=("cost", "sum"),
                平均耗时=("ms", "mean"))
            by_task["每次费用"] = by_task["费用"] / by_task["次数"]
            by_task["平均耗时"] = (by_task["平均耗时"] / 1000).round(1)
            sort_col = "费用" if metric == "费用" else "合计"
            by_task = by_task.sort_values(sort_col, ascending=False)
            by_task["占比"] = by_task[sort_col] / (by_task[sort_col].sum() or 1)
            hbar = alt.Chart(by_task).mark_bar(cornerRadiusTopRight=4, cornerRadiusBottomRight=4, height=18).encode(
                y=alt.Y("task:N", sort=list(by_task["task"]), title=None,
                        axis=alt.Axis(ticks=False, domain=False, labelLimit=240, labelOverlap=False)),
                x=alt.X(f"{sort_col}:Q", title=unit, axis=alt.Axis(**AXIS_Y)),
                color=alt.Color("group:N", scale=color_scale(), legend=None),
                tooltip=[alt.Tooltip("task:N", title=t("功能")), alt.Tooltip("次数:Q", title=t("次数")),
                         alt.Tooltip("合计:Q", title="tokens", format=",d"),
                         alt.Tooltip("费用:Q", title=t("费用"), format=".4f"),
                         alt.Tooltip("占比:Q", title=t("占比"), format=".0%")])
            text = hbar.mark_text(align="left", dx=4, fontSize=11, color=ui.text_color()).encode(
                text=alt.Text("占比:Q", format=".0%"))
            st.altair_chart(alt.layer(hbar, text).properties(height=alt.Step(28))
                            .configure_view(strokeWidth=0), width="stretch")
            st.dataframe(
                by_task.drop(columns=["group"]), hide_index=True, width="stretch",
                column_config={
                    "task": st.column_config.TextColumn(t("功能·用途")),
                    "次数": st.column_config.NumberColumn(t("次数")),
                    "失败": st.column_config.NumberColumn(t("失败")),
                    "输入": st.column_config.NumberColumn(t("输入 tokens"), format="localized"),
                    "输出": st.column_config.NumberColumn(t("输出 tokens"), format="localized",
                                                        help=t("含思考部分（开了深度思考时输出会多很多）")),
                    "思考": st.column_config.NumberColumn(t("其中思考"), format="localized",
                                                        help=t("接口返回了思考 tokens 才有，千问部分模型不返回")),
                    "合计": st.column_config.NumberColumn(t("合计 tokens"), format="localized"),
                    "音频秒数": st.column_config.NumberColumn(t("音频秒数"), format="%.0f"),
                    "费用": st.column_config.NumberColumn(t("费用（元）"), format="%.4f"),
                    "每次费用": st.column_config.NumberColumn(t("平均每次（元）"), format="%.4f"),
                    "平均耗时": st.column_config.NumberColumn(t("平均耗时（秒）")),
                    "占比": st.column_config.ProgressColumn(t("{m}占比", m=metric_name), format="percent", min_value=0,
                                                          max_value=1)})
            st.caption(t("向量有缓存：同样的文本第二次检索不调接口、不记用量。录音转写按音频秒数计费，tokens 只作参考。"))

    # ---------- 调用明细 ----------
    with st.container(border=True):
        h1, h2, h3 = st.columns([2, 2, 2], vertical_alignment="center")
        h1.markdown("##### 🧾 " + t("调用明细"))
        pick = h2.multiselect(t("功能"), sorted(df["task"].unique()), placeholder=t("全部功能"),
                              label_visibility="collapsed", key="usg_tasks")
        only_fail = h3.toggle(t("只看失败的"), key="usg_fail")
        rows = df if not pick else df[df["task"].isin(pick)]
        if only_fail:
            rows = rows[rows["ok"] == 0]
        rows = rows.sort_values("ts", ascending=False).head(500)
        st.dataframe(
            rows.assign(类型=rows["kind"].map(usage.KIND_LABELS).fillna(rows["kind"]).map(t),
                        状态=rows["ok"].map({1: "✅", 0: "❌"}), 耗时=(rows["ms"] / 1000).round(1))
            [["ts", "task", "类型", "model", "prompt_tokens", "completion_tokens", "reasoning_tokens",
              "total_tokens", "seconds", "cost", "耗时", "状态", "error"]],
            hide_index=True, width="stretch", height=360,
            column_config={"ts": t("时间"), "task": t("功能·用途"), "model": t("模型"), "类型": t("类型"),
                           "prompt_tokens": st.column_config.NumberColumn(t("输入"), format="localized"),
                           "completion_tokens": st.column_config.NumberColumn(t("输出"), format="localized"),
                           "reasoning_tokens": st.column_config.NumberColumn(t("思考"), format="localized"),
                           "total_tokens": st.column_config.NumberColumn(t("合计"), format="localized"),
                           "seconds": st.column_config.NumberColumn(t("音频秒"), format="%.0f"),
                           "cost": st.column_config.NumberColumn(t("费用（元）"), format="%.5f"),
                           "耗时": st.column_config.NumberColumn(t("耗时（秒）")), "状态": t("状态"),
                           "error": t("错误")})
        st.caption(t("显示最近 {n} 条（最多 500 条）。", n=len(rows)))

# ---------- 单价与预算 ----------
with st.expander("💰 " + t("单价与预算设置"), expanded=df.empty):
    used = set(df.loc[df["ok"] == 1, "model"]) if len(df) else set()  # 调用失败的（如模型名写错）不算
    missing = sorted(m for m in used - set(cfg["prices"]) if m)
    if missing:
        st.warning(t("这些模型还没有单价，费用按 0 算：") + t("、").join(html.escape(m) for m in missing))
    price_df = pd.DataFrame([{"模型": m, **{k: float(v.get(k) or 0) for k in ("input", "output", "per_second")}}
                             for m, v in {**cfg["prices"], **{m: {} for m in missing}}.items()])
    edited = st.data_editor(
        price_df, num_rows="dynamic", hide_index=True, width="stretch", key="usg_prices",
        column_config={"模型": st.column_config.TextColumn(t("模型"), required=True),
                       "input": st.column_config.NumberColumn(t("输入（元 / 百万 tokens）"), min_value=0, format="%.4f"),
                       "output": st.column_config.NumberColumn(t("输出（元 / 百万 tokens）"), min_value=0, format="%.4f"),
                       "per_second": st.column_config.NumberColumn(t("录音（元 / 秒）"), min_value=0, format="%.5f")})
    new_budget = st.number_input(t("每月预算（元，0 = 不设）"), min_value=0.0, value=budget, step=10.0, key="usg_budget")
    st.caption(t("默认单价：qwen3.7-plus 按百炼 0~256K 档标价（输入 2 元、输出 8 元 / 百万 tokens），其余是估计值。"
                 "请对照百炼或 DeepSeek 控制台的价格页核对；改了单价，历史费用按新单价重算。"))
    if st.button(t("保存单价和预算"), type="primary"):
        prices = {str(r["模型"]).strip(): {k: float(r[k] or 0) for k in ("input", "output", "per_second")}
                  for _, r in edited.iterrows() if str(r["模型"] or "").strip()}
        usage.save_config(prices, float(new_budget))
        st.toast(t("已保存"))
        st.rerun()
