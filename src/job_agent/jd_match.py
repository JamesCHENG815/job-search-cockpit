"""JD 匹配：把 JD 拆成一条条要求，从项目库推荐最匹配的项目，算简历对 JD 的覆盖度、列出缺的关键词。

1. 拆要求：调一次模型（不开思考），每条要求带类型（技能 / 经验 / 业务 / 软技能）、必须 / 加分、关键词。
2. 本地匹配（不花钱，向量有缓存）：每条要求和每条「证据」（项目要点、工作经历要点、核心优势、技能）算匹配强度
   = 关键词命中（按同义词表扩展，留存 ↔ retention）和向量相似度（配了向量模型时）里取高的。
3. 推荐项目：贪心挑——每一步选「能让加权覆盖度涨得最多」的项目，覆盖同一批要求的项目不会重复推荐。
4. 覆盖度：每条要求按最强的证据判 有支撑 / 部分支撑 / 缺少，必须项权重 2、加分项 1，加权成百分比。
   只是参考分，不是 ATS 分数。可选让模型逐条核对一遍（会给「如果做过，可以补充…」的建议，不编经历）。
"""
from __future__ import annotations

import math
import re

from . import llm
from .i18n import t

KINDS = ("技能", "经验", "业务", "软技能")
MUST, PLUS = "必须", "加分"
WEIGHT = {MUST: 2.0, PLUS: 1.0}
OK, PART, MISS = "有支撑", "部分支撑", "缺少"
ICON = {OK: "✅", PART: "🟡", MISS: "❌"}
VALUE = {OK: 1.0, PART: 0.5, MISS: 0.0}
STRONG, WEAK_ = 0.6, 0.35      # 匹配强度阈值：≥0.6 有支撑，≥0.35 部分支撑
COS_LO, COS_HI = 0.35, 0.65    # 余弦相似度映射到 0~1 的区间（text-embedding-v4：不相关的一般 <0.35，说的是一件事的 >0.55）

# ---------- 1. 拆 JD 要求 ----------

REQ_PROMPT = """把下面的招聘 JD 拆成一条条具体要求（岗位职责和任职要求都算），合并重复的，最多 12 条。
每条：
- text：一句话，保留 JD 原来的说法
- kind：技能 / 经验 / 业务 / 软技能 之一（技能 = 工具、语言、方法；经验 = 做过某类事、年限；业务 = 行业 / 业务领域；软技能 = 沟通、推动等）
- level：必须 / 加分（JD 写「优先」「加分」「熟悉更佳」的是加分，其他是必须）
- keywords：2-5 个能在简历里直接搜到的关键词（工具名、方法名、业务名词），中英文说法都可以写

学历、年龄、工作地点、薪资这类简历内容改不了的不要列。

只输出一个 JSON，不要其他文字：
{{"requirements": [{{"text": "…", "kind": "技能", "level": "必须", "keywords": ["SQL", "Hive"]}}]}}

JD：
{jd}"""


def extract_requirements(jd: str) -> list[dict]:
    data = llm.chat_json([{"role": "user", "content": REQ_PROMPT.format(jd=jd.strip()[:6000])}], temperature=0,
                         thinking=False, task="JD 匹配·拆要求",
                         validator=lambda obj: llm.require_list(obj, "requirements"))
    reqs = []
    for x in llm.require_list(data, "requirements"):
        if not isinstance(x, dict) or not str(x.get("text") or "").strip():
            continue
        kind = next((k for k in KINDS if k in str(x.get("kind", ""))), "技能")
        level = PLUS if PLUS in str(x.get("level", "")) else MUST
        kws = [str(k).strip() for k in (x.get("keywords") or []) if str(k).strip()][:6]
        reqs.append({"id": f"R{len(reqs) + 1}", "text": str(x["text"]).strip(), "kind": kind, "level": level,
                     "keywords": kws})
    return reqs


