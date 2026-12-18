"""各页面共用的界面工具：数据加载、日期/进度计算、页面标题、面试时间线、全局样式。"""
from __future__ import annotations

import html
from datetime import date, datetime, timedelta

import numpy as np
import pandas as pd
import streamlit as st

from . import db
from .i18n import month_day, t, weekday

STAGE_COLS = list(db.STAGES)
INTERVIEW_COLS = ["interview1", "interview2", "interview3", "hr_interview"]
STAGE_BY_LABEL = {v: k for k, v in db.STAGES.items()}
ACTIVE = ["已投递", "流程中"]
WEEKDAYS = "一二三四五六日"
# 和 .streamlit/config.toml 里的 chartCategoricalColors 对应
METRIC_COLORS = {"沟通公司": "#4F46E5", "投递简历": "#F59E0B", "约到面试": "#10B981"}
# 约到面试按环节展开时的颜色（中间色调，浅色 / 深色主题都看得清）
STAGE_COLORS = {"笔试": "#8B5CF6", "业务一面": "#0EA5E9", "业务二面": "#10B981", "三面/终面": "#F59E0B",
                "HR面": "#F43F5E"}
PRIMARY = "#4F46E5"

CSS = """
<style>
/* 内容区宽度和留白 */
.block-container {padding-top: 2.2rem; padding-bottom: 3rem; max-width: 1560px;}
/* 带边框的容器做成卡片：轻微阴影 */
[data-testid="stVerticalBlockBorderWrapper"]:has(> div > [data-testid="stVerticalBlock"]),
[data-testid="stMetric"] {box-shadow: 0 1px 2px rgba(16, 24, 40, .04), 0 1px 3px rgba(16, 24, 40, .05);}
[data-testid="stMetric"] {padding: .9rem 1.1rem; min-height: 7.4rem;}
[data-testid="stMetricLabel"] p {font-size: .85rem; opacity: .75;}
/* 标签页：更醒目的选中态 */
.stTabs [data-baseweb="tab-list"] {gap: .25rem;}
.stTabs [data-baseweb="tab"] {padding: .4rem .9rem; border-radius: .6rem .6rem 0 0;}
/* 页面标题下的说明 */
.ja-sub {opacity: .65; margin: -.6rem 0 1.2rem; font-size: .95rem;}
/* 面试时间线 */
.ja-tl {display: flex; flex-direction: column; gap: .55rem;}
.ja-item {display: flex; gap: .85rem; align-items: center; padding: .6rem .75rem; border-radius: .7rem;
          border: 1px solid rgba(127, 127, 160, .18);}
.ja-item.today {border-color: rgba(79, 70, 229, .55); background: rgba(79, 70, 229, .06);}
.ja-date {min-width: 3.3rem; text-align: center; border-radius: .55rem; padding: .3rem .2rem;
          background: rgba(99, 102, 241, .14); color: #6366F1; line-height: 1.15;}
.ja-date b {display: block; font-size: 1.05rem;}
.ja-date span {font-size: .72rem; opacity: .85;}
.ja-main {flex: 1; min-width: 0;}
.ja-title {font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.ja-meta {font-size: .8rem; opacity: .65; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;}
.ja-tag {font-size: .72rem; padding: .1rem .5rem; border-radius: 999px; white-space: nowrap;
         background: rgba(16, 185, 129, .16); color: #10B981; font-weight: 600;}
.ja-tag.soon {background: rgba(245, 158, 11, .18); color: #F59E0B;}
.ja-tag.now {background: #6366F1; color: #fff;}
.ja-empty {opacity: .6; font-size: .9rem; padding: .4rem 0;}
.ja-pills {display: flex; flex-wrap: wrap; gap: .5rem; align-items: center; margin: .1rem 0 .2rem;}
.ja-pill-label {font-size: .8rem; opacity: .6; margin-right: .1rem;}
.ja-pill {display: inline-flex; align-items: center; gap: .4rem; padding: .22rem .7rem; border-radius: 999px;
  font-size: .82rem; background: color-mix(in srgb, var(--c) 12%, transparent);
  border: 1px solid color-mix(in srgb, var(--c) 30%, transparent);}
.ja-pill i {width: .55rem; height: .55rem; border-radius: 50%; background: var(--c);}
.ja-pill b {color: var(--c); font-size: .95rem;}
.ja-stlist {display: flex; flex-direction: column; gap: .55rem; padding-right: .3rem;}
.ja-st {display: grid; grid-template-columns: .6rem 4.6rem 1fr 1.6rem 2.4rem; align-items: center; gap: .5rem;
  font-size: .88rem;}
.ja-st-dot {width: .6rem; height: .6rem; border-radius: 50%;}
.ja-st-bar {height: .45rem; border-radius: 999px; background: rgba(148, 163, 184, .18); overflow: hidden;}
.ja-st-bar i {display: block; height: 100%; border-radius: 999px;}
.ja-st b {text-align: right; font-size: .95rem;}
.ja-st-pct {text-align: right; opacity: .55; font-size: .8rem;}
</style>
"""


