"""生成项目描述时「不超出文件范围」：检索（RAG）+ 引用来源 + 核对。

1. 检索：勾选的文件太多时，不再按文件大小截断，而是按和目标岗位 / JD / 职责说明的相关程度挑。
   先用文件路径、技能、说明做粗排（不用读文件，很快），再读排在前面的文件全文、按结构切成片段做精排
   （代码按函数、SQL 按语句、notebook 按单元格、文档按段落，projects.file_chunks）。
   打分用 BM25（中文按相邻两字切词，英文按单词），纯本地计算，不调模型、不花钱。
   查询先按同义词表扩展（留存 ↔ retention、看板 ↔ dashboard…），中英文、不同说法也能对上。
   配了向量模型（千问默认 text-embedding-v4）时，再算一遍语义相似度，和 BM25 的排名用 RRF 合并：
   同义词表没覆盖到的说法（「流失预警」对「churn prediction」）也能找到。向量有缓存，没配或调用失败就只用 BM25。
2. 引用：交给模型的每个文件都编号 [F1] [F2]…，用户的职责说明是 [N]；要求每条经历、核心优势、技能都标来源。
3. 核对：代码先查（没标来源、来源编号不存在、技能词在材料里找不到、数字在材料里找不到），
   再让模型逐条核对一遍有没有依据；没依据的默认不放进要保存的内容里。
"""
from __future__ import annotations

import math
import re
from collections import Counter
from pathlib import Path

import pandas as pd

from . import llm
from .i18n import t

NOTE_ID = "N"
OK, WEAK, BAD = "有依据", "有夸大", "没依据"
SOFT = "字面没找到"  # 代码检查用：只是提示，最后以模型核对为准
ICON = {OK: "✅", WEAK: "🟡", BAD: "❌"}

_WORD = re.compile(r"[a-z][a-z0-9+#]*|\d+(?:\.\d+)?%?")   # 点、下划线都断开：ss.ttest_ind → ss / ttest / ind
_CAMEL = re.compile(r"([a-z])([A-Z])")
_CJK = re.compile(r"[一-龥]+")


# ---------- 检索 ----------

def tokenize(text: str) -> list[str]:
    """英文 / 数字按词，中文按相邻两个字（单字的词保留单字）"""
    text = _CAMEL.sub(r"\1 \2", text or "").lower()   # cohortRetention → cohort retention
    out = [w for w in _WORD.findall(text) if len(w) >= 2]
    for run in _CJK.findall(text):
        out += [run] if len(run) == 1 else [run[i:i + 2] for i in range(len(run) - 1)]
    return out


def bm25(docs: list[list[str]], query: list[str], k1: float = 1.5, b: float = 0.75) -> list[float]:
    if not docs:
        return []
    n, avg = len(docs), (sum(map(len, docs)) / len(docs)) or 1
    df = Counter(t for d in docs for t in set(d))
    q = Counter(query)
    scores = []
    for d in docs:
        tf, dl, s = Counter(d), len(d), 0.0
        for w, qn in q.items():
            if w in tf:
                idf = math.log(1 + (n - df[w] + 0.5) / (df[w] + 0.5))
                s += idf * tf[w] * (k1 + 1) / (tf[w] + k1 * (1 - b + b * dl / avg)) * min(qn, 3)
        scores.append(s)
    return scores


def _chunks(text: str, size: int = 260) -> list[str]:
    """摘要按行拼成不超过 size 字的片段"""
    out, cur = [], ""
    for line in (text or "").splitlines():
        line = line.strip()
        if not line:
            continue
        if cur and len(cur) + len(line) > size:
            out.append(cur)
            cur = ""
        cur = f"{cur}\n{line}" if cur else line[:size * 2]
    if cur:
        out.append(cur)
    return out


_ASCII_TERM = re.compile(r"^[\x00-\x7f]+$")