# ---------- 2. 证据 + 本地匹配 ----------

def project_units(projects: list[dict]) -> list[dict]:
    """项目库里每个项目的每条要点是一条证据；项目名也算一条（项目名里常有业务词）"""
    units = []
    for p in projects:
        pid = p["id"]
        # 只用项目名：角色那栏常是「数据分析」这类泛词，会让每个项目都对上「数据分析」关键词
        units.append({"src": ("project", pid), "label": p["name"], "text": p["name"], "is_name": True})
        for b in (p.get("bullets") or "").splitlines():
            if b.strip():
                units.append({"src": ("project", pid), "label": p["name"], "text": b.strip()})
    return units


def other_units(works: list[dict], strengths: list[str], skills: str) -> list[dict]:
    units = []
    for w in works:
        label = t("工作经历：{v}", v=w.get("company") or "")
        units.append({"src": ("work", w.get("company")), "label": label, "text": f"{w.get('title') or ''}",
                      "is_name": True})
        for b in (w.get("bullets") or "").splitlines():
            if b.strip():
                units.append({"src": ("work", w.get("company")), "label": label, "text": b.strip()})
    for s in strengths:
        if s.strip():
            units.append({"src": ("strength", 0), "label": t("核心优势"), "text": s.strip()})
    for s in re.split(r"[、,，;；/|\n]+", skills or ""):
        if s.strip():
            units.append({"src": ("skill", 0), "label": t("专业技能"), "text": s.strip()})
    return [u for u in units if u["text"].strip()]


def _expanded_keywords(req: dict, synonyms: list[list[str]] | None) -> list[list[str]]:
    """每个关键词 → [它自己 + 同义词]，任何一个出现就算这个关键词命中"""
    out = []
    for k in req["keywords"]:
        group = [k]
        for g in synonyms or []:
            if any(k.lower() == t.lower() or (len(t) >= 2 and t.lower() in k.lower()) for t in g):
                group += [t for t in g if t not in group]
        out.append(group)
    return out


def _hit(term: str, text: str) -> bool:
    t = term.lower()
    if re.fullmatch(r"[\x00-\x7f]+", t):   # 英文按词边界，免得「r」「bi」到处命中
        return re.search(rf"(?<![a-z0-9]){re.escape(t)}(?![a-z0-9])", text) is not None
    return t in text


def match_matrix(reqs: list[dict], units: list[dict], synonyms: list[list[str]] | None = None,
                 embedder=None) -> tuple[list[list[float]], str]:
    """返回 (强度矩阵 [要求][证据]，向量状态)。强度 0~1 = max(关键词命中比例, 向量相似度映射)"""
    texts = [u["text"].lower() for u in units]
    kw = []
    for r in reqs:
        groups = _expanded_keywords(r, synonyms)
        row = []
        for txt in texts:
            if not groups:
                row.append(0.0)
                continue
            n = sum(any(_hit(x, txt) for x in g) for g in groups)
            # 命中一半以上的关键词算满（1-2 个关键词的要求命中一个就够）；只命中少数算部分支撑，
            # 免得「数据分析」这类泛词一命中就判有支撑
            row.append(min(1.0, n / math.ceil(len(groups) / 2)))
        kw.append(row)
    status = "没开"
    if embedder is not None and units and reqs:
        try:
            import numpy as np
            vecs = np.asarray(embedder([r["text"] + " " + " ".join(r["keywords"]) for r in reqs]
                                       + [u["text"] for u in units]), dtype=np.float32)
            cos = vecs[:len(reqs)] @ vecs[len(reqs):].T
            sem = np.clip((cos - COS_LO) / (COS_HI - COS_LO), 0, 1)
            status = "已开"
            return [[max(a, float(b)) for a, b in zip(kr, sr)] for kr, sr in zip(kw, sem)], status
        except Exception as e:  # noqa: BLE001
            status = t("调用失败，只用了关键词（{e}）", e=str(e)[:60])
    return kw, status


