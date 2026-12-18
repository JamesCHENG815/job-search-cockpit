"""多用户模式的账号：注册、登录、改密码、删号。账号库在 <JOB_AGENT_DATA>/auth.db（和各人的数据分开）。

- 密码用 scrypt 加盐哈希，不存明文
- 同一个用户名连续输错 5 次锁 10 分钟
- 注册方式由 JOB_AGENT_SIGNUP 控制：open（谁都能注册）/ invite（要邀请码 JOB_AGENT_INVITE_CODE，默认）/ closed；
  还没有任何账号时总是允许注册第一个
- 用户 id 是随机 16 位十六进制，数据目录用它命名（不用用户名，免得路径里出现个人信息）"""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import shutil
import sqlite3
from datetime import datetime, timedelta

from . import paths
from .i18n import t

MAX_FAILS, LOCK_MINUTES = 5, 10
USERNAME_RE = re.compile(r"[A-Za-z0-9_.\-]{3,32}")


class AuthError(Exception):
    pass


def _conn() -> sqlite3.Connection:
    paths.BASE.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(paths.BASE / "auth.db")
    conn.row_factory = sqlite3.Row
    conn.execute("""CREATE TABLE IF NOT EXISTS users (
        id TEXT PRIMARY KEY, username TEXT UNIQUE COLLATE NOCASE, pw_hash TEXT, salt TEXT,
        created_at TEXT, last_login TEXT, fails INTEGER DEFAULT 0, locked_until TEXT DEFAULT '')""")
    return conn


def _hash(password: str, salt: str) -> str:
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2 ** 14, r=8, p=1, dklen=32).hex()


def signup_mode() -> str:
    mode = os.getenv("JOB_AGENT_SIGNUP", "invite").strip().lower()
    return mode if mode in ("open", "invite", "closed") else "invite"


def user_count() -> int:
    with _conn() as c:
        return c.execute("SELECT COUNT(*) FROM users").fetchone()[0]


def can_signup() -> bool:
    return user_count() == 0 or signup_mode() != "closed"


def needs_invite() -> bool:
    return user_count() > 0 and signup_mode() == "invite"


def register(username: str, password: str, invite: str = "") -> dict:
    username = (username or "").strip()
    if not USERNAME_RE.fullmatch(username):
        raise AuthError(t("用户名要 3~32 位，只能用字母、数字和 _ . -"))
    if len(password or "") < 8:
        raise AuthError(t("密码至少 8 位"))
    if not can_signup():
        raise AuthError(t("暂不开放注册"))
    if needs_invite():
        code = os.getenv("JOB_AGENT_INVITE_CODE", "").strip()
        if not code or not hmac.compare_digest(invite.strip(), code):
            raise AuthError(t("邀请码不对"))
    uid, salt = secrets.token_hex(8), secrets.token_hex(16)
    try:
        with _conn() as c:
            c.execute("INSERT INTO users (id, username, pw_hash, salt, created_at) VALUES (?, ?, ?, ?, ?)",
                      (uid, username, _hash(password, salt), salt, datetime.now().isoformat(timespec="seconds")))
    except sqlite3.IntegrityError:
        raise AuthError(t("这个用户名已经有人用了")) from None
    return {"id": uid, "username": username}


def login(username: str, password: str) -> dict:
    with _conn() as c:
        r = c.execute("SELECT * FROM users WHERE username = ?", ((username or "").strip(),)).fetchone()
        if not r:
            _hash(password or "x", secrets.token_hex(16))  # 用户名不存在也算一遍哈希：响应时间一样，猜不出哪些用户名存在
            raise AuthError(t("用户名或密码不对"))
        if r["locked_until"] and r["locked_until"] > datetime.now().isoformat():
            raise AuthError(t("输错太多次，{n} 分钟后再试", n=LOCK_MINUTES))
        if not hmac.compare_digest(_hash(password or "", r["salt"]), r["pw_hash"]):
            fails = r["fails"] + 1
            lock = (datetime.now() + timedelta(minutes=LOCK_MINUTES)).isoformat() if fails >= MAX_FAILS else ""
            c.execute("UPDATE users SET fails = ?, locked_until = ? WHERE id = ?",
                      (0 if lock else fails, lock, r["id"]))
            c.commit()  # 下面抛异常会让 with 回滚：先提交，不然输错次数记不下来
            raise AuthError(t("用户名或密码不对") + (t("，已锁定 {n} 分钟", n=LOCK_MINUTES) if lock else ""))
        c.execute("UPDATE users SET fails = 0, locked_until = '', last_login = ? WHERE id = ?",
                  (datetime.now().isoformat(timespec="seconds"), r["id"]))
        return {"id": r["id"], "username": r["username"]}


def change_password(uid: str, old: str, new: str) -> None:
    if len(new or "") < 8:
        raise AuthError(t("新密码至少 8 位"))
    with _conn() as c:
        r = c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not r or not hmac.compare_digest(_hash(old or "", r["salt"]), r["pw_hash"]):
            raise AuthError(t("原密码不对"))
        salt = secrets.token_hex(16)
        c.execute("UPDATE users SET pw_hash = ?, salt = ? WHERE id = ?", (_hash(new, salt), salt, uid))


def delete_data(uid: str) -> None:
    """删掉这个用户的全部数据（数据库、简历、录音转写、上传的项目、模型配置），账号保留"""
    d = paths.BASE / "users" / uid
    if re.fullmatch(r"[0-9a-f]{16}", uid) and d.exists():
        import gc
        gc.collect()  # 先回收还没关的数据库连接（Windows 上打开着的文件删不掉）
        shutil.rmtree(d)


def delete_account(uid: str, password: str) -> None:
    with _conn() as c:
        r = c.execute("SELECT * FROM users WHERE id = ?", (uid,)).fetchone()
        if not r or not hmac.compare_digest(_hash(password or "", r["salt"]), r["pw_hash"]):
            raise AuthError(t("密码不对"))
        delete_data(uid)
        c.execute("DELETE FROM users WHERE id = ?", (uid,))
