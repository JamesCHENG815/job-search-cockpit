"""求职助手：让模型通过工具调用（function calling）自己决定查什么、做什么。

一轮用户消息的流程：模型看对话 → 决定调哪些工具 → 代码执行、把结果交回模型 → 再决定……直到给出回答。
- 读的工具（查投递、看面试、JD 匹配、查用量）直接执行
- 写的工具（新增投递、改投递、记面试）先停下，等用户在页面上点「确认」才执行；点「取消」就告诉模型用户没同意
- 每轮最多 MAX_STEPS 次模型调用，防止死循环；每次调用都记进额度监控（求职助手·对话）

对话状态是一个 dict（存在 session_state 里）：messages 是发给模型的 OpenAI 格式消息，
以「_」开头的键只给页面显示用，发给模型前会去掉。"""
from __future__ import annotations

import re

import json
from datetime import date, datetime, timedelta

import pandas as pd

from . import db, jd_match, llm, projects, ui, usage
from .i18n import is_en, t, weekday

MAX_STEPS = 8
TASK = "求职助手·对话"
STAGE_BY_NAME = {v: k for k, v in db.STAGES.items()}

PAGES = {
    "投递管理": "views/applications.py", "面试日程": "views/interviews.py", "JD 匹配": "views/jd_match.py",
    "生成项目描述": "views/resume_generate.py", "项目库": "views/resume_library.py",
    "组装简历": "views/resume_assemble.py", "AI 模拟面试": "views/mock_interview.py",
    "面试录音复盘": "views/recordings.py", "额度监控": "views/usage.py", "模型设置": "views/settings.py",
}

SYSTEM = """你是求职助手，帮用户管理求职：投递记录、面试安排、JD 匹配、简历和模拟面试。今天是 {today}（{weekday}）。

规则：
- 涉及用户数据的事实（有哪些投递、面试时间、状态、花了多少钱）必须先调工具查，不要编；查不到就如实说。
- 需要多步时自己拆开、依次调工具，拿到结果再决定下一步；能一次查清的不要反复调。
- 新增 / 修改投递、记面试这类写操作：直接调工具，页面会让用户确认后才执行，不用先口头问「要不要」。
  但公司、岗位、面试时间这类关键信息缺失或有歧义时，先问用户，不要猜。用户取消了就别再重复同一个操作，回一句「好的，没有执行」即可。
- 一次只改用户明确要求的内容。日期用 YYYY-MM-DD，时间用 YYYY-MM-DD HH:MM；「明天」「下周三」按今天换算。
- 状态只能是：{statuses}。面试环节只能是：{stages}。
- 面试记录一轮一条：「约了二面」「HR 面约在周五」是新的一轮，用 add_interview 新记一场；只有同一轮改期、改形式、记结果才用 update_interview。
- 用户想去做的事要在别的页面完成（生成简历、开始模拟面试…）时，调 open_page 给出入口。
- 回答用{reply_lang}，简洁，先给结论；列表不超过 10 条，多了说总数。提到投递时带上公司和岗位。工具结果里的 id、app_id、interview_id 是内部编号，只用来调工具，回复里一个都不要写（包括括号里的「id: 8」）；也不用讲自己下一步要调什么工具。"""


# 模型偶尔还是会把内部编号写进回复（「找到了示例公司H的投递记录（id: 8）」），显示前用代码去掉
_ID = r"(?:app_id|interview_id|app id|id|ID|Id|编号)"
_ID_PATTERNS = [
    re.compile(rf"\s*[（(]\s*(?:投递|面试)?\s*{_ID}\s*(?:是|为|[:：=])?\s*#?\d+\s*[）)]"),          # （id: 8）
    re.compile(rf"[，,]?\s*(?:它的|其|的)?(?:投递|面试)?(?:记录)?\s*{_ID}\s*(?:是|为|[:：=])\s*#?\d+"),  # 的投递ID是8
    re.compile(rf"\b{_ID}\s*[:：=]\s*#?\d+\s*[，,、]?\s*"),                                        # app_id=8，
]