def _metric_pill_css() -> str:
    """概览「每日动态」上方可点的合计胶囊：每个按钮用对应折线的颜色，选中时填满"""
    rules = [
        ".st-key-ja_metric_pills button[data-variant='pills'] {border-radius: 999px; padding: .15rem .8rem;"
        " background: color-mix(in srgb, var(--c) 12%, transparent);"
        " border: 1px solid color-mix(in srgb, var(--c) 35%, transparent);}",
        ".st-key-ja_metric_pills button[data-variant='pills'] p {font-size: .85rem;}",
        ".st-key-ja_metric_pills button[data-variant='pills'] p::before {content: ''; display: inline-block;"
        " width: .55rem; height: .55rem; border-radius: 50%; background: var(--c); margin-right: .4rem;}",
        # Streamlit 自己的选中样式（主色浅底）优先级更高，这里要 !important 才盖得住
        ".st-key-ja_metric_pills button[aria-checked='true'] {background: var(--c) !important;"
        " border-color: var(--c) !important; box-shadow: 0 2px 8px color-mix(in srgb, var(--c) 35%, transparent);}",
        ".st-key-ja_metric_pills button[aria-checked='true'] p {color: #fff !important; font-weight: 600;}",
        ".st-key-ja_metric_pills button[aria-checked='true'] p::before {background: #fff;}",
    ]
    rules += [f".st-key-ja_metric_pills button[data-variant='pills']:nth-of-type({i}) {{--c: {c};}}"
              for i, c in enumerate(METRIC_COLORS.values(), 1)]
    return "<style>" + "\n".join(rules) + "</style>"


def setup() -> None:
    """每个页面开头调用：注入样式"""
    st.html(CSS + _metric_pill_css())


def page_header(title: str, subtitle: str = "") -> None:
    st.title(title)
    if subtitle:
        st.html(f'<div class="ja-sub">{subtitle}</div>')


# ---------- 数据 ----------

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


QUIT = "自我放弃"
# 投递列表里「当前进度」下拉能选的值
PROGRESS_OPTIONS = ["未进面", *db.STAGES.values(), "Offer", QUIT, "—"]


def progress(row) -> str:
    """当前进度：走到的最后一个环节；走到过某一环后状态改成「放弃」= 自我放弃"""
    if row["status"] == "Offer":
        return "Offer"
    reached = any(row[c] for c in STAGE_COLS)
    if row["status"] == "放弃" and reached:
        return QUIT
    for c in reversed(STAGE_COLS):
        if row[c]:
            return db.STAGES[c]
    return "未进面" if row["status"] in ACTIVE else "—"


