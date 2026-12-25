"""大模型调用层：云端 API（DeepSeek / 通义千问）和本地 Ollama 都走 OpenAI 兼容接口。

模型配置存在 paths.env_path()：本机模式是项目根目录的 .env，多用户模式每人一个 model.env。
配置每次现读成 dict，不写进进程的环境变量（多用户时进程是共用的，写进去会串到别人那里）。
多用户模式下：Key 用 JOB_AGENT_SECRET 加密存；接口地址不允许指向内网 / 本机（防止借服务器访问内部服务）。"""
from __future__ import annotations

import base64
import hashlib
import ipaddress
import json
import os
import re
import socket
import sqlite3
import time
from contextlib import contextmanager
from contextvars import ContextVar
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import urlparse

from dotenv import dotenv_values
from openai import OpenAI

from . import i18n, paths, usage
from .i18n import t

OFF = "none"  # 某项能力填这个 = 不用（关掉看图 / 录音转写 / 向量）

# 预设：选了自动填地址和推荐模型。vision 留空 = 用对话模型看图；OFF = 这家不支持
PRESETS = {
    "qwen": {"label": "通义千问（阿里云百炼）", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
             "model": "qwen3.7-plus", "vision": "", "asr": "qwen3-asr-flash", "embed": "text-embedding-v4",
             "key_url": "https://bailian.console.aliyun.com/", "note": "四项能力都有，效果按它调过（推荐）"},
    "deepseek": {"label": "DeepSeek", "base_url": "https://api.deepseek.com", "model": "deepseek-v4-flash",
                 "vision": OFF, "asr": OFF, "embed": OFF, "key_url": "https://platform.deepseek.com/",
                 "note": "只有对话：不能识别截图、不能转写录音，检索只用关键词"},
    "ollama": {"label": "Ollama（本机，免费）", "base_url": "http://localhost:11434/v1", "model": "qwen3:8b",
               "vision": OFF, "asr": OFF, "embed": OFF, "key_url": "",
               "note": "数据不出本机；要先 ollama pull 模型。看图可填 qwen2.5vl 这类视觉模型，向量可填 bge-m3"},
    "custom": {"label": "其他（兼容 OpenAI 接口）", "base_url": "", "model": "", "vision": OFF, "asr": OFF,
               "embed": OFF, "key_url": "", "note": "自己填接口地址和模型名，各项能力用前先检测"},
}
ENV_KEYS = ["LLM_PROVIDER", "LLM_BASE_URL", "LLM_MODEL", "LLM_VISION_MODEL", "LLM_ASR_MODEL", "LLM_EMBED_MODEL"]


def presets() -> dict:
    """页面上能选的预设：多用户模式不给 Ollama（服务器上的 localhost 不是用户自己的电脑）"""
    return {k: v for k, v in PRESETS.items() if not (paths.MULTIUSER and k == "ollama")}


# ---------- 读写配置 ----------

_ENC = "enc:"


def _fernet():
    secret = os.getenv("JOB_AGENT_SECRET", "").strip()
    if not secret:
        raise RuntimeError(t("服务器没有配置 JOB_AGENT_SECRET，不能保存 API Key（见 DEPLOY.md）"))
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(secret.encode()).digest()))


def _encrypt(v: str) -> str:
    return _ENC + _fernet().encrypt(v.encode()).decode() if paths.MULTIUSER and v else v


def _decrypt(v: str) -> str:
    if not v.startswith(_ENC):
        return v
    try:
        return _fernet().decrypt(v[len(_ENC):].encode()).decode()
    except Exception:  # noqa: BLE001  密钥换了 / 数据坏了：当作没填，让用户重填
        return ""


def _cfg() -> dict:
    """当前用户的配置。本机模式：.env 里的值优先，没写的再看系统环境变量（和以前 load_dotenv 一样）；
    多用户模式只看自己的 model.env"""
    path = paths.env_path()
    file = {k: (v or "") for k, v in dotenv_values(path).items()} if path.exists() else {}
    base = {} if paths.MULTIUSER else {k: v for k, v in os.environ.items() if k.startswith("LLM_")}
    return {k: v.strip() for k, v in (base | file).items()}


