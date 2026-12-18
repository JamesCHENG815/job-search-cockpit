"""投递记录存储（SQLite，数据文件在 data/jobs.db；测试时可用环境变量 JOB_AGENT_DB 指向别的文件）"""
from __future__ import annotations

import os
import sqlite3
from datetime import date, datetime
from pathlib import Path

import pandas as pd

from . import paths

ROOT = paths.ROOT


def db_path() -> Path:
    """当前用户的数据库（本机模式 data/jobs.db，测试时 JOB_AGENT_DB 可指到别处；多用户模式每人一个）"""
    return paths.user_file("jobs.db", "JOB_AGENT_DB")


def resume_dir() -> Path:
    return paths.resume_dir()

STATUSES = ["待投递", "已投递", "流程中", "Offer", "未通过", "放弃"]

# 面试环节：列名 -> 显示名（顺序 = 流程先后，用来算"当前进度"）
STAGES = {
    "phone_screen": "电话面",  # HR / 猎头的电话沟通，不算进面（进面率、漏斗、约到面试都不计）
    "written_test": "笔试",
    "interview1": "业务一面",
    "interview2": "业务二面",
    "interview3": "三面/终面",  # 漏斗里并进业务二面
    "hr_interview": "HR面",
}

TEXT_FIELDS = [
    "company", "position", "city", "channel", "contact_date", "applied_date", "resume_version",
    "jd_url", "jd_text", "status", "next_step", "next_date", "notes",
]
EDITABLE = set(TEXT_FIELDS) | set(STAGES)