def _status(strength: float) -> str:
    return OK if strength >= STRONG else PART if strength >= WEAK_ else MISS


# ---------- 3. 推荐项目 ----------

def project_scores(reqs: list[dict], units: list[dict], matrix: list[list[float]]) -> dict[int, list[float]]:
    """每个项目对每条要求的最强匹配：{项目 id: [强度...]}"""
    out: dict[int, list[float]] = {}
    for j, u in enumerate(units):
        kind, pid = u["src"]
        if kind != "project":
            continue
        cur = out.setdefault(pid, [0.0] * len(reqs))
        for i in range(len(reqs)):
            cur[i] = max(cur[i], matrix[i][j])
    return out


def _weighted(reqs: list[dict], cov: list[float]) -> float:
    total = sum(WEIGHT[r["level"]] for r in reqs) or 1
    return sum(WEIGHT[r["level"]] * VALUE[_status(c)] for r, c in zip(reqs, cov)) / total


def recommend(reqs: list[dict], projects: list[dict], units: list[dict], matrix: list[list[float]],
              base: list[float] | None = None, k: int = 2) -> list[dict]:
    """所有项目按推荐顺序排好返回：前 k 个是贪心挑出来的（每步选让覆盖度涨得最多的），其余按单独匹配度排。
    base 是工作经历 / 核心优势已经覆盖到的强度（已经有的要求，项目再覆盖一遍不加分）。
    每项：{project, score（单独的加权匹配度）, gain（推荐时带来的提升）, covers: [要求 id], recommended}"""
    scores = project_scores(reqs, units, matrix)
    zero = [0.0] * len(reqs)
    by_id = {p["id"]: p for p in projects}

    def merged(cov_, pid):
        return [max(a, b) for a, b in zip(cov_, scores.get(pid, zero))]

    cov = list(base or zero)
    left = set(by_id)
    picked: list[tuple[int, float]] = []
    for _ in range(min(k, len(left))):
        cur = _weighted(reqs, cov)
        # 先比带来的提升，一样时比项目自己的匹配度
        best = max(left, key=lambda pid: (_weighted(reqs, merged(cov, pid)) - cur,
                                          _weighted(reqs, scores.get(pid, zero)), -pid))
        gain = _weighted(reqs, merged(cov, best)) - cur
        if gain <= 0 and picked:
            break
        cov = merged(cov, best)
        picked.append((best, gain))
        left.discard(best)
    rest = sorted(left, key=lambda pid: (-_weighted(reqs, scores.get(pid, zero)), pid))
    out = []
    for pid, gain in picked + [(pid, 0.0) for pid in rest]:
        sc = scores.get(pid, zero)
        out.append({"project": by_id[pid], "score": _weighted(reqs, sc), "gain": gain,
                    "covers": [r["id"] for r, x in zip(reqs, sc) if _status(x) != MISS],
                    "recommended": (pid, gain) in picked})
    return out


# ---------- 4. 覆盖度 ----------

def coverage(reqs: list[dict], units: list[dict], matrix: list[list[float]]) -> dict:
    """简历（选中的项目 + 工作经历 + 核心优势 + 技能）对每条要求的覆盖情况和加权覆盖度"""
    rows = []
    for i, r in enumerate(reqs):
        # 同一档（有支撑 / 部分支撑）里优先拿具体的要点当证据，而不是项目名、职位名那一行
        j = max(range(len(units)), key=lambda j: (VALUE[_status(matrix[i][j])], not units[j].get("is_name"),
                                                   matrix[i][j]), default=None)
        best = matrix[i][j] if j is not None else 0.0
        st_ = _status(best)
        rows.append(r | {"status": st_, "strength": round(best, 2),
                         "evidence": f"{units[j]['label']}{t('：')}{units[j]['text']}" if j is not None and st_ != MISS else "",
                         "suggestion": ""})
    total = sum(WEIGHT[r["level"]] for r in reqs) or 1
    score = sum(WEIGHT[r["level"]] * VALUE[r["status"]] for r in rows) / total
    return {"rows": rows, "score": score}