def key_env(provider: str) -> str:
    """每家服务的 Key 分开存（LLM_API_KEY_QWEN …）：换服务时不会把上一家的 Key 发给下一家"""
    return f"LLM_API_KEY_{re.sub(r'[^A-Z0-9]', '_', provider.upper())}"


def _key(cfg: dict, provider: str, current: str) -> str:
    own = _decrypt(cfg.get(key_env(provider), ""))
    # 旧版 .env 只有一个 LLM_API_KEY：只算当时那家服务的
    return own or (cfg.get("LLM_API_KEY", "") if provider == current else "")


def saved_key(provider: str) -> str:
    cfg = _cfg()
    return _key(cfg, provider, cfg.get("LLM_PROVIDER", "deepseek").lower())


def settings() -> dict:
    """当前模型配置。每项能力单独一个模型：vision_model 留空 = 用对话模型；asr_model / embed_model 为空 = 不用"""
    cfg = _cfg()
    provider = (cfg.get("LLM_PROVIDER") or ("qwen" if paths.MULTIUSER else "deepseek")).lower()
    preset = PRESETS.get(provider, {})

    def pick(env: str, key: str) -> str:
        v = cfg.get(env, "") or preset.get(key, "")
        return "" if v.lower() == OFF else v

    vision_raw = cfg.get("LLM_VISION_MODEL", "") or preset.get("vision", "")
    return {
        "provider": provider,
        "base_url": cfg.get("LLM_BASE_URL", "") or preset.get("base_url", ""),
        "model": cfg.get("LLM_MODEL", "") or preset.get("model", ""),
        "api_key": _key(cfg, provider, provider) or ("ollama" if provider == "ollama" else ""),
        # 识别截图用的模型；留空就用对话模型（qwen3.7-plus 能看图），none = 关掉
        "vision_model": "" if vision_raw.lower() == OFF else vision_raw,
        "vision_on": vision_raw.lower() != OFF,
        # 面试录音转文字（千问 qwen3-asr-flash）；为空 = 只能传文字稿
        "asr_model": pick("LLM_ASR_MODEL", "asr"),
        # 向量模型（检索、JD 匹配用）；为空 = 只用关键词检索
        "embed_model": pick("LLM_EMBED_MODEL", "embed"),
    }


def capabilities() -> dict:
    """四项能力开没开（只看配置，不调接口；真能不能用要在模型设置页检测）"""
    s = settings()
    return {"chat": bool(s["model"]), "vision": s["vision_on"] and bool(s["vision_model"] or s["model"]),
            "asr": bool(s["asr_model"]), "embed": bool(s["embed_model"])}


def check_base_url(url: str) -> None:
    """多用户模式：接口地址必须是 https 的公网地址。不然用户可以让服务器去请求内网 / 本机的服务"""
    if not paths.MULTIUSER:
        return
    u = urlparse(url or "")
    if u.scheme != "https" or not u.hostname:
        raise RuntimeError(t("接口地址要以 https:// 开头"))
    try:
        addrs = {ai[4][0] for ai in socket.getaddrinfo(u.hostname, u.port or 443)}
    except OSError:
        raise RuntimeError(t("解析不了接口地址：{host}", host=u.hostname)) from None
    for a in addrs:
        ip = ipaddress.ip_address(a.split("%")[0])
        if not ip.is_global:
            raise RuntimeError(t("接口地址不能指向内网、本机或保留地址"))