def expand_query(query: str, synonyms: list[list[str]] | None, source: str | None = None) -> tuple[str, list[str]]:
    """source（默认就是 query）里出现了同义词组里的任何一个词，就把这组其他的词加进查询。
    返回 (扩展后的查询, 加进去的词)"""
    low = (source if source is not None else query or "").lower()
    added = []
    for group in synonyms or []:
        terms = [t.strip() for t in group if t and t.strip()]
        hit = any((re.search(rf"(?<![a-z0-9]){re.escape(t.lower())}(?![a-z0-9])", low) if _ASCII_TERM.match(t)
                   else t.lower() in low) for t in terms)
        if hit:
            added += [t for t in terms if t.lower() not in low and t not in added]
    return (query + "\n" + " ".join(added) if added else query), added


def _rrf(*score_lists: list[float], k: int = 10) -> list[float]:
    """几路打分按名次合并（Reciprocal Rank Fusion）：每路第 r 名得 1/(k+r)，分数 ≤ 0 的不计。
    只看名次不看分值，BM25 和余弦相似度量纲不同也能直接合并。返回归一化到 0~1 的分数。
    k 取 10 而不是常见的 60：片段多、BM25 几乎每段都有点分（路径词），k 大了「两路都排中间」的片段
    会压过「向量排第 2、关键词完全没对上」的片段，而后者正是要靠向量找回来的"""
    n = len(score_lists[0]) if score_lists else 0
    fused = [0.0] * n
    for scores in score_lists:
        order = sorted(range(n), key=lambda i: -scores[i])
        for r, i in enumerate(order, 1):
            if scores[i] > 0:
                fused[i] += 1 / (k + r)
    top = max(fused, default=0) or 1
    return [x / top for x in fused]


def _cosine(embedder, query: str, docs: list[str]) -> list[float]:
    import numpy as np
    vecs = np.asarray(embedder([query[:3000]] + docs), dtype=np.float32)
    return (vecs[1:] @ vecs[0]).tolist()