def hide_ids(text: str) -> str:
    for pat in _ID_PATTERNS:
        text = pat.sub("", text or "")
    text = re.sub(r"([（(])\s*[,，、]\s*", r"\1", text)   # 去掉后留下的「（, 」
    text = re.sub(r"\s*[（(]\s*[）)]", "", text)           # 和空括号
    return re.sub(r"(?m)^[ \t]*(?:[-*•]|\d+[.、])[ \t]*$\n?", "", text)  # 整条只剩编号的列表项


def _fn(name: str, desc: str, props: dict, required: list[str] | None = None) -> dict:
    return {"type": "function", "function": {"name": name, "description": desc, "parameters": {
        "type": "object", "properties": props, "required": required or []}}}


_S = {"type": "string"}
_I = {"type": "integer"}
TOOLS = [
    _fn("search_applications", "查投递记录列表（按状态 / 关键词 / 投递日期筛选）。返回 id、公司、岗位、状态、当前进度、日期、下一步",
        {"status": {**_S, "enum": db.STATUSES, "description": "按状态筛选"},
         "keyword": {**_S, "description": "公司或岗位里包含的词"},
         "applied_after": {**_S, "description": "投递日期不早于 YYYY-MM-DD"},
         "limit": {**_I, "description": "最多返回几条，默认 20"}}),
    _fn("get_application", "看一条投递的详情：JD 摘要、备注、下一步、所有面试安排", {"app_id": _I}, ["app_id"]),
    _fn("upcoming_interviews", "未来几天的面试安排（含今天）", {"days": {**_I, "description": "默认 7"}}),
    _fn("follow_ups", "该跟进的事：下一步日期已到期或快到期的投递，以及投递后很久没进展的",
        {"days": {**_I, "description": "往后看几天，默认 3"},
         "stale_days": {**_I, "description": "投递超过几天没进展算要跟进，默认 10"}}),
    _fn("overview", "求职整体数据：各状态数量、进面率、Offer、本周 / 今天投递数", {}),
    _fn("match_jd", "用这条投递的 JD 原文，对照用户的项目库和工作经历算匹配度：推荐放哪几个项目、每条要求的支撑情况、缺的关键词。"
        "会调一次模型拆 JD，要几秒", {"app_id": _I}, ["app_id"]),
    _fn("usage_summary", "AI 用量和估算费用：今天、本月、按功能", {}),
    _fn("add_application", "新增一条投递（需要用户确认）",
        {"company": _S, "position": _S, "city": _S, "channel": {**_S, "description": "渠道，如 BOSS直聘、官网、内推"},
         "status": {**_S, "enum": db.STATUSES, "description": "默认 已投递"},
         "applied_date": {**_S, "description": "YYYY-MM-DD，默认今天"}, "jd_text": _S, "notes": _S,
         "next_step": _S, "next_date": {**_S, "description": "YYYY-MM-DD"}}, ["company", "position"]),
    _fn("update_application", "修改一条投递的状态 / 下一步 / 备注（需要用户确认）。只传要改的字段",
        {"app_id": _I, "status": {**_S, "enum": db.STATUSES}, "next_step": _S,
         "next_date": {**_S, "description": "YYYY-MM-DD；传空字符串表示清空"},
         "append_note": {**_S, "description": "追加到备注末尾的一句话（不会覆盖原备注）"}}, ["app_id"]),
    _fn("add_interview", "给一条投递记一场约到的面试（需要用户确认）。会自动勾上该环节、状态改为流程中。"
        "约到了新的一轮（比如一面过了、约了二面）也用这个新记一场，不要去改上一轮的记录",
        {"app_id": _I, "stage": {**_S, "enum": list(db.STAGES.values())},
         "scheduled_at": {**_S, "description": "面试时间 YYYY-MM-DD HH:MM"},
         "mode": {**_S, "enum": db.INTERVIEW_MODES}, "location": {**_S, "description": "地址或会议链接"}},
        ["app_id", "stage", "scheduled_at"]),
    _fn("update_interview", "修改已经记过的同一场面试：改时间、形式、地点，或记结果（需要用户确认）。"
        "同一轮改期用这个，不要新记一场；换了一轮（一面 → 二面）不能用这个，要用 add_interview。"
        "interview_id 从 upcoming_interviews 或 get_application 里拿",
        {"interview_id": _I,
         "stage": {**_S, "enum": list(db.STAGES.values()),
                   "description": "用户说的是哪一轮面试，用来核对 interview_id 是不是那一场"},
         "scheduled_at": {**_S, "description": "新的面试时间 YYYY-MM-DD HH:MM"},
         "mode": {**_S, "enum": db.INTERVIEW_MODES}, "location": _S,
         "result": {**_S, "enum": db.INTERVIEW_RESULTS}}, ["interview_id", "stage"]),
    _fn("open_page", "给用户一个去某个页面的入口按钮（生成简历、模拟面试等要在对应页面完成）",
        {"page": {**_S, "enum": list(PAGES)}, "reason": {**_S, "description": "一句话说明去那里做什么"}}, ["page"]),
]
WRITE_TOOLS = {"add_application", "update_application", "add_interview", "update_interview"}
TOOL_LABELS = {"search_applications": "查投递", "get_application": "看投递详情", "upcoming_interviews": "查面试安排",
               "follow_ups": "查待跟进", "overview": "看整体数据", "match_jd": "JD 匹配", "usage_summary": "查 AI 用量",
               "add_application": "新增投递", "update_application": "修改投递", "add_interview": "记面试", "update_interview": "改面试",
               "open_page": "打开页面"}