def save_settings(values: dict, api_key: str = "") -> None:
    """把模型设置写回配置文件（只改 ENV_KEYS 和 Key 那几行，其余不动）。api_key 非空 = 存成这家服务的 Key
    （多用户模式加密存）。旧版的 LLM_API_KEY 先挪到原来那家服务名下再删掉，之后换服务不会误用"""
    from dotenv import set_key, unset_key
    path = paths.env_path()
    if values.get("LLM_BASE_URL"):
        check_base_url(values["LLM_BASE_URL"])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.touch(exist_ok=True)
    cfg = _cfg()
    old_provider = cfg.get("LLM_PROVIDER", "deepseek").lower()
    legacy = cfg.get("LLM_API_KEY", "")
    if legacy and dotenv_values(path).get("LLM_API_KEY"):
        if not cfg.get(key_env(old_provider)):
            set_key(str(path), key_env(old_provider), _encrypt(legacy), quote_mode="never")
        unset_key(str(path), "LLM_API_KEY")
    for k, v in values.items():
        if k in ENV_KEYS and v is not None:
            set_key(str(path), k, str(v).strip(), quote_mode="never")
    if api_key.strip():
        set_key(str(path), key_env(values.get("LLM_PROVIDER") or old_provider), _encrypt(api_key.strip()),
                quote_mode="never")


def _client(s: dict, **kw) -> OpenAI:
    check_base_url(s["base_url"])
    return OpenAI(base_url=s["base_url"], api_key=s["api_key"], **kw)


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


def with_lang_rule(messages: list[dict]) -> list[dict]:
    """英文界面：把 i18n.output_rule() 加在 system 消息最后（没有 system 就加在最后一条消息），让模型用英文写给人看的内容"""
    rule = i18n.output_rule()
    if not rule or not messages:
        return messages
    msgs = [dict(m) for m in messages]
    target = next((m for m in msgs if m["role"] == "system" and isinstance(m["content"], str)), msgs[-1])
    if isinstance(target["content"], str):
        target["content"] += rule
    else:
        target["content"] = [*target["content"], {"type": "text", "text": rule}]
    return msgs


def chat(messages: list[dict], temperature: float = 0.3, *, vision: bool = False, thinking: bool = True,
         model: str | None = None, task: str = "", kind: str = "", lang_rule: bool = True) -> str:
    """vision=True 时用 LLM_VISION_MODEL（没填就用 LLM_MODEL）；
    thinking=False 关掉千问的思考模式，简单提取任务能省不少输出 token。
    task：用在哪（「模块·用途」），记进用量表；不传就用外层 with llm.task(...) 的标签。
    lang_rule：英文界面时让模型用英文回答（录音转写、连接检测不加）"""
    s = settings()
    if not s["api_key"]:
        raise RuntimeError(t("没有配置 LLM_API_KEY，请在 .env 里填写（用 ollama 可以不填）"))
    if not s["base_url"] or not s["model"]:
        raise RuntimeError(t("未知的 LLM_PROVIDER={p}，请在 .env 里填 LLM_BASE_URL 和 LLM_MODEL", p=s["provider"]))
    model = model or s["model"]
    if lang_rule and kind != "asr":
        messages = with_lang_rule(messages)
    if vision:
        if not s["vision_on"]:
            raise RuntimeError(t("当前模型设置没有开「看图」，识别不了截图：去「模型设置」换成能看图的模型（如千问），"
                                 "或者直接粘贴 JD 文字"))
        if s["vision_model"]:
            model = s["vision_model"]
    extra = {"enable_thinking": False} if (not thinking and s["provider"] == "qwen") else None
    client = _client(s, timeout=120)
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


def chat_tools(messages: list[dict], tools: list[dict], *, task: str = "", thinking: bool = False,
               temperature: float = 0.2):
    """带工具调用的一轮对话（求职助手用）：返回模型的 message（content + tool_calls），由调用方执行工具再接着问"""
    s = settings()
    if not s["api_key"]:
        raise RuntimeError(t("没有配置 API Key：去「模型设置」填写"))
    messages = with_lang_rule(messages)
    extra = {"enable_thinking": thinking} if s["provider"] == "qwen" else None
    client = _client(s, timeout=120)
    label = task or _task.get()
    t0 = time.time()
    try:
        resp = client.chat.completions.create(model=s["model"], messages=messages, tools=tools,
                                              temperature=temperature, extra_body=extra)
    except Exception as e:
        usage.record(label, "chat", s["provider"], s["model"], ok=False, ms=int((time.time() - t0) * 1000),
                     error=str(e))
        raise
    usage.record(label, "chat", s["provider"], s["model"], resp.usage, ms=int((time.time() - t0) * 1000))
    return resp.choices[0].message