def progress_changes(row: dict, new: str) -> dict:
    """在投递列表里把「当前进度」改成 new 时，要写回数据库的字段（row 是改之前的一行）。
    - 自我放弃：状态改成放弃，环节勾选不动（漏斗照样算走到过哪一步）
    - Offer：状态改成 Offer
    - 选某个环节：勾上它、取消它后面的环节；状态是待投递 / 已投递 / 放弃 / Offer 的改成流程中
    - 未进面：取消全部环节；状态是放弃 / Offer 的改回已投递"""
    if new == QUIT:
        return {"status": "放弃"}
    if new == "Offer":
        return {"status": "Offer"}
    if new == "未进面":
        out = {c: 0 for c in STAGE_COLS}
        if row["status"] in ("放弃", "Offer"):
            out["status"] = "已投递"
        return out
    col = STAGE_BY_LABEL.get(new)
    if col is None:  # 「—」等：不动
        return {}
    i = STAGE_COLS.index(col)
    out = {col: 1, **{c: 0 for c in STAGE_COLS[i + 1:]}}
    if row["status"] in ("待投递", "已投递", "放弃", "Offer"):
        out["status"] = "流程中"
    return out


def fmt_slot(s) -> str:
    """'2026-12-10 14:00' -> '12-10 周四 14:00'"""
    ts = pd.to_datetime(s, errors="coerce")
    if pd.isna(ts):
        return t("时间未定")
    return f"{ts:%m-%d} {weekday(ts)} {ts:%H:%M}"


def day_counts(dates: pd.Series, keys: pd.Series | None = None) -> pd.Series:
    """按天计数；给了 keys 就按天数不重复的 key（同一天沟通同一家公司的多个岗位只算一家）"""
    d = pd.to_datetime(dates, errors="coerce").dt.date
    if keys is None:
        return d.value_counts()
    return pd.DataFrame({"d": d, "k": keys}).dropna().groupby("d")["k"].nunique()


def load() -> dict:
    """页面要用的全部数据"""
    df = db.list_df()
    ivs = db.interviews_df()
    df["progress"] = df.apply(progress, axis=1) if not df.empty else pd.Series(dtype=str)
    today = date.today()
    real_ivs = ivs[~ivs["stage"].isin(db.NOT_INTERVIEW)]
    daily = {
        "沟通公司": day_counts(df["contact_date"], df["company"]),
        "投递简历": day_counts(df.loc[df["status"] != "待投递", "applied_date"]),
        # 约到面试 = 当天约你面试的公司数（同一家同一天约了几轮只算一家；电话面不算）
        "约到面试": day_counts(real_ivs["booked_date"], real_ivs["company"]),
    }
    up = ivs[ivs["result"] == "待面试"].copy()
    up["ts"] = pd.to_datetime(up["scheduled_at"], errors="coerce")
    up = up[(up["ts"] >= pd.Timestamp(today)) & (up["ts"] < pd.Timestamp(today + timedelta(days=8)))]
    return {"df": df, "ivs": ivs, "daily": daily, "upcoming": up.sort_values("ts"), "today": today}


# ---------- 转化漏斗 / 笔试 ----------

# 漏斗主线（笔试不在主线里：很多岗位没有笔试）。每层 = 至少走到这一步：勾了这一环或后面任何一环都算
FUNNEL_STEPS = [
    ("业务一面", ["interview1", "interview2", "interview3", "hr_interview"]),
    ("业务二面", ["interview2", "interview3", "hr_interview"]),  # 三面 / 终面并进业务二面
    ("HR面", ["hr_interview"]),
]


def funnel(applied: pd.DataFrame) -> pd.DataFrame:
    """投递 → 业务一面 → 业务二面 → HR面 → Offer：数量、相对投递的比例、相对上一步的转化率"""
    n = len(applied)
    rows = [("投递", n)]
    rows += [(name, int(applied[cols].any(axis=1).sum()) if n else 0) for name, cols in FUNNEL_STEPS]
    rows.append(("Offer", int((applied["status"] == "Offer").sum()) if n else 0))
    out = pd.DataFrame(rows, columns=["环节", "数量"])
    out["比例"] = out["数量"] / max(n, 1)
    prev = out["数量"].shift(1)
    out["转化"] = (out["数量"] / prev.where(prev > 0)).where(out.index > 0)  # 上一步是 0 时为空
    return out