class ToolError(Exception):
    pass


# ---------- 读 ----------

def _apps() -> pd.DataFrame:
    df = db.list_df()
    if not df.empty:
        df["progress"] = df.apply(ui.progress, axis=1)
    return df


def _row(app_id) -> dict:
    df = _apps()
    hit = df[df["id"] == int(app_id)] if not df.empty else df
    if hit.empty:
        raise ToolError(t("没有 id={id} 的投递，先用 search_applications 查 id", id=app_id))
    return hit.iloc[0].to_dict()


def _wd(v) -> str:
    """'2026-12-12 15:00' → '2026-12-12 15:00（周六）'：模型自己算星期容易错"""
    v = _s(v)
    try:
        wd = weekday(date.fromisoformat(v[:10])) if v else ""
    except ValueError:
        return v
    return (f"{v} ({wd})" if is_en() else f"{v}（{wd}）") if v else ""


def _s(v) -> str:
    """数据库里的空值（None / NaN）→ 空字符串"""
    return "" if v is None or (isinstance(v, float) and pd.isna(v)) else str(v)


def _brief(r: dict) -> dict:
    return {"id": int(r["id"]), "公司": r["company"], "岗位": r["position"], "城市": r.get("city") or "",
            "状态": r["status"], "当前进度": r.get("progress", ""), "投递日期": r.get("applied_date") or "",
            "下一步": _s(r.get("next_step")), "下一步日期": _wd(r.get("next_date"))}


def search_applications(status: str = "", keyword: str = "", applied_after: str = "", limit: int = 20) -> dict:
    df = _apps()
    if df.empty:
        return {"总数": 0, "投递": []}
    if status:
        df = df[df["status"] == status]
    if keyword:
        df = df[df["company"].str.contains(keyword, case=False, na=False)
                | df["position"].str.contains(keyword, case=False, na=False)]
    if applied_after:
        df = df[df["applied_date"].fillna("") >= applied_after]
    return {"总数": len(df), "投递": [_brief(r) for r in df.head(max(1, min(int(limit or 20), 50))).to_dict("records")]}


def get_application(app_id: int) -> dict:
    r = _row(app_id)
    ivs = db.interviews_df()
    ivs = ivs[ivs["app_id"] == int(app_id)]
    return _brief(r) | {
        "渠道": r.get("channel") or "", "简历版本": r.get("resume_version") or "", "备注": (r.get("notes") or "")[:800],
        "JD 原文": (r.get("jd_text") or "")[:1500] or "（没存 JD 原文）",
        "面试": [{"面试 id": int(i["id"]), "环节": db.STAGES.get(i["stage"], i["stage"]), "时间": _wd(i["scheduled_at"]),
                "形式": _s(i["mode"]),
                "结果": i["result"]} for i in ivs.to_dict("records")]}