def transcribe(audio: bytes, mime: str = "audio/mpeg", task: str = "录音复盘·转写") -> str:
    """一段音频（≤ 5 分钟、≤ 10 MB）转文字，用 LLM_ASR_MODEL（默认 qwen3-asr-flash）"""
    asr = settings()["asr_model"]
    if not asr:
        raise RuntimeError(t("当前模型设置没有开「录音转写」：去「模型设置」换成千问（qwen3-asr-flash），"
                             "或者直接上传转写好的文字稿"))
    data = f"data:{mime};base64,{base64.b64encode(audio).decode()}"
    content = [{"type": "input_audio", "input_audio": {"data": data}}]
    return chat([{"role": "user", "content": content}], temperature=0, model=asr, task=task, kind="asr")


# ---------- 向量 ----------

EMBED_DIMS = 512          # 够用，向量小、缓存也小
EMBED_BATCH = 10          # 百炼一次最多 10 条

_embed_down_until: dict[str, float] = {}   # 按用户分开： 调用失败后 5 分钟内不再试：页面每次刷新都会检索，网络不通时别每次都卡住


def _embed_cache() -> sqlite3.Connection:
    path = paths.user_file("embeddings.db", "JOB_AGENT_EMBED_CACHE")  # 每个用户自己的缓存；本机测试可指向临时文件
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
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
        raise RuntimeError(t("{p} 没有配置向量模型（模型设置里的「向量」）", p=s["provider"]))
    if not s["api_key"]:
        raise RuntimeError(t("没有配置 LLM_API_KEY"))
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
            if time.time() < _embed_down_until.get(paths.current_user(), 0.0):
                raise RuntimeError(t("向量接口刚才调用失败，5 分钟内先只用关键词检索"))
            client = _client(s, timeout=20, max_retries=1)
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
                _embed_down_until[paths.current_user()] = time.time() + 300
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
    starts = [i for i in (text.find("{"), text.find("[")) if i >= 0]
    if not starts:
        raise ValueError(t("模型没有返回 JSON：{text}", text=text[:200]))
    start = min(starts)
    try:
        data, _ = json.JSONDecoder().raw_decode(text[start:])
    except json.JSONDecodeError as e:
        raise ValueError(t("模型返回的 JSON 格式不正确：{error}", error=str(e)[:160])) from e
    if not isinstance(data, dict):
        raise ValueError(t("模型返回的 JSON 顶层必须是对象"))
    return data


def require_list(data: dict, key: str) -> list:
    """确保模型 JSON 中的指定字段是数组，避免把字符串当成条目逐字迭代。"""
    value = data.get(key)
    if not isinstance(value, list):
        raise ValueError(t("模型返回格式不正确：{key} 必须是数组", key=key))
    return value


def chat_json(messages: list[dict], temperature: float = 0.3, *, vision: bool = False,
              thinking: bool = True, model: str | None = None, task: str = "",
              validator=None) -> dict:
    """调用模型并解析 JSON；格式或 validator 检查失败时要求模型修正一次。"""
    request = list(messages)
    last_error = None
    for attempt in range(2):
        response = chat(request, temperature, vision=vision, thinking=thinking, model=model, task=task)
        try:
            data = parse_json(response)
            if validator is not None:
                validator(data)
            return data
        except (ValueError, TypeError) as e:
            last_error = e
            if attempt == 0:
                request = [*messages, {"role": "assistant", "content": response},
                           {"role": "user", "content": ("上一个回复不是符合要求的 JSON 对象。请修正并只返回 JSON 对象，"
                                                               f"不要解释。校验错误：{str(e)[:240]}")}]
    raise ValueError(t("模型连续两次未返回有效 JSON：{error}", error=str(last_error)[:200])) from last_error