def select_materials(root: Path, files: pd.DataFrame, query: str, summarize, budget: int = 12_000,
                     max_read: int = 80, chunker=None, synonyms: list[list[str]] | None = None,
                     expand_from: str | None = None, embedder=None) -> tuple[list[dict], dict]:
    """按相关程度挑交给模型的材料。返回 (materials, 用量)；materials 每项：
    {id, path, folder, skill, note, snippets: [片段], score}，没读内容的文件 snippets 为空（只给文件名）。
    summarize(path, n) 是读文件摘要的函数（projects.summarize_file，带缓存），作为这个文件的概览片段；
    chunker(path) 读全文切片段（projects.file_chunks），不给就只用摘要。synonyms 是同义词组，用来扩展查询；
    expand_from 是只拿来找同义词的那部分（岗位、JD、职责说明），不给就用整个 query。
    固定的岗位写法说明不该参与：它什么词都提一遍，会把所有同义词组都拉进来、冲淡真正的查询。
    embedder(texts) 返回单位向量（llm.embed）；给了就和 BM25 一起排（RRF），出错就退回只用 BM25。"""
    files = files.copy().reset_index(drop=True)
    files["note"] = files["note"].fillna("").astype(str).str.strip() if "note" in files else ""
    vec_query = (expand_from if expand_from is not None else query).strip() or query
    query, expanded = expand_query(query, synonyms, expand_from)
    q = tokenize(query)
    vector = "没开" if embedder is None else "已开"

    # 粗排：路径 + 技能 + 用户说明，不读文件
    meta_docs = [tokenize(f"{r.path.replace('/', ' ')} {r.skill} {r.note}") for r in files.itertuples()]
    s = bm25(meta_docs, q)
    top = max(s, default=0) or 1
    s = [x / top for x in s]
    if embedder is not None and files["readable"].sum() > max_read:
        # 文件多到读不完时，粗排也用上向量（只有路径和说明，很短；有缓存）
        try:
            s = _rrf(s, _cosine(embedder, vec_query,
                                [f"{r.path} {r.skill} {r.note}" for r in files.itertuples()]))
        except Exception as e:  # noqa: BLE001
            embedder, vector = None, t("调用失败，只用了关键词（{e}）", e=str(e)[:60])
    files["score"] = s
    # 用户写了说明的最优先，其次相关度，再其次能读内容、文件大一点的
    files["rank"] = (files["note"] != "").astype(int) * 2 + files["score"] + files["readable"].astype(int) * 0.15 \
        + files["size_kb"].clip(lower=0).map(lambda v: math.log1p(v) / 100)
    files = files.sort_values("rank", ascending=False).reset_index(drop=True)

    # 精排：读排在前面的文件内容，切片段，按相关度挑
    per_file = 600 if len(files) <= 20 else 400
    pool = []
    read = 0
    for i, r in files.iterrows():
        if read >= max_read:
            break
        if not r["readable"]:
            continue
        read += 1
        body = summarize(root / r["path"], 300 if chunker else per_file)   # 概览：导入、函数名、表头…
        for c in _chunks(body):
            pool.append((i, c))
        for c in chunker(root / r["path"]) if chunker else []:           # 全文片段
            pool.append((i, c))
    chunk_scores = bm25([tokenize(f"{files.at[i, 'path']} {c}") for i, c in pool], q)
    top_c = max(chunk_scores, default=0) or 1
    chunk_scores = [x / top_c for x in chunk_scores]
    if embedder is not None and pool:
        try:
            # 向量只看片段本身：带上路径的话同一个文件的片段都很像，无关的函数也会跟着排上来（BM25 那路带路径）
            chunk_scores = _rrf(chunk_scores, _cosine(embedder, vec_query, [c for _, c in pool]))
        except Exception as e:  # noqa: BLE001
            vector = t("调用失败，只用了关键词（{e}）", e=str(e)[:60])
    ranked = sorted(zip(chunk_scores, pool), key=lambda x: -(x[0] + files.at[x[1][0], "rank"] * 0.5))

    picked: dict[int, list[str]] = {}
    used = 0
    for _, (i, c) in ranked:
        if used > budget * 0.7:
            break
        if len(picked.get(i, [])) >= 3:   # 一个文件最多 3 段，留位置给别的文件
            continue
        picked.setdefault(i, []).append(c)
        used += len(c) + 20

    # 编号：读了内容的排前面，剩下的只列文件名，直到篇幅用完
    order = sorted(picked, key=lambda i: files.at[i, "rank"], reverse=True) + \
        [i for i in range(len(files)) if i not in picked]
    materials = []
    for i in order:
        r = files.loc[i]
        head_len = len(r["path"]) + len(r["note"]) + 16
        if i not in picked and used + head_len > budget:
            continue
        used += head_len if i not in picked else 0
        materials.append({"id": f"F{len(materials) + 1}", "path": r["path"], "folder": r["folder"],
                          "skill": r["skill"] or r["ext"], "note": r["note"], "snippets": picked.get(i, []),
                          "score": round(float(r["score"]), 3)})
    usage = {"files": len(files), "summarized": len(picked), "read": read, "listed": len(materials),
             "omitted": len(files) - len(materials), "chunks": len(pool), "expanded": expanded,
             "vector": vector}
    return materials, usage


def materials_text(materials: list[dict]) -> str:
    """给模型看的材料：按子文件夹分组，每个文件带编号"""
    groups: dict[str, list[str]] = {}
    for m in materials:
        line = f"- [{m['id']}] {m['path']}（{m['skill']}）" + (f" 说明：{m['note']}" if m["note"] else "")
        for sn in m["snippets"]:
            line += "\n  " + sn.replace("\n", "\n  ")
        groups.setdefault(m["folder"], []).append(line)
    return "\n".join(f"### {g}\n" + "\n".join(ls) for g, ls in groups.items())


# ---------- 核对 ----------

def _src_ids(x) -> list[str]:
    if isinstance(x, str):
        x = re.findall(r"F\d+|N", x)
    return [str(s).strip().strip("[]") for s in (x or []) if str(s).strip()]


