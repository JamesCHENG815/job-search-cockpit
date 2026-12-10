"""大模型调用层：云端 API（DeepSeek / 通义千问）和本地 Ollama 都走 OpenAI 兼容接口，
改 .env 里的 LLM_PROVIDER 就能切换。"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from dotenv import load_dotenv
from openai import OpenAI

from . import usage
from .db import DATA_DIR, ROOT

ENV_PATH = ROOT / ".env"

PRESETS = {
    "deepseek": {"base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash"},
    "qwen": {"base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3.7-plus"},
    "ollama": {"base_url": "http://localhost:11434/v1", "model": "qwen3:8b"},
}


def settings() -> dict:
    load_dotenv(ENV_PATH, override=True)  # 每次重新读，改了 .env 不用重启
    provider = os.getenv("LLM_PROVIDER", "deepseek").strip().lower()
    preset = PRESETS.get(provider, {})
    return {
        "provider": provider,
        "base_url": os.getenv("LLM_BASE_URL", "").strip() or preset.get("base_url", ""),
        "model": os.getenv("LLM_MODEL", "").strip() or preset.get("model", ""),
        "api_key": os.getenv("LLM_API_KEY", "").strip() or ("ollama" if provider == "ollama" else ""),
        # 识别截图用的模型；qwen3.7-plus 本身能看图，留空就用 LLM_MODEL
        "vision_model": os.getenv("LLM_VISION_MODEL", "").strip(),
        # 面试录音转文字用的模型（只有千问 / 百炼有）；留空用 qwen3-asr-flash
        "asr_model": os.getenv("LLM_ASR_MODEL", "").strip() or ("qwen3-asr-flash" if provider == "qwen" else ""),
        # 向量模型（生成项目描述时检索用）；千问默认 text-embedding-v4，DeepSeek 没有向量接口，
        # ollama 要自己 pull 一个（如 bge-m3）再填。留空 = 只用关键词检索
        "embed_model": os.getenv("LLM_EMBED_MODEL", "").strip() or ("text-embedding-v4" if provider == "qwen" else ""),
    }


# ---------- 用量标签 ----------
# 每次调用记一行用量（usage.record），task 写「模块·用途」，额度监控页按它分组。
# chat() / transcribe() 直接传 task=；向量是在检索函数深处调的，用 with llm.task("…") 包住。
_task: ContextVar[str] = ContextVar("llm_task", default="")


@contextmanager
def task(label: str):
    token = _task.set(label)
    try:
        yield
    finally:
        _task.reset(token)


def chat(messages: list[dict], temperature: float = 0.3, *, vision: bool = False, thinking: bool = True,
         model: str | None = None, task: str = "", kind: str = "") -> str:
    """vision=True 时用 LLM_VISION_MODEL（没填就用 LLM_MODEL）；
    thinking=False 关掉千问的思考模式，简单提取任务能省不少输出 token。
    task：用在哪（「模块·用途」），记进用量表；不传就用外层 with llm.task(...) 的标签。"""
    s = settings()
    if not s["api_key"]:
        raise RuntimeError("没有配置 LLM_API_KEY，请在 .env 里填写（用 ollama 可以不填）")
    if not s["base_url"] or not s["model"]:
        raise RuntimeError(f"未知的 LLM_PROVIDER={s['provider']}，请在 .env 里填 LLM_BASE_URL 和 LLM_MODEL")
    model = model or s["model"]
    if vision:
        if s["vision_model"]:
            model = s["vision_model"]
        elif s["provider"] == "deepseek":
            raise RuntimeError("DeepSeek 不能识别图片：请把 LLM_PROVIDER 换成 qwen，或在 .env 里填 LLM_VISION_MODEL")
    extra = {"enable_thinking": False} if (not thinking and s["provider"] == "qwen") else None
    client = OpenAI(base_url=s["base_url"], api_key=s["api_key"], timeout=120)
    label, kind = task or _task.get(), kind or ("vision" if vision else "chat")
    t0 = time.time()
    try:
        resp = client.chat.completions.create(model=model, messages=messages, temperature=temperature,
                                              extra_body=extra)
    except Exception as e:
        usage.record(label, kind, s["provider"], model, ok=False, ms=int((time.time() - t0) * 1000), error=str(e))
        raise
    usage.record(label, kind, s["provider"], model, resp.usage, ms=int((time.time() - t0) * 1000))
    text = resp.choices[0].message.content or ""
    # 去掉推理模型（qwen3 / deepseek-r1）输出的思考过程
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def transcribe(audio: bytes, mime: str = "audio/mpeg", task: str = "录音复盘·转写") -> str:
    """一段音频（≤ 5 分钟、≤ 10 MB）转文字，用 LLM_ASR_MODEL（默认 qwen3-asr-flash）"""
    asr = settings()["asr_model"]
    if not asr:
        raise RuntimeError("录音转文字要用千问：把 LLM_PROVIDER 换成 qwen，或在 .env 里填 LLM_ASR_MODEL；也可以直接上传转写好的文字稿")
    data = f"data:{mime};base64,{base64.b64encode(audio).decode()}"
    content = [{"type": "input_audio", "input_audio": {"data": data}}]
    return chat([{"role": "user", "content": content}], temperature=0, model=asr, task=task, kind="asr")


# ---------- 向量 ----------

EMBED_DIMS = 512          # 够用，向量小、缓存也小
EMBED_BATCH = 10          # 百炼一次最多 10 条
EMBED_CACHE = Path(os.getenv("JOB_AGENT_EMBED_CACHE") or DATA_DIR / "embeddings.db")  # 测试时可指向临时文件
_embed_down_until = 0.0   # 调用失败后 5 分钟内不再试：页面每次刷新都会检索，网络不通时别每次都卡住


def _embed_cache() -> sqlite3.Connection:
    EMBED_CACHE.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(EMBED_CACHE)
    conn.execute("CREATE TABLE IF NOT EXISTS vec (key TEXT PRIMARY KEY, v BLOB)")
    return conn


def embed(texts: list[str]) -> list[list[float]]:
    """一批文本转向量（单位长度，可以直接点积算相似度）。按（模型, 维度, 文本）缓存在 data/embeddings.db，
    同一个文件第二次检索不再花钱。没配向量模型就抛 RuntimeError，调用方退回关键词检索"""
    import numpy as np
    global _embed_down_until
    s = settings()
    model = s["embed_model"]
    if not model:
        raise RuntimeError(f"{s['provider']} 没有配置向量模型（.env 里的 LLM_EMBED_MODEL）")
    if not s["api_key"]:
        raise RuntimeError("没有配置 LLM_API_KEY")
    texts = [(t or " ")[:2000] for t in texts]
    keys = [hashlib.sha1(f"{model}|{EMBED_DIMS}|{t}".encode()).hexdigest() for t in texts]
    out: dict[str, list[float]] = {}
    with _embed_cache() as conn:
        for i in range(0, len(keys), 500):
            part = keys[i:i + 500]
            rows = conn.execute(f"SELECT key, v FROM vec WHERE key IN ({','.join('?' * len(part))})", part)
            out |= {k: np.frombuffer(v, dtype=np.float32).tolist() for k, v in rows}
        todo = list(dict.fromkeys((k, t) for k, t in zip(keys, texts) if k not in out))
        if todo:
            if time.time() < _embed_down_until:
                raise RuntimeError("向量接口刚才调用失败，5 分钟内先只用关键词检索")
            client = OpenAI(base_url=s["base_url"], api_key=s["api_key"], timeout=20, max_retries=1)
            extra = {"dimensions": EMBED_DIMS} if s["provider"] == "qwen" else {}

            def run(batch):
                t0 = time.time()
                resp = client.embeddings.create(model=model, input=[t for _, t in batch], **extra)
                vecs = [(k, d.embedding) for (k, _), d in zip(batch, sorted(resp.data, key=lambda d: d.index))]
                return vecs, resp.usage, int((time.time() - t0) * 1000)

            batches = [todo[i:i + EMBED_BATCH] for i in range(0, len(todo), EMBED_BATCH)]
            label = _task.get()  # 线程池里拿不到 ContextVar，先取出来；用量也在主线程里记
            t0 = time.time()
            try:
                with ThreadPoolExecutor(max_workers=4) as pool:
                    results = list(pool.map(run, batches))
            except Exception as e:
                _embed_down_until = time.time() + 300
                usage.record(label, "embed", s["provider"], model, ok=False, ms=int((time.time() - t0) * 1000),
                             error=str(e))
                raise
            # 一次检索可能分几十批，合成一行记
            total = sum(int(getattr(u, "total_tokens", 0) or 0) for _, u, _ in results)
            usage.record(label, "embed", s["provider"], model, {"prompt_tokens": total, "total_tokens": total},
                         ms=int((time.time() - t0) * 1000))
            for res, _, _ in results:
                for k, vec in res:
                    v = np.asarray(vec, dtype=np.float32)
                    v /= (np.linalg.norm(v) or 1)
                    out[k] = v.tolist()
                    conn.execute("INSERT OR REPLACE INTO vec VALUES (?, ?)", (k, v.tobytes()))
    return [out[k] for k in keys]


def parse_json(text: str) -> dict:
    text = re.sub(r"```(?:json)?", "", text)
    m = re.search(r"\{.*\}", text, flags=re.S)
    if not m:
        raise ValueError(f"模型没有返回 JSON：{text[:200]}")
    return json.loads(m.group(0))


JD_PROMPT = """从下面的招聘 JD 里提取信息，只输出一个 JSON，不要其他文字：
{{"company": "公司名，没写就留空", "position": "岗位名称", "city": "工作城市", "summary": "3-5 条核心要求，每条一行，用 - 开头"}}