LABELS = {
    "id": "ID",
    "company": "公司",
    "position": "岗位",
    "city": "城市",
    "channel": "渠道",
    "contact_date": "沟通日期",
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
  contact_date TEXT,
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
);
CREATE TABLE IF NOT EXISTS interviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER NOT NULL REFERENCES applications(id) ON DELETE CASCADE,
  stage TEXT NOT NULL,          -- STAGES 的键
  scheduled_at TEXT,            -- 面试时间 'YYYY-MM-DD HH:MM'
  booked_date TEXT,             -- 约到面试的日期，用来统计"每日约面"
  mode TEXT DEFAULT '',         -- 线上 / 线下 / 电话
  location TEXT DEFAULT '',     -- 地址或会议链接
  result TEXT DEFAULT '待面试',
  notes TEXT DEFAULT '',
  created_at TEXT
);
CREATE TABLE IF NOT EXISTS projects (   -- 项目库：「项目 → 简历」生成后逐条保存
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL,
  company TEXT DEFAULT '',      -- 空 = 个人项目
  role TEXT DEFAULT '',         -- 在项目里的角色
  period TEXT DEFAULT '',
  target_role TEXT NOT NULL,    -- 目标岗位：数据分析师 / AI 应用工程师
  bullets TEXT DEFAULT '',      -- 要点，一行一条
  sources TEXT DEFAULT '',      -- 每条要点的出处，JSON：要点原文 → [文件路径 / 职责说明]
  created_at TEXT,
  updated_at TEXT,
  UNIQUE (name, target_role)
);
CREATE TABLE IF NOT EXISTS strengths (  -- 核心优势：每个目标岗位一条，最近一次保存的覆盖旧的
  target_role TEXT PRIMARY KEY,
  items TEXT DEFAULT '',        -- 一行一条
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS profile (    -- 简历个人信息：键值对（PROFILE_FIELDS）
  key TEXT PRIMARY KEY,
  value TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS education (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  school TEXT NOT NULL,
  degree TEXT DEFAULT '',       -- 学历：本科 / 硕士 …
  major TEXT DEFAULT '',
  start_date TEXT DEFAULT '',   -- 如 2019.09
  end_date TEXT DEFAULT '',
  note TEXT DEFAULT '',         -- 可选的一行说明：GPA、主修课程、奖项
  sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS work_experience (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  company TEXT NOT NULL,
  title TEXT DEFAULT '',        -- 职位
  job_type TEXT DEFAULT '全职',  -- 全职 / 兼职 / 实习
  start_date TEXT DEFAULT '',
  end_date TEXT DEFAULT '',
  bullets TEXT DEFAULT '',      -- 要点，一行一条
  sort INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS mock_interviews (  -- AI 模拟面试记录
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,  -- 关联的投递，可空
  company TEXT DEFAULT '',
  position TEXT DEFAULT '',
  persona_name TEXT DEFAULT '',
  persona TEXT DEFAULT '',      -- 当时用的面试官人设（JSON）
  jd_text TEXT DEFAULT '',
  resume_text TEXT DEFAULT '',
  messages TEXT DEFAULT '[]',   -- 对话全文（JSON 列表，每条有 role、content；不含 system prompt）
  result TEXT DEFAULT '',       -- 评分结果（JSON）
  score REAL,                   -- 加权总分（0-100）
  status TEXT DEFAULT '进行中', -- 进行中 / 已结束
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS real_interviews (  -- 上传的真实面试录音：转写、分析，学到的面试逻辑给模拟面试用
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  app_id INTEGER REFERENCES applications(id) ON DELETE SET NULL,
  company TEXT DEFAULT '',
  position TEXT DEFAULT '',
  stage TEXT DEFAULT '',        -- 一面 / 二面 …
  filename TEXT DEFAULT '',
  transcript TEXT DEFAULT '',   -- 转写全文
  analysis TEXT DEFAULT '',     -- 分析结果（JSON）
  logic TEXT DEFAULT '',        -- 学到的面试逻辑（可以手改），模拟面试时拼进 system prompt
  use_in_mock INTEGER DEFAULT 1,
  created_at TEXT,
  updated_at TEXT
);
CREATE TABLE IF NOT EXISTS llm_usage (  -- 每次调用大模型的用量（usage.record 写入），额度监控页用
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT,                       -- 调用时间
  task TEXT DEFAULT '',          -- 用在哪：「模块·用途」，如「模拟面试·评分」
  kind TEXT DEFAULT 'chat',      -- chat / vision / asr / embed
  provider TEXT DEFAULT '',
  model TEXT DEFAULT '',
  prompt_tokens INTEGER DEFAULT 0,
  completion_tokens INTEGER DEFAULT 0,
  reasoning_tokens INTEGER DEFAULT 0,   -- 输出里的思考部分（接口返回了才有）
  cached_tokens INTEGER DEFAULT 0,
  total_tokens INTEGER DEFAULT 0,
  seconds REAL DEFAULT 0,        -- 录音转写按音频秒数计费
  ok INTEGER DEFAULT 1,
  ms INTEGER DEFAULT 0,          -- 耗时
  error TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_llm_usage_ts ON llm_usage(ts);
CREATE TABLE IF NOT EXISTS prefs (      -- 界面偏好：键值对，如 ui_lang（界面语言）
  key TEXT PRIMARY KEY,
  value TEXT DEFAULT ''
);
"""

# 旧库里没有的列：(表, 列, 类型)
MIGRATIONS = [("applications", "contact_date", "TEXT"),
              ("applications", "phone_screen", "INTEGER DEFAULT 0"),
              ("work_experience", "job_type", "TEXT DEFAULT '全职'"),
              ("projects", "sources", "TEXT DEFAULT ''")]
# 早期版本建表时用的列名 → 现在的列名（connect() 里自动 RENAME，已有数据不丢）
RENAMES = [("education", "start", "start_date"), ("education", "end", "end_date"),
           ("work_experience", "start", "start_date"), ("work_experience", "end", "end_date")]
# 不算「约到面试」的环节
NOT_INTERVIEW = {"phone_screen"}

INTERVIEW_RESULTS = ["待面试", "已面待结果", "通过", "未通过", "取消"]
INTERVIEW_MODES = ["线上", "线下", "电话"]
INTERVIEW_FIELDS = {"stage", "scheduled_at", "booked_date", "mode", "location", "result", "notes"}


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def connect() -> sqlite3.Connection:
    path = db_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    for table, old, new in RENAMES:
        cols = {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}
        if old in cols and new not in cols:
            conn.execute(f'ALTER TABLE {table} RENAME COLUMN "{old}" TO {new}')
    for table, col, typ in MIGRATIONS:
        if col not in {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {typ}")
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


def existing_keys() -> set[tuple[str, str]]:
    """已有记录的 (公司, 岗位)，导入时用来去重"""
    with connect() as conn:
        return {(r[0].strip(), r[1].strip()) for r in conn.execute("SELECT company, position FROM applications")}


# ---------- 面试安排 ----------

def add_interview(app_id: int, stage: str, scheduled_at: str | None, booked_date: str | None = None,
                  mode: str = "", location: str = "", notes: str = "") -> int:
    """记一场约到的面试，同时把投递记录里对应环节勾上、状态改成流程中"""
    if stage not in STAGES:
        raise ValueError(f"未知的面试环节：{stage}")
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO interviews (app_id, stage, scheduled_at, booked_date, mode, location, notes, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (int(app_id), stage, scheduled_at, booked_date or date.today().isoformat(), mode, location, notes,
             _now()))
        conn.execute(f"UPDATE applications SET {stage} = 1, updated_at = ?,"
                     " status = CASE WHEN status IN ('待投递', '已投递') THEN '流程中' ELSE status END"
                     " WHERE id = ?", (_now(), int(app_id)))
        return cur.lastrowid


def bulk_add_interviews(rows: list[dict]) -> int:
    """批量补录面试记录（从投递列表的勾选推出来的）：只往 interviews 里加，不改投递记录。
    rows 每条要有 app_id、stage，可选 scheduled_at / booked_date / result / mode / notes。返回加了几条"""
    data = [(int(r["app_id"]), r["stage"], r.get("scheduled_at"), r.get("booked_date"), r.get("mode") or "",
             r.get("result") or "待面试", r.get("notes") or "", _now())
            for r in rows if r.get("stage") in STAGES]
    with connect() as conn:
        conn.executemany(
            "INSERT INTO interviews (app_id, stage, scheduled_at, booked_date, mode, result, notes, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)", data)
    return len(data)


def update_interview(iv_id: int, changes: dict) -> None:
    data = {k: v for k, v in changes.items() if k in INTERVIEW_FIELDS}
    if not data:
        return
    sets = ", ".join(f"{k} = ?" for k in data)
    with connect() as conn:
        conn.execute(f"UPDATE interviews SET {sets} WHERE id = ?", [*data.values(), int(iv_id)])


def delete_interviews(iv_ids: list[int]) -> None:
    with connect() as conn:
        conn.executemany("DELETE FROM interviews WHERE id = ?", [(int(i),) for i in iv_ids])


def interviews_df() -> pd.DataFrame:
    """所有面试安排，带上公司和岗位"""
    with connect() as conn:
        return pd.read_sql_query(
            "SELECT i.*, a.company, a.position FROM interviews i JOIN applications a ON a.id = i.app_id"
            " ORDER BY i.scheduled_at", conn)


# ---------- 项目库 ----------

PROJECT_FIELDS = ("name", "company", "role", "period", "target_role", "bullets", "sources")


def save_project(p: dict) -> tuple[int, bool]:
    """同名项目 + 同目标岗位就更新，否则新增。返回 (id, 是否是更新)"""
    data = {k: str(p.get(k) or "").strip() for k in PROJECT_FIELDS}
    if not data["name"] or not data["target_role"]:
        raise ValueError("项目名和目标岗位不能为空")
    now = _now()
    with connect() as conn:
        row = conn.execute("SELECT id FROM projects WHERE name = ? AND target_role = ?",
                           (data["name"], data["target_role"])).fetchone()
        if row:
            sets = ", ".join(f"{k} = ?" for k in data)
            conn.execute(f"UPDATE projects SET {sets}, updated_at = ? WHERE id = ?", [*data.values(), now, row[0]])
            return row[0], True
        cols = ", ".join(data)
        cur = conn.execute(f"INSERT INTO projects ({cols}, created_at, updated_at) VALUES ({', '.join('?' * len(data))}, ?, ?)",
                           [*data.values(), now, now])
        return cur.lastrowid, False


def list_projects(target_role: str | None = None) -> list[dict]:
    sql = "SELECT * FROM projects" + (" WHERE target_role = ?" if target_role else "") + " ORDER BY updated_at DESC"
    with connect() as conn:
        return [dict(r) for r in conn.execute(sql, (target_role,) if target_role else ())]


def delete_project(project_id: int) -> None:
    with connect() as conn:
        conn.execute("DELETE FROM projects WHERE id = ?", (int(project_id),))


def save_strengths(target_role: str, items: list[str]) -> None:
    text = "\n".join(s.strip() for s in items if s.strip())
    with connect() as conn:
        conn.execute("INSERT INTO strengths (target_role, items, updated_at) VALUES (?, ?, ?)"
                     " ON CONFLICT(target_role) DO UPDATE SET items = excluded.items, updated_at = excluded.updated_at",
                     (target_role, text, _now()))


def list_strengths() -> dict[str, list[str]]:
    with connect() as conn:
        return {r["target_role"]: [x for x in r["items"].splitlines() if x.strip()]
                for r in conn.execute("SELECT * FROM strengths ORDER BY target_role")}


# ---------- 组装简历：个人信息 / 教育 / 工作经历 ----------

PROFILE_FIELDS = {"name": "姓名", "headline": "求职意向", "phone": "电话", "email": "邮箱",
                  "wechat": "微信", "github": "GitHub", "city": "现居地"}
EDU_FIELDS = ("school", "degree", "major", "start_date", "end_date", "note")
WORK_FIELDS = ("company", "title", "job_type", "start_date", "end_date", "bullets")
JOB_TYPES = ["全职", "兼职", "实习"]


def work_title(w: dict) -> str:
    """简历上显示的职位：兼职 / 实习在后面标出来，全职不标"""
    from .i18n import t as tr
    t, k = (w.get("title") or "").strip(), (w.get("job_type") or "全职").strip()
    return t + tr("（{s}）", s=tr(k)) if t and k and k != "全职" else (t or (tr(k) if k != "全职" else ""))


def get_profile() -> dict[str, str]:
    with connect() as conn:
        saved = {r[0]: r[1] for r in conn.execute("SELECT key, value FROM profile")}
    return {k: saved.get(k, "") or "" for k in PROFILE_FIELDS}


def save_profile(data: dict) -> None:
    rows = [(k, str(data.get(k) or "").strip()) for k in PROFILE_FIELDS]
    with connect() as conn:
        conn.executemany("INSERT INTO profile (key, value) VALUES (?, ?)"
                         " ON CONFLICT(key) DO UPDATE SET value = excluded.value", rows)


def get_pref(key: str) -> str:
    with connect() as conn:
        row = conn.execute("SELECT value FROM prefs WHERE key = ?", (key,)).fetchone()
    return row[0] if row else ""


def set_pref(key: str, value: str) -> None:
    with connect() as conn:
        conn.execute("INSERT INTO prefs (key, value) VALUES (?, ?)"
                     " ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))


def _list(table: str) -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute(f"SELECT * FROM {table} ORDER BY sort, id")]


def _replace(table: str, fields: tuple[str, ...], key: str, rows: list[dict]) -> None:
    """整表替换（界面上是整体编辑的），key 列为空的行跳过"""
    clean = [[str(r.get(f) or "").strip() for f in fields] + [i] for i, r in enumerate(rows)
             if str(r.get(key) or "").strip()]
    with connect() as conn:
        conn.execute(f"DELETE FROM {table}")
        conn.executemany(f"INSERT INTO {table} ({', '.join(fields)}, sort) VALUES ({', '.join('?' * (len(fields) + 1))})",
                         clean)


def list_education() -> list[dict]:
    return _list("education")


def save_education(rows: list[dict]) -> None:
    _replace("education", EDU_FIELDS, "school", rows)


def list_work() -> list[dict]:
    return _list("work_experience")


def save_work(rows: list[dict]) -> None:
    _replace("work_experience", WORK_FIELDS, "company", rows)


def resume_versions() -> list[str]:
    """resumes/ 文件夹里的简历文件名 + 记录里用过的版本名"""
    names: set[str] = set()
    if resume_dir().exists():
        names |= {p.name for p in resume_dir().iterdir()
                  if p.suffix.lower() in {".pdf", ".docx", ".doc", ".md"}}
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT resume_version FROM applications WHERE resume_version != ''")
        names |= {r[0] for r in rows}
    return sorted(names)


# ---------- AI 模拟面试记录 ----------

MOCK_FIELDS = {"app_id", "company", "position", "persona_name", "persona", "jd_text", "resume_text",
               "messages", "result", "score", "status"}


def save_mock(record: dict) -> int:
    data = {k: v for k, v in record.items() if k in MOCK_FIELDS}
    data["created_at"] = data["updated_at"] = _now()
    with connect() as conn:
        cur = conn.execute(f"INSERT INTO mock_interviews ({', '.join(data)}) VALUES ({', '.join('?' * len(data))})",
                           list(data.values()))
        return cur.lastrowid


def update_mock(mock_id: int, changes: dict) -> None:
    data = {k: v for k, v in changes.items() if k in MOCK_FIELDS}
    if not data:
        return
    data["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in data)
    with connect() as conn:
        conn.execute(f"UPDATE mock_interviews SET {sets} WHERE id = ?", [*data.values(), int(mock_id)])


def list_mocks() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM mock_interviews ORDER BY created_at DESC, id DESC")]


def get_mock(mock_id: int) -> dict | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM mock_interviews WHERE id = ?", (int(mock_id),)).fetchone()
        return dict(r) if r else None


def delete_mocks(mock_ids: list[int]) -> None:
    with connect() as conn:
        conn.executemany("DELETE FROM mock_interviews WHERE id = ?", [(int(i),) for i in mock_ids])


# ---------- 真实面试录音 ----------

REAL_FIELDS = {"app_id", "company", "position", "stage", "filename", "transcript", "analysis", "logic", "use_in_mock"}


def save_real(record: dict) -> int:
    data = {k: v for k, v in record.items() if k in REAL_FIELDS}
    data["created_at"] = data["updated_at"] = _now()
    with connect() as conn:
        cur = conn.execute(f"INSERT INTO real_interviews ({', '.join(data)}) VALUES ({', '.join('?' * len(data))})",
                           list(data.values()))
        return cur.lastrowid


def update_real(real_id: int, changes: dict) -> None:
    data = {k: v for k, v in changes.items() if k in REAL_FIELDS}
    if not data:
        return
    data["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in data)
    with connect() as conn:
        conn.execute(f"UPDATE real_interviews SET {sets} WHERE id = ?", [*data.values(), int(real_id)])


def list_real() -> list[dict]:
    with connect() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM real_interviews ORDER BY created_at DESC, id DESC")]


def delete_real(real_ids: list[int]) -> None:
    with connect() as conn:
        conn.executemany("DELETE FROM real_interviews WHERE id = ?", [(int(i),) for i in real_ids])