def upcoming_interviews(days: int = 7) -> dict:
    ivs = db.interviews_df()
    ivs["ts"] = pd.to_datetime(ivs["scheduled_at"], errors="coerce")
    start = pd.Timestamp(date.today())
    ivs = ivs[(ivs["ts"] >= start) & (ivs["ts"] < start + pd.Timedelta(days=int(days or 7) + 1))].sort_values("ts")
    return {"场数": len(ivs), "面试": [{"面试 id": int(i["id"]), "投递 id": int(i["app_id"]), "公司": i["company"],
                                     "岗位": i["position"], "环节": db.STAGES.get(i["stage"], i["stage"]),
                                     "时间": _wd(i["scheduled_at"]),
                                     "形式": i["mode"] or "", "地点": i["location"] or "", "结果": i["result"]}
                                    for i in ivs.to_dict("records")]}


def follow_ups(days: int = 3, stale_days: int = 10) -> dict:
    df = _apps()
    if df.empty:
        return {"到期待办": [], "久无进展": []}
    today = date.today()
    nd = pd.to_datetime(df["next_date"], errors="coerce").dt.date
    due = df[nd.notna() & (nd <= today + timedelta(days=int(days or 3))) & df["status"].isin(ui.ACTIVE + ["待投递"])]
    ad = pd.to_datetime(df["applied_date"], errors="coerce").dt.date
    stale = df[(df["status"] == "已投递") & ad.notna() & (ad <= today - timedelta(days=int(stale_days or 10)))
               & (df["progress"] == "未进面")]
    return {"到期待办": [_brief(r) | {"已过期": str(r["next_date"]) < today.isoformat()} for r in due.to_dict("records")][:20],
            "久无进展": [_brief(r) for r in stale.sort_values("applied_date").to_dict("records")][:20],
            "久无进展总数": len(stale)}


def overview() -> dict:
    df = _apps()
    if df.empty:
        return {"投递总数": 0}
    applied = df[df["status"] != "待投递"]
    n_iv = int(applied[ui.INTERVIEW_COLS].any(axis=1).sum()) if len(applied) else 0
    today = date.today()
    week = (today - timedelta(days=today.weekday())).isoformat()
    return {"投递总数": len(applied), "各状态": df["status"].value_counts().to_dict(),
            "当前进度分布": df["progress"].value_counts().to_dict(),
            "进面率": f"{n_iv / len(applied):.0%}" if len(applied) else "—",
            "本周投递": int((applied["applied_date"].fillna("") >= week).sum()),
            "今天投递": int((applied["applied_date"].fillna("") == today.isoformat()).sum())}


def match_jd(app_id: int) -> dict:
    r = _row(app_id)
    jd = (r.get("jd_text") or "").strip()
    if not jd:
        raise ToolError(t("这条投递没存 JD 原文，没法匹配：请用户在投递管理里补上 JD"))
    reqs = jd_match.extract_requirements(jd)
    if not reqs:
        raise ToolError(t("没能从 JD 里拆出要求"))
    lib, works = db.list_projects(), db.list_work()
    syn = projects.load_synonyms()
    base_units = jd_match.other_units(works, [], "")
    units = jd_match.project_units(lib)
    with llm.task("求职助手·JD 匹配向量"):
        matrix, vec = jd_match.match_matrix(reqs, units + base_units, syn, jd_match.embedder())
        base = [max([row[len(units) + j] for j in range(len(base_units))], default=0.0) for row in matrix]
        recs = jd_match.recommend(reqs, lib, units, [row[:len(units)] for row in matrix], base=base) if lib else []
        picked = [x["project"] for x in recs if x["recommended"]]
        cov_units = jd_match.project_units(picked) + base_units
        cov = jd_match.coverage(reqs, cov_units, jd_match.match_matrix(reqs, cov_units, syn, jd_match.embedder())[0]) \
            if cov_units else {"rows": [r_ | {"status": jd_match.MISS} for r_ in reqs], "score": 0.0}
    return {"岗位": f"{r['company']} · {r['position']}", "匹配度": f"{cov['score']:.0%}",
            "推荐项目": [{"项目": x["project"]["name"], "单独匹配度": f"{x['score']:.0%}"} for x in recs[:5]
                     if x["recommended"]],
            "项目库里的项目数": len(lib),
            "要求": [{"要求": x["text"], "级别": x["level"], "情况": x["status"]} for x in cov["rows"]],
            "缺的关键词": jd_match.missing_keywords(reqs, cov_units, syn)[:15],
            "说明": "匹配度按 JD 要求加权（必须项 2 倍）；详细的可以去「JD 匹配」页逐条看" + ("" if vec == "已开" else "（只用了关键词匹配）")}