JD_PROMPT = """从下面的招聘 JD 里提取信息，只输出一个 JSON，不要其他文字：
{{"company": "公司名，没写就留空", "position": "岗位名称", "city": "工作城市", "summary": "3-5 条核心要求，每条一行，用 - 开头"}}

JD：
{jd}"""


def extract_jd(jd_text: str, task: str = "投递管理·识别 JD 文字") -> dict:
    data = chat_json([{"role": "user", "content": JD_PROMPT.format(jd=jd_text[:6000])}], temperature=0,
                     thinking=False, task=task)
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
    data = chat_json([{"role": "user", "content": content}], temperature=0, vision=True, thinking=False,
                     task=task)
    return {k: str(data.get(k, "") or "") for k in ("company", "position", "city", "summary", "jd_text")}


# ---------- 逐项检测（模型设置页用） ----------

CHECKS = {"chat": "对话", "json": "返回 JSON", "vision": "看图", "asr": "录音转写", "embed": "向量"}


def _test_image() -> bytes:
    """一张纯红色的小图：问模型是什么颜色"""
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (96, 96), (220, 30, 30)).save(buf, format="PNG")
    return buf.getvalue()


def _test_audio() -> bytes:
    """1 秒 440Hz 正弦波（wav）：只看接口通不通，转出来是空文字也算通过"""
    import io
    import math
    import struct
    import wave
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(16000)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / 16000)))
                               for i in range(16000)))
    return buf.getvalue()


def check(cap: str) -> dict:
    """检测一项能力：真的调一次接口。返回 {status: ok / warn / fail / off, msg, model, ms}"""
    global _embed_down_until
    s, caps = settings(), capabilities()
    model = {"vision": s["vision_model"] or s["model"], "asr": s["asr_model"], "embed": s["embed_model"]}.get(
        cap, s["model"])
    if cap in caps and not caps[cap]:
        return {"status": "off", "msg": t("没开"), "model": "", "ms": 0}
    t0 = time.time()
    label = f"模型设置·检测{CHECKS[cap]}"
    try:
        if cap == "chat":
            out = chat([{"role": "user", "content": "只回复四个字：连接成功"}], temperature=0, thinking=False, task=label,
                       lang_rule=False)
            res = ("ok", t("回复：{text}", text=out[:40])) if out else ("warn", t("能调用，但回复是空的"))
        elif cap == "json":
            out = chat([{"role": "user", "content": '只输出这个 JSON，不要任何其他文字：{"ok": true, "n": 3}'}],
                       temperature=0, thinking=False, task=label, lang_rule=False)
            res = (("ok", t("能按要求返回 JSON")) if parse_json(out).get("n") == 3
                   else ("warn", t("JSON 内容不对：{text}", text=out[:60])))
        elif cap == "vision":
            b64 = base64.b64encode(_test_image()).decode()
            out = chat([{"role": "user", "content": [
                {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{b64}"}},
                {"type": "text", "text": "这张图片是什么颜色？只回答一个字。"}]}],
                temperature=0, vision=True, thinking=False, task=label, lang_rule=False)
            res = (("ok", t("认出了颜色：{text}", text=out[:10])) if "红" in out
                   else ("warn", t("能调用，但没认对颜色（回复：{text}）", text=out[:30])))
        elif cap == "asr":
            transcribe(_test_audio(), "audio/wav", task=label)
            res = ("ok", t("接口可用"))
        elif cap == "embed":
            _embed_down_until.pop(paths.current_user(), None)
            v = embed([f"检测向量接口 {time.time()}"])[0]  # 带时间戳，不会命中缓存
            res = ("ok", t("{n} 维向量", n=len(v)))
        else:
            raise ValueError(cap)
    except Exception as e:  # noqa: BLE001
        res = ("fail", str(e)[:200])
    return {"status": res[0], "msg": res[1], "model": model, "ms": int((time.time() - t0) * 1000)}
