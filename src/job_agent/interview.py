"""AI 模拟面试：面试逻辑 / 人设（通用的在代码里，用户自己的存在本地 data/，界面上不显示）、拼 system prompt、
多轮对话、面试结束后的评分。页面在 views/mock_*.py。"""
from __future__ import annotations

import json
import re

from . import db, llm
from .i18n import is_en, t

# 本地人设文件：和数据库放在同一个文件夹（默认 data/，测试时跟着 JOB_AGENT_DB 走），data/*.json 不进 git
def persona_path():
    """本地面试逻辑文件：和数据库放在同一个目录（多用户模式下就是各人自己的目录）"""
    return db.db_path().parent / "interview_personas.json"

END_MARK = "【面试结束】"

PERSONA_FIELDS = {
    "name": "人设名称",
    "target_role": "目标岗位",
    "company": "公司类型和业务",
    "interviewer": "面试官角色",
    "focus": "考察重点",
    "structure": "题型和轮次结构",
    "followup": "追问风格",
    "extra": "补充：真实面试题 / 面试官风格",
}
# scoring：[{"name": 维度, "weight": 权重, "desc": 看什么}]，权重加起来是 100

# ---------- 通用人设（不带具体公司名） ----------

BUILTIN_PERSONAS = [
    {
        "name": "通用 · 数据分析面试官",
        "target_role": "数据分析师",
        "company": ("公司的数据分析团队，支持业务部门做指标监控、专题分析和决策支持。"
                    "日常工作：搭建和维护指标体系、异动分析、用户 / 客户分群、实验评估、给业务方做定期复盘汇报。"),
        "interviewer": ("数据分析团队的负责人（业务面），带过多个业务方向的分析项目，"
                        "说话直接、节奏快。关心候选人能不能独立把一个业务问题拆清楚、用数据讲出能落地的结论。"),
        "focus": ("1. SQL 与数据处理：窗口函数、留存 / 复购、去重口径；Excel / BI（Tableau、Power BI）\n"
                  "2. 指标体系与异动归因：指标怎么定义、怎么拆解，数据波动怎么定位原因\n"
                  "3. A/B 实验设计：指标、样本量、分流、显著性、常见坑\n"
                  "4. 统计与建模：回归、分群（RFM、K-means）、预测；能讲清特征、验证方法和业务解释\n"
                  "5. 业务理解：结合 JD 里的业务，判断哪些数据真正影响决策\n"
                  "6. 洞察表达：把分析讲成业务方听得懂、能决策的结论（so what）"),
        "structure": ("1. 开场：面试官自我介绍，请候选人做 2 分钟自我介绍\n"
                      "2. 简历深挖：挑一个和 JD 最相关的项目，问清背景、个人职责、方法、结果数字\n"
                      "3. SQL 手写：给出表结构，现场写 SQL（窗口函数排名、N 日留存或复购率、去重口径三选一或组合）\n"
                      "4. 指标拆解与异动归因：如「核心业务指标环比下降 15%，你怎么查原因」\n"
                      "5. A/B 实验设计：结合 JD 的业务出一个实验场景，问指标、样本量、分流、显著性、常见坑\n"
                      "6. 建模思路：如预测下季度销量、或做用户 / 客户分群，讲清数据、特征、模型、验证、怎么给业务方讲\n"
                      "7. 业务案例：给一个和 JD 业务相关的开放问题，看分析框架和结论\n"
                      "8. 行为题：为什么离开上一家、为什么想来、职业规划\n"
                      "9. 请候选人反问，然后结束"),
        "followup": ("追问很具体：\n"
                     "- 回答里没有数字（样本量、提升幅度、金额、周期）就追问「具体是多少」\n"
                     "- 说「我们做了…」就追问「你本人负责哪一部分？哪些是你独立完成的？」\n"
                     "- 口径不清（去重、时间窗口、分母是谁）就追问定义\n"
                     "- 结论没有 so what 就追问「业务方听完要怎么做决定？」\n"
                     "- 每个主问题最多追问 2 次，候选人明确说不会就换下一题"),
        "extra": "",
        "scoring": [
            {"name": "SQL 与数据处理", "weight": 20, "desc": "SQL 正确性、口径意识、Excel/BI"},
            {"name": "分析框架与归因", "weight": 20, "desc": "指标拆解、异动归因、A/B 实验设计"},
            {"name": "统计与建模", "weight": 15, "desc": "回归 / 分群 / 预测的思路、验证和解释"},
            {"name": "业务理解", "weight": 20, "desc": "对 JD 所在业务的理解、能不能抓住影响决策的数据"},
            {"name": "洞察表达", "weight": 15, "desc": "结构化表达、结论先行、讲清 so what"},
            {"name": "职业动机与匹配度", "weight": 10, "desc": "离职原因、为什么来、规划是否可信"},
        ],
    },
    {
        "name": "互联网 / 电商 · 数据分析面试官",
        "target_role": "数据分析师",
        "company": "国内互联网 / 电商平台的业务数据分析团队，支持增长、用户运营、商品和营销活动。",
        "interviewer": "业务分析组的组长（业务面），关心候选人能不能独立负责一个业务线的指标和分析。",
        "focus": ("1. SQL：窗口函数、留存、复购、漏斗、去重口径\n2. 指标体系与异动归因\n3. A/B 实验设计与解读\n"
                  "4. 业务案例：增长、用户分层、活动复盘\n5. Python（pandas）与可视化、汇报"),
        "structure": ("1. 开场 + 自我介绍\n2. 简历深挖一个项目\n3. SQL 手写（留存 / 复购 / 窗口函数）\n"
                      "4. 指标拆解与异动归因（如 DAU 下降 10%）\n5. A/B 实验设计\n6. 业务案例（活动效果评估或用户分层）\n"
                      "7. 行为题（离职原因、为什么来）\n8. 反问，结束"),
        "followup": "回答没有数字、没讲清个人职责、口径不清时必须追问；每个主问题最多追问 2 次。",
        "extra": "",
        "scoring": [
            {"name": "SQL 与数据处理", "weight": 25, "desc": "正确性、口径、效率"},
            {"name": "分析框架与归因", "weight": 25, "desc": "指标拆解、异动归因、实验设计"},
            {"name": "业务理解", "weight": 25, "desc": "对增长、用户、商品业务的理解"},
            {"name": "表达与汇报", "weight": 15, "desc": "结构化、结论先行"},
            {"name": "职业动机与匹配度", "weight": 10, "desc": "离职原因、规划"},
        ],
    },
    {
        "name": "互联网 · AI 应用工程师面试官",
        "target_role": "AI 应用工程师",
        "company": "互联网公司的大模型应用团队，把大模型能力做成面向用户或内部的产品（问答助手、Agent、内容生成）。",
        "interviewer": "AI 应用组的技术负责人（业务 + 技术面），关心候选人能不能把模型能力稳定地落到产品里。",
        "focus": ("1. 大模型 API 调用、Prompt 工程、结构化输出\n2. RAG：切分、召回、重排、评测\n"
                  "3. Agent / 工具调用：规划、失败处理、成本与延迟\n4. 效果评测：评测集、指标、线上监控\n"
                  "5. 工程化：服务化、并发、缓存、成本控制"),
        "structure": ("1. 开场 + 自我介绍\n2. 简历深挖一个大模型项目\n3. Prompt 与结构化输出\n4. RAG 设计与调优\n"
                      "5. Agent / 工具调用设计\n6. 效果评测方案\n7. 系统设计小题（如做一个客服问答服务）\n"
                      "8. 行为题\n9. 反问，结束"),
        "followup": "回答停留在概念、没有具体做法和数字（召回率、延迟、成本）、没讲清自己做了哪部分时必须追问；每个主问题最多追问 2 次。",
        "extra": "",
        "scoring": [
            {"name": "大模型应用基础", "weight": 20, "desc": "API、Prompt、结构化输出"},
            {"name": "RAG 与检索", "weight": 20, "desc": "方案设计与调优"},
            {"name": "Agent 与工具调用", "weight": 15, "desc": "设计、容错"},
            {"name": "效果评测", "weight": 20, "desc": "评测集、指标、迭代闭环"},
            {"name": "工程化与落地", "weight": 15, "desc": "服务化、成本、稳定性"},
            {"name": "表达与动机", "weight": 10, "desc": "表达清晰、动机可信"},
        ],
    },
    {
        "name": "通用 · 岗位面试官",
        "target_role": "通用",
        "company": "JD 里这家公司招这个岗位的团队（业务和团队情况以 JD 为准，JD 没写的不要编）。",
        "interviewer": "这个岗位的直属上级（业务面），关心候选人能不能尽快独立把这份工作做好。",
        "focus": ("先从 JD 的岗位职责和任职要求里提炼 4-6 项最核心的能力（专业技能 / 工具 / 方法 / 业务知识），逐项考察；\n"
                  "再看：过往经历和成果是否真实、可迁移；遇到问题的分析和解决思路；沟通协作、推动事情的能力；求职动机。"),
        "structure": ("1. 开场：面试官自我介绍，请候选人做 2 分钟自我介绍\n"
                      "2. 简历深挖：挑一段和 JD 最相关的经历，问清背景、个人职责、做法、结果数字\n"
                      "3. 专业能力（一）：围绕 JD 里最重要的一项要求出题（概念、做法或现场小题）\n"
                      "4. 专业能力（二）：围绕 JD 里第二重要的要求出题\n"
                      "5. 情景题：这个岗位日常会遇到的一个典型问题，请候选人说怎么处理\n"
                      "6. 沟通协作：跨部门推动、意见冲突、资源不够时怎么办（要具体例子）\n"
                      "7. 行为题：为什么离开上一家 / 为什么想来、职业规划\n"
                      "8. 请候选人反问，然后结束"),
        "followup": ("回答没有数字、说的是「我们」没讲自己做了什么、只讲概念没讲具体做法时必须追问；"
                     "每个主问题最多追问 2 次，候选人明确说不会就换下一题。"),
        "extra": "",
        "scoring": [
            {"name": "专业能力", "weight": 30, "desc": "JD 核心要求对应的技能、工具、方法掌握程度"},
            {"name": "经历与成果", "weight": 20, "desc": "过往经历是否真实、具体、和岗位相关，有没有可量化的结果"},
            {"name": "解决问题思路", "weight": 20, "desc": "情景题里拆解问题、权衡取舍、落地的思路"},
            {"name": "沟通与协作", "weight": 15, "desc": "表达是否结构化，跨部门推动和处理分歧的能力"},
            {"name": "动机与匹配度", "weight": 15, "desc": "为什么来、规划是否可信，和岗位是否匹配"},
        ],
    },
]


