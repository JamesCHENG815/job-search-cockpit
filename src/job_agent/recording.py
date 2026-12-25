"""真实面试录音：切段转文字（ffmpeg + llm.transcribe）、分析面试表现、总结面试官的出题和追问逻辑；
学到的逻辑在下一次模拟面试时拼进面试官的 system prompt（interview.system_prompt 的 learned）。"""
from __future__ import annotations

import json
import shutil
import subprocess
import tempfile
from pathlib import Path

from . import db, interview, llm
from .i18n import t

AUDIO_TYPES = ["mp3", "m4a", "wav", "aac", "amr", "flac", "ogg", "opus", "wma", "mp4", "webm"]
TEXT_TYPES = ["txt", "md", "srt", "docx"]
SEGMENT_SECONDS = 240  # qwen3-asr-flash 一次最多 5 分钟、10 MB，切成 4 分钟一段


def has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


def split_audio(name: str, data: bytes, seconds: int = SEGMENT_SECONDS) -> list[bytes]:
    """转成 16k 单声道 mp3 并按时长切段（每段约 1 MB）"""
    if not has_ffmpeg():
        raise RuntimeError(t("没找到 ffmpeg：请先安装（winget install Gyan.FFmpeg），或直接上传转写好的文字稿"))
    with tempfile.TemporaryDirectory() as tmp:
        src = Path(tmp) / ("input." + name.rsplit(".", 1)[-1].lower())
        src.write_bytes(data)
        cmd = ["ffmpeg", "-v", "error", "-y", "-i", str(src), "-vn", "-ac", "1", "-ar", "16000", "-b:a", "32k",
               "-f", "segment", "-segment_time", str(seconds), str(Path(tmp) / "part_%03d.mp3")]
        res = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="ignore")
        if res.returncode != 0:
            raise RuntimeError(t("音频转换失败：{e}", e=res.stderr.strip()[:300]))
        return [p.read_bytes() for p in sorted(Path(tmp).glob("part_*.mp3"))]


def transcribe(name: str, data: bytes, progress=None) -> str:
    """上传的录音 → 全文。progress(i, n) 用来显示进度"""
    parts = split_audio(name, data)
    texts = []
    for i, part in enumerate(parts):
        if progress:
            progress(i, len(parts))
        texts.append(llm.transcribe(part))
    if progress:
        progress(len(parts), len(parts))
    return "\n".join(t for t in texts if t)


def read_transcript(name: str, data: bytes) -> str:
    """上传的文字稿（.txt / .md / .srt / .docx）→ 文本；.srt 去掉序号和时间轴"""
    text = interview.file_text(name, data)
    if name.lower().endswith(".srt"):
        lines = [x for x in text.splitlines() if x.strip() and not x.strip().isdigit() and "-->" not in x]
        text = "\n".join(lines)
    return text


ANALYZE_PROMPT = """下面是一场真实面试的录音转写稿（自动转写，没有区分说话人，可能有错字）。
候选人投的是：{company} · {position}（{stage}）。

## 岗位 JD（可能为空）
{jd}

## 评分维度（分数 0-10）
{dims}

## 转写稿
{transcript}

## 要做的事
1. 根据语气和内容分清哪些话是面试官说的、哪些是候选人说的，整理出面试官问的每一道题、追问，以及候选人回答的要点。
2. 总结这位面试官的面试逻辑：先问什么后问什么、关注哪些能力、怎么追问（追数字？追个人职责？追口径？）、说话风格、有没有英文环节。
3. 评价候选人在这场面试里的表现，给出可以直接改着用的回答示范。
   只依据转写稿里候选人实际说的内容；候选人没说过的数字用「[X]」占位，没提到的经历、方法（比如用了哪种检验、
   哪种模型）和结果都写成「[如果做过：…]」，不要编造。
   没考察到的维度 score 填 null。

只输出一个 JSON，不要其他文字：
{{"qa": [{{"question": "面试官的问题（尽量保留原话）", "followups": ["追问原话"], "answer": "候选人回答要点", "comment": "这题答得怎么样"}}],
  "structure": ["按顺序的面试环节，如：自我介绍、项目深挖、SQL、业务案例、反问"],
  "focus": ["面试官最看重的能力"],
  "followup_style": "追问方式",
  "tone": "说话风格，有没有英文",
  "logic": "给下一次模拟面试用的面试逻辑：用 5-10 条写清这位面试官的出题顺序、题型、追问规则和关注点，并列出原题",
  "summary": "2-3 句总体评价",
  "verdict": "推测结果：大概率通过 / 待定 / 大概率不通过",
  "dimensions": [{{"name": "维度名（和上面一致）", "score": 0-10 或 null, "reason": "理由"}}],
  "strengths": ["答得好的地方"],
  "issues": ["问题，具体到哪道题"],
  "rewrites": [{{"question": "面试题", "original": "原来的回答要点", "better": "示范回答", "why": "为什么更好"}}],
  "next_steps": ["下次面试前要准备的 2-4 件事"]}}
rewrites 给 2-3 个，挑答得最差或最关键的题。"""