def claims(result: dict) -> list[dict]:
    """把生成结果拆成一条条要核对的内容：{key, kind, text, src}"""
    out = []
    for i, p in enumerate(result.get("projects") or []):
        for j, (x, s) in enumerate(zip(p["bullets"], p.get("bullet_src") or [[]] * len(p["bullets"]))):
            out.append({"key": f"P{i + 1}-{j + 1}", "kind": "经历", "text": x, "src": s})
    for j, (x, s) in enumerate(zip(result.get("strengths") or [], result.get("strength_src") or [])):
        out.append({"key": f"S{j + 1}", "kind": "核心优势", "text": x, "src": s})
    for j, (x, s) in enumerate(zip(result.get("skills") or [], result.get("skill_src") or [])):
        out.append({"key": f"K{j + 1}", "kind": "技能", "text": x, "src": s})
    return out


def _material_blob(materials: dict[str, dict], ids: list[str], notes: str) -> str:
    parts = []
    for i in ids:
        if i == NOTE_ID:
            parts.append(notes)
        elif i in materials:
            m = materials[i]
            parts.append(" ".join([m["path"], m["skill"], m["note"], *m["snippets"]]))
    return "\n".join(parts).lower()


# 占位：中文「[待补充：…]」「[X]」「[如果做过：…]」，英文界面下是「[TBD: …]」「[If you did: …]」
_PLACEHOLDER = re.compile(r"\[(?:待补充|X|如果做过|(?i:tbd|if you))[^\]]*\]|［[^］]*］")
_NUM = re.compile(r"\d+(?:\.\d+)?%?")
_LABEL = re.compile(r"^[^\s：:\[\]［］]{1,12}[：:]\s*")   # 「背景：」「Background:」


def only_placeholder(text: str) -> bool:
    """「价值：[待补充：……]」这种只有前缀和占位、没写任何事实的，不用核对"""
    rest = _PLACEHOLDER.sub("", _LABEL.sub("", text.strip(), count=1))
    return bool(_PLACEHOLDER.search(text)) and not re.sub(r"[\s，。；、,.;]", "", rest)


def code_check(c: dict, materials: dict[str, dict], notes: str) -> tuple[str, str]:
    """不调模型的检查。返回 (状态, 原因)，状态为空表示没发现问题"""
    ids = c["src"]
    if only_placeholder(c["text"]):
        return "", ""
    if not ids:
        return BAD, t("没标来源")
    bad = [i for i in ids if i != NOTE_ID and i not in materials]
    if bad:
        return BAD, t("来源 {ids} 不在交给 AI 的材料里", ids=t("、").join(bad))
    blob = _material_blob(materials, ids, notes)
    everything = _material_blob(materials, list(materials) + [NOTE_ID], notes)
    if c["kind"] == "技能":
        words = [w for w in re.split(r"[\s/、,，()（）]+", c["text"].lower()) if len(w) >= 2]
        if words and not any(w in everything for w in words):
            # 只是字面没找到（可能材料里是中文说法，如「A/B 实验」对「A/B Testing」），交给模型判断
            return SOFT, t("这个技能词在材料里字面找不到")
    text = _PLACEHOLDER.sub("", c["text"])
    nums = [n for n in _NUM.findall(text) if not re.fullmatch(r"(19|20)\d\d", n) and n not in {"1", "2", "3"}]
    missing = [n for n in nums if n.rstrip("%") not in everything]
    if missing:
        return WEAK, t("数字 {nums} 在材料里找不到，确认是真实的", nums=t("、").join(missing))
    return "", ""