def written_results(applied: pd.DataFrame, ivs: pd.DataFrame) -> pd.Series:
    """有笔试的投递 → 通过 / 未通过 / 待结果（index 是投递 id）。
    优先用面试日程里这场笔试记的结果；没记的：走到业务一面及以后算通过，状态是未通过算没过，其余待结果"""
    w = ivs[(ivs["stage"] == "written_test") & (ivs["result"] != "取消")] if not ivs.empty else ivs
    recorded = w.sort_values("scheduled_at").groupby("app_id")["result"].last() if not w.empty else pd.Series(dtype=str)
    has = applied[applied["written_test"].astype(bool) | applied["id"].isin(recorded.index)]
    later = ["interview1", "interview2", "interview3", "hr_interview"]
    out = {}
    for r in has.to_dict("records"):
        res = recorded.get(r["id"])
        if res in ("通过", "未通过"):
            out[r["id"]] = res
        elif any(r[c] for c in later) or r["status"] == "Offer":
            out[r["id"]] = "通过"
        elif r["status"] == "未通过":
            out[r["id"]] = "未通过"
        else:
            out[r["id"]] = "待结果"
    return pd.Series(out, dtype=object)


# ---------- 面试时间线 ----------

def _countdown(ts: pd.Timestamp, today: date) -> tuple[str, str]:
    days = (ts.date() - today).days
    if days == 0:
        return t("今天"), "now"
    if days == 1:
        return t("明天"), "soon"
    if days == 2:
        return t("后天"), "soon"
    return t("{n} 天后", n=days), ""


def timeline(upcoming: pd.DataFrame, today: date, limit: int | None = None) -> None:
    """接下来的面试：日期块 + 公司岗位 + 环节/形式/地点 + 倒计时"""
    if upcoming.empty:
        st.html(f'<div class="ja-empty">{t("未来 7 天没有面试安排。")}</div>')
        return
    rows = upcoming.head(limit) if limit else upcoming
    items = []
    for r in rows.itertuples():
        ts = r.ts
        tag, cls = _countdown(ts, today)
        hm = "" if (ts.hour, ts.minute) == (0, 0) else f"{ts:%H:%M}"  # 只填了日期的不显示 00:00
        meta = " · ".join(x for x in [t(db.STAGES.get(r.stage, r.stage)), hm, t(r.mode), r.location] if x)
        e = html.escape
        items.append(
            f'<div class="ja-item{" today" if cls == "now" else ""}">'
            f'<div class="ja-date"><b>{ts:%m/%d}</b><span>{weekday(ts)}</span></div>'
            f'<div class="ja-main"><div class="ja-title">{e(r.company)} · {e(r.position)}</div>'
            f'<div class="ja-meta">{e(meta)}</div></div>'
            f'<span class="ja-tag {cls}">{tag}</span></div>')
    more = len(upcoming) - len(rows)
    tail = f'<div class="ja-empty">{t("还有 {n} 场，去「面试日程」查看", n=more)}</div>' if more > 0 else ""
    st.html(f'<div class="ja-tl">{"".join(items)}{tail}</div>')


def backfill_rows(df: pd.DataFrame, ivs: pd.DataFrame) -> pd.DataFrame:
    """按规则从投递列表的勾选推出缺的面试记录：勾了某个环节、但面试日程里没有这个环节的记录，就补一条。
    - 约到日期：用投递日期，没有用沟通日期，再没有用记录创建日期（估算，导入前可以改）
    - 结果：后面还有环节被勾上 / 状态是 Offer → 通过；这是最后一环且状态是未通过 → 未通过；
      最后一环且状态是放弃（自我放弃）→ 取消；其余 → 已面待结果
    - 面试时间留空（时间未定）"""
    have = set(zip(ivs["app_id"], ivs["stage"])) if not ivs.empty else set()
    out = []
    for r in df.to_dict("records"):
        ticked = [c for c in STAGE_COLS if r.get(c)]
        if not ticked:
            continue
        booked = to_date(r.get("applied_date")) or to_date(r.get("contact_date")) or to_date(
            str(r.get("created_at") or "")[:10])
        for c in ticked:
            if (r["id"], c) in have:
                continue
            later = STAGE_COLS[STAGE_COLS.index(c) + 1:]
            if any(r.get(x) for x in later) or r["status"] == "Offer":
                result = "通过"
            elif r["status"] == "未通过":
                result = "未通过"
            elif r["status"] == "放弃":
                result = "取消"
            else:
                result = "已面待结果"
            out.append({"导入": True, "app_id": r["id"], "公司": r["company"], "岗位": r["position"],
                        "stage": c, "环节": db.STAGES[c], "约到日期": booked, "结果": result})
    return pd.DataFrame(out, columns=["导入", "app_id", "公司", "岗位", "stage", "环节", "约到日期", "结果"])