def missing_keywords(reqs: list[dict], units: list[dict], synonyms: list[list[str]] | None = None) -> list[str]:
    """JD 关键词里，简历哪里都搜不到（连同义词也没有）的"""
    blob = "\n".join(u["text"] for u in units).lower()
    out = []
    for r in reqs:
        for k, g in zip(r["keywords"], _expanded_keywords(r, synonyms)):
            if not any(_hit(x, blob) for x in g) and k not in out:
                out.append(k)
    return out


VERIFY_PROMPT = """你是招聘方的简历筛选助手。下面是 JD 拆出的要求和候选人简历里的内容，逐条判断每条要求简历里有没有支撑：

- 有支撑：简历里有明确对应的经历或技能
- 部分支撑：有相关的，但不完全对得上（比如工具不同、只做过一部分、程度不够）
- 缺少：简历里找不到

只看简历内容，不要因为「做这类工作一般会」就判有支撑。
evidence 写对应的是简历里哪一条（照抄几个字就行）；部分支撑 / 缺少的写 suggestion：
如果候选人可能做过但没写，提示「如果做过 …，可以补充进 …」；不要替候选人编经历和数字。

## JD 要求
{reqs}

## 简历内容
{resume}

只输出一个 JSON，不要其他文字：
{{"checks": [{{"id": "R1", "status": "有支撑 / 部分支撑 / 缺少", "evidence": "…", "suggestion": "…"}}]}}"""


# 英文界面下模型偶尔把固定词翻成英文：按英文说法再认一次（partly supported 先于 supported，not supported 算缺少）
_EN_STATUS = ((PART, ("partial", "partly")), (MISS, ("missing", "not supported", "lack", "not found")),
              (OK, ("supported", "met")))


def parse_status(s, default: str) -> str:
    s = str(s or "")
    hit = next((x for x in (PART, MISS, OK) if x in s), None)
    low = s.lower()
    return hit or next((x for x, words in _EN_STATUS if any(w in low for w in words)), default)


def verify(reqs: list[dict], units: list[dict], cov: dict, thinking: bool = False) -> dict:
    """模型逐条核对，覆盖本地判断；返回新的 coverage 结构"""
    req_text = "\n".join(f"{r['id']}（{r['level']}，{r['kind']}）：{r['text']}" for r in reqs)
    groups: dict[str, list[str]] = {}
    for u in units:
        groups.setdefault(u["label"], []).append(u["text"])
    resume = "\n".join(f"### {g}\n" + "\n".join(f"- {x}" for x in ts) for g, ts in groups.items())
    checked = llm.chat_json([{"role": "user", "content": VERIFY_PROMPT.format(reqs=req_text, resume=resume[:12000])}],
                            temperature=0, thinking=thinking, task="JD 匹配·AI 核对",
                            validator=lambda obj: llm.require_list(obj, "checks"))
    data = {str(c.get("id")): c for c in llm.require_list(checked, "checks")
            if isinstance(c, dict)}
    rows = []
    for r in cov["rows"]:
        c = data.get(r["id"])
        if c:
            st_ = parse_status(c.get("status"), r["status"])
            r = r | {"status": st_, "evidence": str(c.get("evidence") or "") if st_ != MISS else "",
                     "suggestion": str(c.get("suggestion") or "")}
        rows.append(r)
    total = sum(WEIGHT[r["level"]] for r in reqs) or 1
    return {"rows": rows, "score": sum(WEIGHT[r["level"]] * VALUE[r["status"]] for r in rows) / total,
            "verified": True}


def embedder():
    """配了向量模型就返回 llm.embed，否则 None"""
    return llm.embed if llm.settings()["embed_model"] else None