def usage_summary() -> dict:
    cfg = usage.load_config()
    df = usage.add_cost(usage.load(), cfg["prices"])
    if df.empty:
        return {"说明": "还没有用量记录"}
    today, month = date.today(), date.today().strftime("%Y-%m")
    m = df[df["month"] == month]
    return {"今天费用（元）": round(float(df.loc[df["date"] == today, "cost"].sum()), 4),
            "本月费用（元）": round(float(m["cost"].sum()), 4), "本月 tokens": int(m["total_tokens"].sum()),
            "本月预算（元）": cfg["budget_month"],
            "本月按功能（元）": {k: round(float(v), 4) for k, v in m.groupby("task")["cost"].sum()
                           .sort_values(ascending=False).head(8).items()}}


# ---------- 写（执行前要用户确认） ----------

def _date(v: str, field: str, allow_empty: bool = False) -> str:
    v = (v or "").strip()
    if not v and allow_empty:
        return ""
    try:
        return date.fromisoformat(v).isoformat()
    except ValueError:
        raise ToolError(t("{field} 要是 YYYY-MM-DD 格式，收到的是「{v}」", field=field, v=v)) from None


def _check_add(a: dict) -> dict:
    if not (a.get("company") or "").strip() or not (a.get("position") or "").strip():
        raise ToolError(t("公司和岗位都要有"))
    rec = {k: str(a.get(k) or "").strip() for k in ("company", "position", "city", "channel", "jd_text", "notes",
                                                     "next_step")}
    rec["status"] = a.get("status") or "已投递"
    if rec["status"] not in db.STATUSES:
        raise ToolError(t("状态只能是 {v}", v=db.STATUSES))
    rec["applied_date"] = _date(a.get("applied_date") or date.today().isoformat(), "applied_date")
    rec["contact_date"] = rec["applied_date"]
    if a.get("next_date"):
        rec["next_date"] = _date(a["next_date"], "next_date")
    if (rec["company"], rec["position"]) in db.existing_keys():
        rec["_dup"] = True
    return rec


def _check_update(a: dict) -> tuple[dict, dict]:
    r = _row(a.get("app_id"))
    ch = {}
    if a.get("status"):
        if a["status"] not in db.STATUSES:
            raise ToolError(t("状态只能是 {v}", v=db.STATUSES))
        ch["status"] = a["status"]
    if "next_step" in a:
        ch["next_step"] = str(a["next_step"] or "").strip()
    if "next_date" in a:
        ch["next_date"] = _date(a["next_date"], "next_date", allow_empty=True) or None
    if (a.get("append_note") or "").strip():
        old = (r.get("notes") or "").rstrip()
        ch["notes"] = (old + "\n" if old else "") + f"[{date.today():%m-%d}] {a['append_note'].strip()}"
    if not ch:
        raise ToolError(t("没有要改的字段"))
    return r, ch


def _check_interview(a: dict) -> tuple[dict, dict]:
    r = _row(a.get("app_id"))
    stage = STAGE_BY_NAME.get(a.get("stage") or "") or (a.get("stage") if a.get("stage") in db.STAGES else None)
    if not stage:
        raise ToolError(t("面试环节只能是 {v}", v=list(db.STAGES.values())))
    try:
        ts = datetime.strptime((a.get("scheduled_at") or "").strip()[:16], "%Y-%m-%d %H:%M")
    except ValueError:
        raise ToolError(t("scheduled_at 要是 YYYY-MM-DD HH:MM 格式")) from None
    mode = a.get("mode") or ""
    if mode and mode not in db.INTERVIEW_MODES:
        raise ToolError(t("形式只能是 {v}", v=db.INTERVIEW_MODES))
    return r, {"stage": stage, "scheduled_at": ts.strftime("%Y-%m-%d %H:%M"), "mode": mode,
               "location": str(a.get("location") or "").strip()}