def pending_results(ivs: pd.DataFrame, now: datetime | None = None) -> pd.DataFrame:
    """面过了还没记结果的：时间已过但还是「待面试」，或者是「已面待结果」。按时间先后"""
    if ivs.empty:
        return ivs.assign(ts=pd.Series(dtype="datetime64[ns]"))
    now = now or datetime.now()
    out = ivs.assign(ts=pd.to_datetime(ivs["scheduled_at"], errors="coerce"))
    past = (out["result"] == "待面试") & (out["ts"] < pd.Timestamp(now))
    return out[past | (out["result"] == "已面待结果")].sort_values("ts")


def result_todo(rows: pd.DataFrame, limit: int | None = None) -> None:
    """待填结果列表：样式和 timeline() 一样，右边标「等结果」或「没记结果」"""
    if rows.empty:
        st.html(f'<div class="ja-empty">{t("面过的都记好结果了 👍")}</div>')
        return
    shown = rows.head(limit) if limit else rows
    e = html.escape
    items = []
    for r in shown.itertuples():
        ts = r.ts
        date_html = (f'<b>{ts:%m/%d}</b><span>{weekday(ts)}</span>' if not pd.isna(ts)
                     else f"<b>—</b><span>{t('未定')}</span>")
        meta = " · ".join(x for x in [t(db.STAGES.get(r.stage, r.stage)),
                                       "" if pd.isna(ts) else f"{ts:%H:%M}", t(r.mode)] if x)
        tag = (t("等结果"), "soon") if r.result == "已面待结果" else (t("没记结果"), "")
        items.append(
            f'<div class="ja-item"><div class="ja-date">{date_html}</div>'
            f'<div class="ja-main"><div class="ja-title">{e(r.company)} · {e(r.position)}</div>'
            f'<div class="ja-meta">{e(meta)}</div></div>'
            f'<span class="ja-tag {tag[1]}">{tag[0]}</span></div>')
    more = len(rows) - len(shown)
    tail = f'<div class="ja-empty">{t("还有 {n} 场，在下面表格里看", n=more)}</div>' if more > 0 else ""
    st.html(f'<div class="ja-tl">{"".join(items)}{tail}</div>')


def text_color() -> str:
    """图表里文字标签的颜色，跟随当前浅色 / 深色主题"""
    return "#E6E8F0" if st.context.theme.type == "dark" else "#1F2433"


def greeting() -> str:
    h = datetime.now().hour
    return t("早上好" if h < 11 else "中午好" if h < 13 else "下午好" if h < 18 else "晚上好")


def today_str(d: date) -> str:
    return f"{month_day(d)} · {weekday(d)}"


# ---------- 模型能力提示 ----------

IMAGE_TYPES = ["png", "jpg", "jpeg", "webp"]
DOC_TYPES = ["pdf", "docx", "txt", "md"]


def jd_upload_types() -> list[str]:
    """上传 JD 能选的文件类型：当前模型不能看图就不收截图"""
    from . import llm
    return (IMAGE_TYPES if llm.capabilities()["vision"] else []) + DOC_TYPES


def capability_note(cap: str, text: str) -> bool:
    """这项能力没开就显示一行提示 + 去模型设置的链接；返回能力开没开"""
    from . import llm
    if llm.capabilities()[cap]:
        return True
    a, b = st.columns([5, 1], vertical_alignment="center")
    a.caption(f"⚠️ {text}")
    b.page_link("views/settings.py", label=t("模型设置 →"))
    return False
