"""数据放在哪：本机单人模式 / 多用户（上线）模式。

- 本机模式（默认）：和以前一样，数据在 data/、简历在 resumes/、模型配置在 .env；
  测试用的环境变量（JOB_AGENT_DB、JOB_AGENT_RESUME_DIR …）照旧可以把单个文件指到别处。
- 多用户模式（环境变量 JOB_AGENT_MULTIUSER=1，Docker 部署时打开）：每个用户一个目录
  <JOB_AGENT_DATA>/users/<用户 id>/，里面有自己的 jobs.db、简历、模型配置、缓存、上传的项目。
  用户之间不共享任何文件；没登录时取数据直接报错，不会退回到公共目录。

当前用户：页面里从 st.session_state["auth_user"] 取（登录后写入），命令行 / 测试用 as_user() 指定。"""
from __future__ import annotations

import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = Path(os.getenv("JOB_AGENT_DATA") or ROOT / "data")
MULTIUSER = os.getenv("JOB_AGENT_MULTIUSER", "").strip().lower() in ("1", "true", "yes", "on")

_user: ContextVar[str] = ContextVar("job_agent_user", default="")


class NotLoggedIn(RuntimeError):
    pass


@contextmanager
def as_user(uid: str):
    """命令行 / 测试里以某个用户的身份读写"""
    token = _user.set(uid)
    try:
        yield
    finally:
        _user.reset(token)


def current_user() -> str:
    uid = _user.get()
    if uid:
        return uid
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        if get_script_run_ctx() is not None:
            import streamlit as st
            return str((st.session_state.get("auth_user") or {}).get("id") or "")
    except Exception:  # noqa: BLE001
        pass
    return ""


def data_dir() -> Path:
    """当前用户的数据目录（本机模式就是 data/）"""
    if not MULTIUSER:
        return BASE
    uid = current_user()
    if not re.fullmatch(r"[0-9a-f]{16}", uid or ""):
        raise NotLoggedIn("没有登录，不能读写数据 (not signed in)")
    return BASE / "users" / uid


def user_file(name: str, env: str = "") -> Path:
    """当前用户的某个数据文件。本机模式下 env 指定的环境变量可以把它指到别处（测试用）"""
    if not MULTIUSER and env and os.getenv(env):
        return Path(os.environ[env])
    return data_dir() / name


def resume_dir() -> Path:
    if MULTIUSER:
        return data_dir() / "resumes"
    return Path(os.getenv("JOB_AGENT_RESUME_DIR") or ROOT / "resumes")


def env_path() -> Path:
    """模型配置：本机模式是项目根目录的 .env；多用户模式每人一个 model.env（Key 加密存）"""
    if MULTIUSER:
        return data_dir() / "model.env"
    return Path(os.getenv("JOB_AGENT_ENV") or ROOT / ".env")


def upload_dir() -> Path:
    """多用户模式下上传的项目解压到这里；扫描项目只允许在这个目录里"""
    return data_dir() / "uploads"