def _check_iv_update(a: dict) -> tuple[dict, dict]:
    ivs = db.interviews_df()
    hit = ivs[ivs["id"] == int(a.get("interview_id") or 0)]
    if hit.empty:
        raise ToolError(t("没有 id={id} 的面试记录，先用 upcoming_interviews 或 get_application 查",
                          id=a.get("interview_id")))
    iv, ch = hit.iloc[0].to_dict(), {}
    # 用户说的是哪一轮要和这条记录对上：说「约了二面」却拿一面的记录来改时间，会把一面改掉
    said = STAGE_BY_NAME.get(a.get("stage") or "") or (a.get("stage") if a.get("stage") in db.STAGES else None)
    if not said:
        raise ToolError(t("stage 要写用户说的是哪一轮，只能是 {v}", v=list(db.STAGES.values())))
    if said != iv["stage"]:
        have = db.STAGES.get(iv["stage"], iv["stage"])
        raise ToolError(t("这条面试记录是{have}，用户说的是{said}：约到新的一轮要用 add_interview 新记一场，"
                          "不要改{have}的记录；如果用户确实是要改{have}，stage 传「{have}」", have=have, said=db.STAGES[said]))
    if a.get("scheduled_at"):
        try:
            ch["scheduled_at"] = datetime.strptime(a["scheduled_at"].strip()[:16], "%Y-%m-%d %H:%M").strftime(
                "%Y-%m-%d %H:%M")
        except ValueError:
            raise ToolError(t("scheduled_at 要是 YYYY-MM-DD HH:MM 格式")) from None
    for k, allowed in (("mode", db.INTERVIEW_MODES), ("result", db.INTERVIEW_RESULTS)):
        if a.get(k):
            if a[k] not in allowed:
                raise ToolError(t("{k} 只能是 {v}", k=k, v=allowed))
            ch[k] = a[k]
    if a.get("location"):
        ch["location"] = a["location"].strip()
    if not ch:
        raise ToolError(t("没有要改的字段"))
    return iv, ch


IV_LABEL = {"scheduled_at": "时间", "mode": "形式", "location": "地点", "result": "结果"}
LABEL = {"status": "状态", "next_step": "下一步", "next_date": "下一步日期", "notes": "备注"}


def describe(name: str, args: dict) -> list[str]:
    """写操作的确认文案（每行一条）。参数不合法时抛 ToolError"""
    if name == "add_application":
        rec = _check_add(args)
        sep = t("，")
        lines = [t("新增投递：{name}", name=f"**{rec['company']} · {rec['position']}**"),
                 t("状态 {s}，投递日期 {d}", s=t(rec["status"]), d=rec["applied_date"])
                 + "".join(f"{sep}{t(lbl)} {rec[k]}" for k, lbl in (("city", "城市"), ("channel", "渠道")) if rec.get(k))]
        if rec.get("next_step") or rec.get("next_date"):
            lines.append(t("下一步：{v}", v=f"{rec.get('next_step') or ''} {rec.get('next_date') or ''}".strip()))
        if rec.get("jd_text"):
            lines.append(t("JD 原文 {n} 字", n=len(rec["jd_text"])))
        if rec.get("_dup"):
            lines.append("⚠️ " + t("已经有一条同公司同岗位的投递"))
        return lines
    if name == "update_application":
        r, ch = _check_update(args)
        lines = [t("修改投递：{name}", name=f"**{r['company']} · {r['position']}**")]
        for k, v in ch.items():
            if k == "notes":
                lines.append(t("备注追加：{v}", v=args["append_note"].strip()))
            else:
                old, new = (_wd(r.get(k)), _wd(v)) if k == "next_date" else (_s(r.get(k)), _s(v))
                if k == "status":
                    old, new = t(old), t(new)
                lines.append(f"{t(LABEL[k])}{t('：')}{old or t('（空）')} → {new or t('（清空）')}")
        return lines
    if name == "add_interview":
        r, iv = _check_interview(args)
        sep = t("，")
        return [t("记面试：{name}", name=f"**{r['company']} · {r['position']}**"),
                f"{t(db.STAGES[iv['stage']])}{sep}{_wd(iv['scheduled_at'])}" + (f"{sep}{t(iv['mode'])}" if iv["mode"] else "")
                + (f"{sep}{iv['location']}" if iv["location"] else "")]
    if name == "update_interview":
        iv, ch = _check_iv_update(args)
        lines = [t("改面试：{name} 的{stage}", name=f"**{iv['company']} · {iv['position']}**",
                   stage=t(db.STAGES.get(iv["stage"], iv["stage"])))]
        for k, v in ch.items():
            old, new = (_wd(iv.get(k)), _wd(v)) if k == "scheduled_at" else (t(_s(iv.get(k))), t(v))
            lines.append(f"{t(IV_LABEL[k])}{t('：')}{old or t('（空）')} → {new}")
        return lines
    raise ToolError(name)