def analyze(transcript: str, company: str = "", position: str = "", stage: str = "", jd: str = "",
            persona: dict | None = None) -> dict:
    persona = persona or interview.default_persona(jd, position)
    scoring = interview.clean_scoring(persona.get("scoring") or []) or interview.GENERIC_PERSONA["scoring"]
    dims = "\n".join(f"- {d['name']}（权重 {d['weight']:g}）：{d['desc']}" for d in scoring)
    prompt = ANALYZE_PROMPT.format(company=company or "（未填）", position=position or "（未填）",
                                   stage=stage or "面试", jd=(jd or "（无）")[:4000], dims=dims,
                                   transcript=transcript[:30000])
    def validate(data: dict) -> None:
        for key in ("dimensions", "qa", "strengths", "issues", "rewrites", "next_steps"):
            llm.require_list(data, key)
        for i, row in enumerate(data["dimensions"]):
            if not isinstance(row, dict):
                raise ValueError(f"dimensions[{i}] 必须是对象")

    data = llm.chat_json([{"role": "user", "content": prompt}], temperature=0.2, thinking=True,
                         task="录音复盘·分析", validator=validate)
    data["dimensions"] = interview.score_dims(data["dimensions"], scoring)
    data["total"] = interview.weighted_total(data["dimensions"])
    logic = data.get("logic") or ""
    if isinstance(logic, list):  # 模型有时把「5-10 条」返回成列表
        logic = "\n".join(str(x) if str(x).lstrip()[:1] in "-•0123456789" else f"- {x}" for x in logic)
    data["logic"] = str(logic).strip()
    return data


def logic_text(rec: dict) -> str:
    """一场录音学到的逻辑 + 原题，拼进 system prompt 用"""
    a = json.loads(rec["analysis"] or "{}")
    head = " · ".join(x for x in (rec["company"], rec["position"], rec["stage"]) if x) or "一场真实面试"
    lines = [f"### {head}", (rec["logic"] or a.get("logic") or "").strip()]
    qs = [q.get("question", "") for q in a.get("qa") or [] if q.get("question")]
    if qs:
        lines.append("原题：\n" + "\n".join(f"- {q}" for q in qs[:15]))
    return "\n".join(x for x in lines if x)


def learned_for(company: str = "", limit: int = 3) -> tuple[str, list[dict]]:
    """给模拟面试用的「从真实面试里学到的逻辑」：同公司的录音优先，其余按时间取最近的。返回 (文本, 用到的记录)"""
    recs = [r for r in db.list_real() if r["use_in_mock"] and (r["logic"] or r["analysis"])]
    key = company.strip()
    same = [r for r in recs if key and r["company"].strip() == key]
    others = [r for r in recs if r not in same]
    picked = (same + others)[:limit]
    return "\n\n".join(logic_text(r) for r in picked), picked
