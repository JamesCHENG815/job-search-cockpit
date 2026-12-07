"""投递记录存储（SQLite，数据文件在 data/jobs.db）"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from pathlib import Path

import pandas as pd

ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "jobs.db"
RESUME_DIR = ROOT / "resumes"

STATUSES = ["待投递", "已投递", "流程中", "Offer", "未通过", "放弃"]

# 面试环节：列名 -> 显示名
STAGES = {
    "written_test": "笔试",
    "interview1": "一面",
    "interview2": "二面",
    "interview3": "三面",
    "hr_interview": "HR面",
}

TEXT_FIELDS = [
    "company", "position", "city", "channel", "applied_date", "resume_version",
    "jd_url", "jd_text", "status", "next_step", "next_date", "notes",
]
EDITABLE = set(TEXT_FIELDS) | set(STAGES)

LABELS = {
    "id": "ID",
    "company": "公司",
    "position": "岗位",
    "city": "城市",
    "channel": "渠道",
    "applied_date": "投递日期",
    "resume_version": "简历版本",
    "jd_url": "JD链接",
    "jd_text": "JD原文",
    "status": "状态",
    "next_step": "下一步",
    "next_date": "下一步日期",
    "notes": "备注",
    **STAGES,
}

_stage_cols = ",\n  ".join(f"{c} INTEGER DEFAULT 0" for c in STAGES)
SCHEMA = f"""
CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  company TEXT NOT NULL,
  position TEXT NOT NULL,
  city TEXT DEFAULT '',
  channel TEXT DEFAULT '',
  applied_date TEXT,
  resume_version TEXT DEFAULT '',
  jd_url TEXT DEFAULT '',
  jd_text TEXT DEFAULT '',
  status TEXT DEFAULT '已投递',
  {_stage_cols},
  next_step TEXT DEFAULT '',
  next_date TEXT,
  notes TEXT DEFAULT '',
  created_at TEXT,
  updated_at TEXT
)
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute(SCHEMA)
    return conn


def add(record: dict) -> int:
    data = {k: v for k, v in record.items() if k in EDITABLE}
    data["created_at"] = data["updated_at"] = _now()
    cols = ", ".join(data)
    marks = ", ".join("?" for _ in data)
    with connect() as conn:
        cur = conn.execute(f"INSERT INTO applications ({cols}) VALUES ({marks})", list(data.values()))
        return cur.lastrowid


def update(app_id: int, changes: dict) -> None:
    data = {k: v for k, v in changes.items() if k in EDITABLE}
    if not data:
        return
    data["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in data)
    with connect() as conn:
        conn.execute(f"UPDATE applications SET {sets} WHERE id = ?", [*data.values(), int(app_id)])


def delete(app_ids: list[int]) -> None:
    with connect() as conn:
        conn.executemany("DELETE FROM applications WHERE id = ?", [(int(i),) for i in app_ids])


def list_df() -> pd.DataFrame:
    with connect() as conn:
        df = pd.read_sql_query("SELECT * FROM applications ORDER BY applied_date DESC, id DESC", conn)
    for c in STAGES:
        df[c] = df[c].fillna(0).astype(bool)
    return df


def resume_versions() -> list[str]:
    """resumes/ 文件夹里的简历文件名 + 记录里用过的版本名"""
    names: set[str] = set()
    if RESUME_DIR.exists():
        names |= {p.name for p in RESUME_DIR.iterdir()
                  if p.suffix.lower() in {".pdf", ".docx", ".doc", ".md"}}
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT resume_version FROM applications WHERE resume_version != ''")
        names |= {r[0] for r in rows}
    return sorted(names)