def _do_write(name: str, args: dict) -> dict:
    if name == "add_application":
        rec = {k: v for k, v in _check_add(args).items() if not k.startswith("_")}
        return {"ok": True, "新投递 id": db.add(rec)}
    if name == "update_application":
        r, ch = _check_update(args)
        db.update(int(r["id"]), ch)
        return {"ok": True, "已修改": list(ch)}
    if name == "add_interview":
        r, iv = _check_interview(args)
        iv_id = db.add_interview(int(r["id"]), iv["stage"], iv["scheduled_at"], mode=iv["mode"],
                                 location=iv["location"])
        return {"ok": True, "面试记录 id": iv_id}
    if name == "update_interview":
        iv, ch = _check_iv_update(args)
        db.update_interview(int(iv["id"]), ch)
        return {"ok": True, "已修改": list(ch)}
    raise ToolError(name)


READERS = {"search_applications": search_applications, "get_application": get_application,
           "upcoming_interviews": upcoming_interviews, "follow_ups": follow_ups, "overview": overview,
           "match_jd": match_jd, "usage_summary": usage_summary}


def execute(name: str, args: dict) -> dict:
    """执行一个工具（写操作调用前页面已经确认过）。出错返回 {error}，让模型自己看着办"""
    try:
        if name in READERS:
            return READERS[name](**args)
        if name in WRITE_TOOLS:
            return _do_write(name, args)
        if name == "open_page":
            if args.get("page") not in PAGES:
                raise ToolError(t("页面只能是 {v}", v=list(PAGES)))
            return {"ok": True, "说明": "页面上已显示入口按钮"}
        raise ToolError(t("没有这个工具：{name}", name=name))
    except ToolError as e:
        return {"error": str(e)}
    except TypeError as e:
        return {"error": t("参数不对：{e}", e=e)}
    except Exception as e:  # noqa: BLE001
        return {"error": t("执行出错：{e}", e=e)}


def summarize(name: str, result: dict) -> str:
    """工具结果的一行摘要（页面显示用）"""
    if "error" in result:
        return t("出错：{e}", e=result["error"])
    if result.get("cancelled"):
        return t("用户取消了")
    return {"search_applications": lambda r: t("{n} 条", n=r.get("总数", 0)),
            "upcoming_interviews": lambda r: t("{n} 场", n=r.get("场数", 0)),
            "follow_ups": lambda r: t("到期 {a} 条，久无进展 {b} 条", a=len(r.get("到期待办", [])), b=r.get("久无进展总数", 0)),
            "match_jd": lambda r: t("匹配度 {v}", v=r.get("匹配度")),
            "get_application": lambda r: f"{r.get('公司')} · {r.get('岗位')}",
            "usage_summary": lambda r: t("本月 ¥{v}", v=r.get("本月费用（元）", 0))}.get(name, lambda r: t("完成"))(result)


# ---------- 对话循环 ----------

def new_state() -> dict:
    return {"messages": [], "pending": [], "steps": 0}


