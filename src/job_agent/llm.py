"""大模型调用层：云端 API（DeepSeek / 通义千问）和本地 Ollama 都走 OpenAI 兼容接口，
改 .env 里的 LLM_PROVIDER 就能切换。"""
from __future__ import annotations

import base64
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
        # 识别截图用的模型；qwen3.7-plus 本身能看图，留空就用 LLM_MODEL
        "vision_model": os.getenv("LLM_VISION_MODEL", "").strip(),
        # 面试录音转文字用的模型（只有千问 / 百炼有）；留空用 qwen3-asr-flash
        "asr_model": os.getenv("LLM_ASR_MODEL", "").strip() or ("qwen3-asr-flash" if provider == "qwen" else ""),
    }


def chat(messages: list[dict], temperature: float = 0.3, *, vision: bool = False, thinking: bool = True,
         model: str | None = None) -> str:
    """vision=True 时用 LLM_VISION_MODEL（没填就用 LLM_MODEL）；
    thinking=False 关掉千问的思考模式，简单提取任务能省不少输出 token。"""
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
    resp = client.chat.completions.create(model=model, messages=messages, temperature=temperature,
                                          extra_body=extra)
    text = resp.choices[0].message.content or ""
    # 去掉推理模型（qwen3 / deepseek-r1）输出的思考过程
    return re.sub(r"<think>.*?</think>", "", text, flags=re.S).strip()


def transcribe(audio: bytes, mime: str = "audio/mpeg") -> str:
    """一段音频（≤ 5 分钟、≤ 10 MB）转文字，用 LLM_ASR_MODEL（默认 qwen3-asr-flash）"""
    asr = settings()["asr_model"]
    if not asr:
        raise RuntimeError("录音转文字要用千问：把 LLM_PROVIDER 换成 qwen，或在 .env 里填 LLM_ASR_MODEL；也可以直接上传转写好的文字稿")
    data = f"data:{mime};base64,{base64.b64encode(audio).decode()}"
    content = [{"type": "input_audio", "input_audio": {"data": data}}]
    return chat([{"role": "user", "content": content}], temperature=0, model=asr)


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
    out = chat([{"role": "user", "content": JD_PROMPT.format(jd=jd_text[:6000])}], temperature=0, thinking=False)
    data = parse_json(out)
    return {k: str(data.get(k, "") or "") for k in ("company", "position", "city", "summary")}


JD_IMAGE_PROMPT = """这些是同一个招聘岗位的截图（可能是 BOSS直聘、猎聘、官网等页面，按顺序拼起来是完整 JD）。
只输出一个 JSON，不要其他文字：
{"company": "公司名，截图里没有就留空", "position": "岗位名称", "city": "工作城市",
 "summary": "3-5 条核心要求，每条一行，用 - 开头",
 "jd_text": "把截图里的 JD 正文按原文抄出来（薪资、经验学历要求、岗位职责、任职要求等），不要抄状态栏、按钮、推荐职位"}"""


def extract_jd_images(images: list[tuple[bytes, str]]) -> dict:
    """images: [(图片字节, MIME 类型如 image/png), ...]，返回 company/position/city/summary/jd_text"""
    content = [{"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(b).decode()}"}}
               for b, mime in images]
    content.append({"type": "text", "text": JD_IMAGE_PROMPT})
    out = chat([{"role": "user", "content": content}], temperature=0, vision=True, thinking=False)
    data = parse_json(out)
    return {k: str(data.get(k, "") or "") for k in ("company", "position", "city", "summary", "jd_text")}