VERIFY_PROMPT = """你是严格的简历事实核对员。下面是候选人的材料（文件编号、路径、内容片段，以及候选人自己写的职责说明 [N]），
和 AI 根据材料写出的简历内容。逐条判断每条内容有没有材料支撑：

- 有依据：材料里能直接看出做过这件事、用过这个工具（文件名或内容里出现、或职责说明里写了）。职责说明是候选人自己确认的事实，标了 N 且职责说明里写了这件事就算有依据，不要求文件里再有证据
- 有夸大：做过类似的事，但写得比材料大（比如材料只是参与、写成了主导；材料没有结果、写出了结果；用了材料里没有的工具名）
- 没依据：材料里找不到

经历开头的「背景：」「方案：」「价值：」（英文是 Background: / Approach: / Impact:）这类前缀只是格式，不用核对；「价值」写出的结果、效果必须在材料里能看到，材料里没有结果却写了结果（包括「显著提升」这类没数字的说法）算有夸大。「[待补充：…]」「[TBD: …]」是留给候选人填的占位，不算内容。
只看材料，不要因为「这个岗位通常会做」就判有依据。给「有夸大 / 没依据」的写一句原因，并给出只用材料事实的改写（没法改就留空）。

## 候选人的职责说明 [N]
{notes}

## 材料
{materials}

## 要核对的内容
{claims}

只输出一个 JSON，不要其他文字：
{{"checks": [{{"key": "编号", "verdict": "有依据 / 有夸大 / 没依据", "reason": "一句话原因", "fix": "改写建议，可空"}}]}}"""


# 英文界面下模型偶尔把固定词也翻成英文：按英文说法再认一次（先认「没依据」，unsupported 里也含 supported）
_EN_VERDICT = ((BAD, ("unsupported", "not supported", "no evidence", "no basis")),
               (WEAK, ("overstat", "exaggerat", "inflat")), (OK, ("supported",)))


def parse_verdict(s) -> str:
    s = str(s or "")
    hit = next((x for x in (OK, WEAK, BAD) if x in s), None)
    low = s.lower()
    return hit or next((x for x, words in _EN_VERDICT if any(w in low for w in words)), OK)


def verify(result: dict, materials: list[dict], notes: str, thinking: bool = False) -> dict[str, dict]:
    """代码检查 + 模型逐条核对。返回 {key: {status, reason, fix, src}}，status 取两者里更差的"""
    mats = {m["id"]: m for m in materials}
    cs = claims(result)
    checks = {}
    for c in cs:
        st_, why = code_check(c, mats, notes)
        # SOFT：先记成有夸大，模型核对时由模型的判断决定（模型说有依据就算有依据）
        checks[c["key"]] = {"status": WEAK if st_ == SOFT else st_ or OK, "reason": why, "fix": "", "src": c["src"],
                            "kind": c["kind"], "text": c["text"], "soft": st_ == SOFT}
    todo = [c for c in cs if checks[c["key"]]["status"] != BAD and not only_placeholder(c["text"])]
    if todo:
        listing = "\n".join(f"{c['key']}（{c['kind']}，标的来源：{'、'.join(c['src'])}）：{c['text']}" for c in todo)
        data = llm.chat_json([{"role": "user", "content": VERIFY_PROMPT.format(
            notes=notes.strip() or "（没写）", materials=materials_text(materials), claims=listing)}],
            temperature=0, thinking=thinking, task="生成项目描述·逐条核对",
            validator=lambda obj: llm.require_list(obj, "checks"))["checks"]
        rank = {OK: 0, WEAK: 1, BAD: 2}
        for v in data if isinstance(data, list) else []:
            if not isinstance(v, dict) or v.get("key") not in checks:
                continue
            verdict = parse_verdict(v.get("verdict"))
            ck = checks[v["key"]]
            if ck.pop("soft", False):
                ck.update(status=verdict, reason=str(v.get("reason") or "") if verdict != OK else "",
                          fix=str(v.get("fix") or ""))
            elif rank[verdict] >= rank[ck["status"]]:
                reason = str(v.get("reason") or "")
                ck.update(status=verdict, reason="；".join(x for x in (ck["reason"], reason) if x) if verdict != OK
                          else ck["reason"], fix=str(v.get("fix") or ""))
    return checks