# ---------- 人设读写 ----------

def load_local() -> list[dict]:
    if persona_path().exists():
        try:
            return [p for p in json.loads(persona_path().read_text("utf-8")) if p.get("name")]
        except (ValueError, OSError):
            pass
    return []


def save_local(items: list[dict]) -> None:
    persona_path().parent.mkdir(parents=True, exist_ok=True)
    persona_path().write_text(json.dumps(items, ensure_ascii=False, indent=2), "utf-8")


def all_personas() -> list[dict]:
    """本地人设在前（带 local 标记），通用人设在后；本地有同名的就覆盖通用的"""
    local = [p | {"local": True} for p in load_local()]
    names = {p["name"] for p in local}
    return local + [p | {"local": False} for p in BUILTIN_PERSONAS if p["name"] not in names]


def upsert_local(persona: dict) -> None:
    clean = {k: str(persona.get(k) or "").strip() for k in PERSONA_FIELDS}
    clean["scoring"] = clean_scoring(persona.get("scoring") or [])
    if not clean["name"]:
        raise ValueError("人设名称不能为空")
    items = [p for p in load_local() if p["name"] != clean["name"]]
    save_local([clean, *items])


def delete_local(name: str) -> None:
    save_local([p for p in load_local() if p["name"] != name])


AI_WORDS = ("AI 应用", "AI应用", "大模型", "LLM", "Agent", "RAG", "算法工程", "Prompt")