def _api_messages(state: dict) -> list[dict]:
    wd = "一二三四五六日"[date.today().weekday()]
    system = SYSTEM.format(today=date.today().isoformat(), weekday=f"周{wd}", statuses="、".join(db.STATUSES),
                           stages="、".join(db.STAGES.values()), reply_lang="英文（English）" if is_en() else "简体中文")
    msgs = [{"role": "system", "content": system}]
    for m in state["messages"][-40:]:
        msgs.append({k: v for k, v in m.items() if not k.startswith("_")})
    while len(msgs) > 1 and msgs[1]["role"] == "tool":  # 截断后不能以工具结果开头
        msgs.pop(1)
    return msgs


def _args(call: dict) -> dict:
    try:
        a = json.loads(call["function"]["arguments"] or "{}")
        return a if isinstance(a, dict) else {}
    except ValueError:
        return {}


def pending_write(state: dict) -> dict | None:
    """排在最前面、等用户确认的写操作：{call, name, args, lines | error}"""
    if not state["pending"]:
        return None
    call = state["pending"][0]
    name = call["function"]["name"]
    if name not in WRITE_TOOLS:
        return None
    args = _args(call)
    try:
        return {"call": call, "name": name, "args": args, "lines": describe(name, args)}
    except ToolError as e:
        return {"call": call, "name": name, "args": args, "error": str(e)}


def user_says(state: dict, text: str) -> None:
    if state["pending"]:  # 还有没确认的写操作又发了新消息：当作取消
        for call in state["pending"]:
            _tool_result(state, call, {"cancelled": True, "msg": "用户没有确认，直接说了别的"})
        state["pending"] = []
    state["messages"].append({"role": "user", "content": text})
    state["steps"] = 0


def _tool_result(state: dict, call: dict, result: dict) -> None:
    name = call["function"]["name"]
    out = json.dumps(result, ensure_ascii=False, default=str)
    if len(out) > 8000:
        out = out[:8000] + "…（截断）"
    msg = {"role": "tool", "tool_call_id": call["id"], "content": out, "_name": name, "_args": _args(call),
           "_summary": summarize(name, result)}
    if name == "open_page" and "error" not in result:
        a = _args(call)
        msg["_link"] = {"page": PAGES[a["page"]], "label": a["page"], "reason": a.get("reason", "")}
    state["messages"].append(msg)


def advance(state: dict, decision: str | None = None, on_step=None) -> str:
    """往前跑：执行排队的工具、再问模型，直到模型给出回答（返回 done）或遇到要确认的写操作（返回 confirm）。
    decision：对排在最前面的写操作，用户点了 yes / no"""
    while True:
        while state["pending"]:
            call = state["pending"][0]
            name, args = call["function"]["name"], _args(call)
            if name in WRITE_TOOLS:
                if decision is None:
                    if "error" in (pw := pending_write(state) or {}):  # 参数本身就不对：不用问用户，直接把错误交给模型
                        result = {"error": pw["error"]}
                    else:
                        return "confirm"
                elif decision == "yes":
                    result = execute(name, args)
                else:
                    result = {"cancelled": True, "msg": "用户取消了这个操作"}
                decision = None
            else:
                if on_step:
                    on_step(f"{t(TOOL_LABELS.get(name, name))}…")
                result = execute(name, args)
            state["pending"].pop(0)
            _tool_result(state, call, result)
        if state["steps"] >= MAX_STEPS:
            state["messages"].append({"role": "assistant", "content": t(
                "这个问题步骤太多（超过 {n} 步），我先停在这里。可以把问题拆小一点再问我。", n=MAX_STEPS)})
            return "done"
        if on_step:
            on_step(t("思考中…"))
        msg = llm.chat_tools(_api_messages(state), TOOLS, task=TASK)
        state["steps"] += 1
        calls = [{"id": c.id, "type": "function", "function": {"name": c.function.name,
                                                               "arguments": c.function.arguments or "{}"}}
                 for c in (msg.tool_calls or [])]
        if calls:
            state["messages"].append({"role": "assistant", "content": msg.content or "", "tool_calls": calls})
            state["pending"] = list(calls)  # 复制一份：执行时会从队列里删，不能动到消息里的 tool_calls
            continue
        state["messages"].append({"role": "assistant", "content": (msg.content or "").strip() or t("（没有回答）")})
        return "done"
