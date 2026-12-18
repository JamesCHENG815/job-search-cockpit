"""大模型用量记录和费用估算（额度监控页用）。

llm.chat() / llm.embed() / llm.transcribe() 每调用一次接口就写一行 llm_usage：
用在哪（task）、模型、输入 / 输出 / 思考 tokens、录音秒数、成败、耗时。
向量有缓存，命中缓存不调接口，不记。记录失败不影响正常调用。

费用 = 用量 × 单价，单价存在 data/model_prices.json（页面上可改），看的时候按当前单价算，
改了单价历史费用跟着变。只是估算，以百炼 / DeepSeek 控制台的账单为准。"""
from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

import pandas as pd

from . import db, paths
from .i18n import t

def prices_path() -> Path:
    """单价和预算（每个用户自己的）；本机测试时 JOB_AGENT_PRICES 可指向临时文件"""
    return paths.user_file("model_prices.json", "JOB_AGENT_PRICES")

# 单价：元 / 百万 tokens（input / output），录音转写按秒（per_second，元 / 秒）
# qwen3.7-plus 取百炼 0~256K 档的标价；其余是估计值，请按控制台价格核对后在页面上改
DEFAULT_PRICES = {
    "qwen3.7-plus": {"input": 2.0, "output": 8.0, "per_second": 0.0},
    "qwen3-asr-flash": {"input": 0.0, "output": 0.0, "per_second": 0.00022},
    "text-embedding-v4": {"input": 0.5, "output": 0.0, "per_second": 0.0},
    "deepseek-v4-flash": {"input": 1.0, "output": 2.0, "per_second": 0.0},
}
DEFAULT_CONFIG = {"prices": DEFAULT_PRICES, "budget_month": 50.0}

# 功能模块（task 里「·」前面的部分）的图表颜色：中间色调，浅色 / 深色主题都看得清
GROUP_COLORS = {"投递管理": "#4F46E5", "生成项目描述": "#F59E0B", "JD 匹配": "#10B981",
                "模拟面试": "#EC4899", "录音复盘": "#0EA5E9", "求职助手": "#14B8A6", "模型设置": "#8B5CF6",
                "其他": "#94A3B8"}

KIND_LABELS = {"chat": "对话", "vision": "看图", "asr": "录音转写", "embed": "向量"}


def task_label(task: str) -> str:
    """「模块·用途」按当前界面语言显示（数据库里存的是中文）"""
    return "·".join(t(p) for p in str(task or "").split("·"))


def record(task: str, kind: str, provider: str, model: str, usage=None, *, ok: bool = True,
           ms: int = 0, error: str = "") -> None:
    """写一行用量。usage 是接口返回的 resp.usage（openai 对象或 dict），失败时可以不给"""
    try:
        u = usage.model_dump() if hasattr(usage, "model_dump") else dict(usage or {})
        out_d = u.get("completion_tokens_details") or {}
        in_d = u.get("prompt_tokens_details") or {}
        prompt, completion = int(u.get("prompt_tokens") or 0), int(u.get("completion_tokens") or 0)
        row = {"ts": datetime.now().isoformat(timespec="seconds"), "task": task or "其他", "kind": kind,
               "provider": provider, "model": model, "prompt_tokens": prompt, "completion_tokens": completion,
               "reasoning_tokens": int(out_d.get("reasoning_tokens") or 0),
               "cached_tokens": int(in_d.get("cached_tokens") or 0),
               "total_tokens": int(u.get("total_tokens") or prompt + completion),
               "seconds": float(u.get("seconds") or 0), "ok": int(ok), "ms": int(ms), "error": error[:300]}
        with db.connect() as conn:
            conn.execute(f"INSERT INTO llm_usage ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})",
                         list(row.values()))
    except Exception:  # noqa: BLE001  记录失败不能影响调用本身
        pass


def load(since: str = "") -> pd.DataFrame:
    """全部（或 since 之后的）用量记录，带 date / month / group 列"""
    with db.connect() as conn:
        df = pd.read_sql_query("SELECT * FROM llm_usage" + (" WHERE ts >= ?" if since else "") + " ORDER BY ts",
                               conn, params=[since] if since else None)
    ts = pd.to_datetime(df["ts"], errors="coerce")
    df["date"] = ts.dt.date
    df["month"] = ts.dt.strftime("%Y-%m")
    df["group"] = df["task"].fillna("").str.split("·").str[0].replace("", "其他")
    return df


def load_config() -> dict:
    cfg = {"prices": dict(DEFAULT_PRICES), "budget_month": DEFAULT_CONFIG["budget_month"]}
    if prices_path().exists():
        try:
            saved = json.loads(prices_path().read_text(encoding="utf-8"))
            cfg["prices"] = saved.get("prices") or cfg["prices"]
            cfg["budget_month"] = float(saved.get("budget_month", cfg["budget_month"]))
        except (ValueError, OSError):
            pass
    return cfg


def save_config(prices: dict, budget_month: float) -> None:
    prices_path().parent.mkdir(parents=True, exist_ok=True)
    prices_path().write_text(json.dumps({"prices": prices, "budget_month": budget_month}, ensure_ascii=False,
                                      indent=2), encoding="utf-8")


def add_cost(df: pd.DataFrame, prices: dict) -> pd.DataFrame:
    """加一列 cost（元）。没有单价的模型按 0 算，并在 priced 列标 False"""
    def one(r) -> float:
        p = prices.get(r["model"]) or {}
        return (r["prompt_tokens"] * float(p.get("input") or 0) + r["completion_tokens"] * float(p.get("output") or 0)
                ) / 1_000_000 + r["seconds"] * float(p.get("per_second") or 0)

    df = df.copy()
    df["cost"] = df.apply(one, axis=1) if len(df) else pd.Series(dtype=float)
    df["priced"] = df["model"].isin(prices)
    return df