JD：
{jd}"""


def extract_jd(jd_text: str, task: str = "投递管理·识别 JD 文字") -> dict:
    out = chat([{"role": "user", "content": JD_PROMPT.format(jd=jd_text[:6000])}], temperature=0, thinking=False,
               task=task)
    data = parse_json(out)
    return {k: str(data.get(k, "") or "") for k in ("company", "position", "city", "summary")}


JD_IMAGE_PROMPT = """这些是同一个招聘岗位的截图（可能是 BOSS直聘、猎聘、官网等页面，按顺序拼起来是完整 JD）。
只输出一个 JSON，不要其他文字：
{"company": "公司名，截图里没有就留空", "position": "岗位名称", "city": "工作城市",
 "summary": "3-5 条核心要求，每条一行，用 - 开头",
 "jd_text": "把截图里的 JD 正文按原文抄出来（薪资、经验学历要求、岗位职责、任职要求等），不要抄状态栏、按钮、推荐职位"}"""


def extract_jd_images(images: list[tuple[bytes, str]], task: str = "投递管理·识别 JD 截图") -> dict:
    """images: [(图片字节, MIME 类型如 image/png), ...]，返回 company/position/city/summary/jd_text"""
    content = [{"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(b).decode()}"}}
               for b, mime in images]
    content.append({"type": "text", "text": JD_IMAGE_PROMPT})
    out = chat([{"role": "user", "content": content}], temperature=0, vision=True, thinking=False, task=task)
    data = parse_json(out)
    return {k: str(data.get(k, "") or "") for k in ("company", "position", "city", "summary", "jd_text")}