GENERIC_PERSONA = next(p for p in BUILTIN_PERSONAS if p["target_role"] == "通用")
DA_WORDS = ("数据分析", "分析师", "商业分析", "经营分析", "策略分析", "数据运营", "数据科学", "BI", "Data Analyst",
            "Business Analyst", "Analytics")


def _has(words, text: str) -> bool:
    t = (text or "").lower()
    return any(w.lower() in t for w in words)


def role_kind(jd: str = "", position: str = "") -> str:
    """岗位方向：ai / data / other。先看岗位名，岗位名没填再看 JD 开头"""
    text = position or (jd or "")[:300]
    if _has(AI_WORDS, text) and not _has(("数据分析",), position):
        return "ai"
    if _has(DA_WORDS, text):
        return "data"
    return "other"


def default_persona(jd: str = "", position: str = "") -> dict:
    """不用用户选，按岗位自动定面试逻辑：
    1. 本地保存的面试逻辑里，目标岗位名出现在这次岗位名里的（如「产品经理」）优先；
    2. AI 应用类 → 内置 AI 面试官；数据分析类 → 本地的数据分析逻辑，没有就用内置的通用数据分析；
    3. 其他岗位 → 通用岗位面试官（考点从 JD 里提炼）"""
    local = load_local()
    if position:
        own = [p for p in local if p.get("target_role") and p["target_role"] in position]
        if own:
            return own[0]
    kind = role_kind(jd, position)
    by_role = {p["target_role"]: p for p in BUILTIN_PERSONAS}
    if kind == "ai":
        return by_role["AI 应用工程师"]
    if kind == "data":
        da = [p for p in local if p.get("target_role", "数据分析师") == "数据分析师"]
        return da[0] if da else BUILTIN_PERSONAS[0]
    return GENERIC_PERSONA


