"""大模型调用层：云端 API（DeepSeek / 通义千问）和本地 Ollama 都走 OpenAI 兼容接口，
改 .env 里的 LLM_PROVIDER 就能切换。"""
from __future__ import annotations

import json
import os
import re

from dotenv import load_dotenv
from openai import OpenAI

from .db import ROOT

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
    }


def chat(messages: list[dict], temperature: float = 0.3) -> str:
    s = settings()
    if not s["api_key"]:
        raise RuntimeError("没有配置 LLM_API_KEY，请在 .env 里填写（用 ollama 可以不填）")
    if not s["base_url"] or not s["model"]:
        raise RuntimeError(f"未知的 LLM_PROVIDER={s['provider']}，请在 .env 里填 LLM_BASE_URL 和 LLM_MODEL")
    client = OpenAI(base_url=s["base_url"], api_key=s["api_key"], timeout=120)
    resp = client.chat.completions.create(model=s["model"], messages=messages, temperature=temperature)
    text = resp.choices[0].message.content or ""
    # 去掉推理模型（qwen3 / deepseek-r1）输出的思考过程
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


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


def extract_jd(jd_text: str) -> dict:
    out = chat([{"role": "user", "content": JD_PROMPT.format(jd=jd_text[:6000])}], temperature=0)
    data = parse_json(out)
    return {k: str(data.get(k, "") or "") for k in ("company", "position", "city", "summary")}