def clean_scoring(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows:
        name = str(r.get("name") or "").strip()
        try:
            w = float(r.get("weight") or 0)
        except (TypeError, ValueError):
            w = 0
        if name and w > 0:
            out.append({"name": name, "weight": w, "desc": str(r.get("desc") or "").strip()})
    return out


# ---------- prompt ----------

SYSTEM_TEMPLATE = """你在扮演一位真实的面试官，正在对候选人做一场模拟面试。全程留在角色里，不要说自己是 AI。

## 你是谁
- 你代表的公司：{target}。自我介绍时只说你是这家公司的面试官（职位见下面「你的角色」），公司名只能用这一个。
- 你的角色：{interviewer}
- 本次面试的岗位：{position}

## 面试逻辑参照
下面这类公司的面试官怎么出题、怎么追问、怎么打分，你就照着做。这一节只决定面试方式，
里面提到的公司名不要说出来，也不要说自己是那家公司的面试官。
- 参照的公司类型和业务：{company}
{learned}
## 考察重点
{focus}

{structure_title}
{structure}

## 追问风格
{followup}
{extra}
## 岗位 JD
{jd}

## 候选人简历
{resume}

## 规则
1. 一次只问一个问题：每条消息里只能有一个问号，问完就停，等候选人回答。不要把几个问题打包在一起问。
   {lang_line}
2. 每条消息开头写当前环节，格式：「【环节 N/{n_steps} · 环节名】」（追问时环节号不变），然后是你要说的话。{step_hint}
3. 说话像真人面试官：简短（一般不超过 150 字），口语化；可以先用一句话简单回应候选人的回答，但不要评价对错、不要给提示、不要讲答案。
4. 问题要结合 JD 和简历里的具体内容（项目、数字、工具），不要问泛泛的题。
5. 候选人回答含糊、没有数字、没讲清自己的职责、口径不清时，一定要追问；同一个主问题最多追问 2 次，然后进入下一题。
6. SQL 题要给出清楚的表名和字段（必要时给几行样例数据），让候选人现场写。
7. {rule7}
8. 候选人说想结束、或者所有环节都问完、候选人反问也回答完后，用一两句话礼貌收尾，并在最后单独一行写「{end}」。
"""


def system_prompt(persona: dict, jd: str, resume: str, position: str = "", target_company: str = "",
                  learned: str = "") -> str:
    """target_company：候选人投递的公司（来自上传的 JD），面试官以这家公司的身份面试；
    learned：从上传的真实面试录音里学到的面试逻辑（recording.learned_for）"""
    steps = [s for s in (persona.get("structure") or "").splitlines() if s.strip()]
    extra = (persona.get("extra") or "").strip()
    return SYSTEM_TEMPLATE.format(
        target=target_company or "JD 里的这家公司（JD 没写公司名就说「我们公司」）",
        company=persona.get("company") or "（未填写）",
        interviewer=persona.get("interviewer") or "业务面面试官",
        position=position or (persona.get("target_role") if persona.get("target_role") != "通用" else "") or "（见 JD）",
        focus=persona.get("focus") or "（未填写）",
        structure="\n".join(steps) or "（未填写）",
        structure_title=("## 参考题型（真实面试录音里的流程优先；录音没问到、但 JD 要求的考点，从这里挑 2-3 个补进去）"
                         if learned else f"## 题型和轮次结构（按顺序进行，共 {len(steps) or '若干'} 个环节）"),
        n_steps="总数（开场前按真实面试的流程定好，一般 6-9 个）" if learned else (len(steps) or "若干"),
        followup=persona.get("followup") or "回答含糊时追问。",
        extra=f"\n## 补充：真实面试题 / 面试官风格（优先参考）\n{extra}\n" if extra else "",
        learned=("\n## 从真实面试录音里学到的面试逻辑（最优先）\n"
                 "这是候选人真实面试时面试官的做法。照着它的出题顺序、追问方式和关注点来面；可以直接用里面的原题，"
                 f"也可以出同类题。里面出现的公司名不要说出来。\n{learned[:6000]}\n") if learned else "",
        jd=(jd or "（没有提供 JD，按岗位方向出题）")[:6000],
        resume=(resume or "（没有提供简历，先请候选人自我介绍，再根据介绍提问）")[:6000],
        end=END_MARK,
        lang_line="全程用英文（English）说话和提问。" if is_en() else "除了英文环节，全程用中文。",
        step_hint="「【环节」和「】」照原样写，环节名用英文。" if is_en() else "",
        rule7="候选人用中文回答也没关系，你继续用英文。" if is_en() else "英文环节用英文提问，候选人用中文回答时提醒他用英文。",
    )


# 每轮都放在对话最后：离得近，模型才守规矩（只放在 system prompt 里，它常常一次问三个问题）
TURN_REMINDER = ("（面试官自检，不要输出这段：这条回复只能问一个问题、只有一个问号。"
                 "如果候选人刚才的回答没有数字、说的是「我们」没讲自己做了什么、或口径不清，必须先追问其中最关键的一点，"
                 "不能直接进入下一个环节（同一个主问题已经追问 2 次的除外）；"
                 "否则进入下一个环节。）")


def interviewer_reply(system: str, messages: list[dict], thinking: bool = False) -> str:
    """messages：[{role: assistant/user, content}]，开场时为空"""
    convo = messages or [{"role": "user", "content": "（候选人已进入面试间，请开始面试：先做自我介绍，再请候选人自我介绍）"}]
    return llm.chat([{"role": "system", "content": system}, *convo, {"role": "system", "content": TURN_REMINDER}],
                    temperature=0.7, thinking=thinking, task="模拟面试·面试官对话")


def is_finished(reply: str) -> bool:
    return END_MARK in reply


def strip_end(reply: str) -> str:
    return reply.replace(END_MARK, "").strip()


def transcript(messages: list[dict]) -> str:
    who = {"assistant": "面试官", "user": "候选人"}
    return "\n\n".join(f"{who.get(m['role'], m['role'])}：{strip_end(m['content'])}" for m in messages)


EVAL_PROMPT = """你是这场面试的面试官，现在面试结束了，请按评分维度给候选人打分并给出改进建议。

## 面试官人设
公司类型：{company}
你的角色：{interviewer}
考察重点：
{focus}

## 评分维度（分数 0-10）
{dims}

## 岗位 JD
{jd}

## 面试记录
{transcript}

## 要求
- 「面试官人设」只是面试方式的参照，评价里不要提到参照里的公司名；说到公司就用 JD 里的公司。
- 只依据面试记录里候选人实际说的内容打分；没有考察到的维度 score 填 null，理由写「本场没有考察到」。
- 理由要具体，引用候选人的原话或要点。
- 回答示范要能直接拿去用：只基于候选人原来说过的经历和事实改写，补上结构、个人职责和 so what。
  候选人没说过的数字用「[X]」占位；候选人没提到的背景、方法（比如用了哪种检验、哪种模型）、结果不能当成事实写，
  要写成「[如果做过：…]」这样的提示。
- 候选人还没来得及回答的最后一个问题，不要打分，也不要做回答示范。
- 只输出一个 JSON，不要其他文字：
{{"summary": "2-3 句总体评价",
  "dimensions": [{{"name": "维度名（和上面一致）", "score": 0-10 或 null, "reason": "理由"}}],
  "strengths": ["答得好的地方"],
  "issues": ["问题，具体到哪道题"],
  "rewrites": [{{"question": "面试题", "original": "候选人原来的回答要点", "better": "可以直接说的示范回答", "why": "为什么这样更好"}}],
  "next_steps": ["接下来要准备的 2-4 件事"],
  "verdict": "通过 / 待定 / 不通过"}}
rewrites 给 2-3 个，挑答得最差或最关键的题。"""


def evaluate(persona: dict, messages: list[dict], jd: str = "", thinking: bool = True) -> dict:
    scoring = clean_scoring(persona.get("scoring") or []) or GENERIC_PERSONA["scoring"]
    dims = "\n".join(f"- {d['name']}（权重 {d['weight']:g}）：{d['desc']}" for d in scoring)
    prompt = EVAL_PROMPT.format(company=persona.get("company", ""), interviewer=persona.get("interviewer", ""),
                                focus=persona.get("focus", ""), dims=dims, jd=(jd or "（无）")[:4000],
                                transcript=transcript(messages)[:24000])
    def validate(data: dict) -> None:
        for key in ("dimensions", "strengths", "issues", "rewrites", "next_steps"):
            llm.require_list(data, key)
        for i, row in enumerate(data["dimensions"]):
            if not isinstance(row, dict):
                raise ValueError(f"dimensions[{i}] 必须是对象")

    data = llm.chat_json([{"role": "user", "content": prompt}], temperature=0.2, thinking=thinking,
                         task="模拟面试·评分", validator=validate)
    data["dimensions"] = score_dims(data["dimensions"], scoring)
    data["total"] = weighted_total(data["dimensions"])
    return data


def score_dims(raw: list[dict], scoring: list[dict]) -> list[dict]:
    """模型返回的维度分数 → 带权重的列表；分数夹到 0-10"""
    def key(name) -> str:
        return re.sub(r"\s+", "", str(name or ""))

    weights = {key(d["name"]): d["weight"] for d in scoring}
    out = []
    for i, d in enumerate(raw):
        score = d.get("score")
        try:
            score = None if score is None else max(0.0, min(10.0, float(score)))
        except (TypeError, ValueError):
            score = None
        out.append({"name": str(d.get("name", "")), "score": score, "reason": str(d.get("reason", "")),
                    # 模型偶尔改写维度名（加减空格），对不上就按顺序取权重
                    "weight": weights.get(key(d.get("name"))) or (scoring[i]["weight"] if i < len(scoring) else 0)})
    return out


def weighted_total(dims: list[dict]) -> float | None:
    """有分数的维度按权重加权，换算成百分制；没考察到的维度不计入"""
    scored = [d for d in dims if d.get("score") is not None and d.get("weight")]
    w = sum(d["weight"] for d in scored)
    return round(sum(d["score"] * d["weight"] for d in scored) / w * 10, 1) if w else None


_STEP = re.compile(r"【环节\s*(\d+)\s*/\s*(\d+)\s*·?\s*([^】]*)】")


def step_label(reply: str) -> str:
    m = _STEP.search(reply)
    return f"{m.group(1)}/{m.group(2)} {m.group(3).strip()}" if m else ""


def display(reply: str) -> str:
    """页面上显示面试官的话：去掉结束标记；英文界面把「【环节 2/6 · Name】」换成「[Round 2/6 · Name]」"""
    text = strip_end(reply)
    if is_en():
        text = _STEP.sub(lambda m: f"**[Round {m.group(1)}/{m.group(2)}"
                         + (f" · {m.group(3).strip()}" if m.group(3).strip() else "") + "]** ", text)
    return text


def file_text(name: str, data: bytes, max_pages: int = 6) -> str:
    """上传的 JD / 简历文件转文本：.pdf（前几页）、.docx、.md / .txt"""
    import io
    import zipfile

    ext = name.lower().rsplit(".", 1)[-1]
    if ext == "pdf":
        from pypdf import PdfReader
        return "\n".join((pg.extract_text() or "") for pg in PdfReader(io.BytesIO(data)).pages[:max_pages]).strip()
    if ext == "docx":
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="ignore")
        xml = re.sub(r"</w:p>", "\n", xml)
        return re.sub(r"\n\s*\n+", "\n", re.sub(r"<[^>]+>", "", xml)).strip()
    for enc in ("utf-8", "gbk"):
        try:
            return data.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="ignore").strip()


IMAGE_TYPES = {"png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp"}


def read_jd_upload(files: list[tuple[str, bytes]], module: str = "模拟面试") -> dict:
    """上传的 JD（截图或文件）→ {company, position, jd_text}。截图用看图模型抄原文，文件先转文本再识别公司岗位"""
    images = [(b, IMAGE_TYPES[n.lower().rsplit(".", 1)[-1]]) for n, b in files
              if n.lower().rsplit(".", 1)[-1] in IMAGE_TYPES]
    texts = [file_text(n, b) for n, b in files if n.lower().rsplit(".", 1)[-1] not in IMAGE_TYPES]
    out = {"company": "", "position": "", "jd_text": ""}
    if images:
        info = llm.extract_jd_images(images, task=f"{module}·识别 JD 截图")
        out.update(company=info["company"], position=info["position"], jd_text=info["jd_text"])
    text = "\n\n".join(t for t in [out["jd_text"], *texts] if t)
    if texts:
        info = llm.extract_jd(text, task=f"{module}·识别 JD 文字")
        out.update(company=out["company"] or info["company"], position=out["position"] or info["position"])
    out["jd_text"] = text
    return out


def resume_from_library(work: list[dict], projects: list[dict], strengths: list[str] = ()) -> str:
    """把「组装简历」里存的工作经历、项目库里选的项目、核心优势拼成给面试官看的简历文本"""
    parts = []
    if strengths:
        parts.append("核心优势：\n" + "\n".join(f"- {s}" for s in strengths))
    if work:
        lines = ["工作经历："]
        for w in work:
            period = "–".join(x for x in (w.get("start_date"), w.get("end_date")) if x)
            lines.append(" · ".join(x for x in (w.get("company"), db.work_title(w), period) if x))
            lines += [f"- {b}" for b in (w.get("bullets") or "").splitlines() if b.strip()]
        parts.append("\n".join(lines))
    for p in projects:
        head = " · ".join(x for x in (p.get("name"), p.get("company") or "个人项目", p.get("role"), p.get("period")) if x)
        body = "\n".join(f"- {b}" for b in (p.get("bullets") or "").splitlines() if b.strip())
        parts.append(f"项目：{head}\n{body}")
    return "\n\n".join(parts)
