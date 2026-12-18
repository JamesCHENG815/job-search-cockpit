"""界面语言：中文（默认）/ English。

- 界面文字写成 t("中文原文")，带变量的写 t("还有 {n} 场", n=3)；英文翻译在 locales/en.json（中文原文 → 英文），
  没翻译的照样显示中文。查漏：uv run python -m job_agent.i18n（列出代码里 t() 用到、en.json 里没有的）
- 存进数据库的值（状态、环节名、面试结果……）一直是中文，只在显示时翻译：下拉框用 format_func=t，值还是中文
- 语言存在当前用户数据库的 prefs 表（ui_lang），侧边栏切换
- 给模型的提示词不用翻译：英文界面时 llm.chat() 会在最后加 output_rule()，让模型用英文写给人看的内容"""
from __future__ import annotations

import json
import os
from pathlib import Path

LANGS = {"zh": "中文", "en": "English"}
_FILE = Path(__file__).with_name("locales") / "en.json"
_EN: dict[str, str] = json.loads(_FILE.read_text(encoding="utf-8"))
_WEEK_ZH = "一二三四五六日"
_WEEK_EN = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
_MONTH_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _in_streamlit() -> bool:
    try:
        from streamlit.runtime.scriptrunner import get_script_run_ctx
        return get_script_run_ctx() is not None
    except Exception:  # noqa: BLE001
        return False


def lang() -> str:
    """当前界面语言 zh / en。命令行和测试里看环境变量 JOB_AGENT_LANG"""
    if not _in_streamlit():
        return os.getenv("JOB_AGENT_LANG", "zh")
    import streamlit as st
    from . import paths
    ss = st.session_state
    uid = paths.current_user()
    # 换了用户（多用户模式登录后）重新读这个用户存的语言；登录页上选过的语言在没存过时沿用
    if ss.get("_ui_lang_user") != uid or "ui_lang" not in ss:
        ss["ui_lang"] = _saved() or ss.get("ui_lang") or "zh"
        ss["_ui_lang_user"] = uid
    return ss["ui_lang"]


def _saved() -> str:
    from . import db, paths
    try:
        v = db.get_pref("ui_lang")
    except paths.NotLoggedIn:
        return ""
    return v if v in LANGS else ""


def set_lang(code: str) -> None:
    import streamlit as st
    from . import db, paths
    st.session_state["ui_lang"] = code
    try:
        db.set_pref("ui_lang", code)
    except paths.NotLoggedIn:  # 登录页：只记在这次会话里
        pass


def is_en() -> bool:
    return lang() == "en"


def t(s: str, /, **kw) -> str:
    """界面文字：英文界面查 en.json，查不到用原文；有 kw 时再 format（s 只能按位置传，kw 里也可以有 s）"""
    out = _EN.get(s, s) if s and lang() == "en" else s
    return out.format(**kw) if kw else out


def en(s: str) -> str:
    """不管当前界面语言，取英文（导入时英文表头、英文状态也要认）"""
    return _EN.get(s, s)


def weekday(d) -> str:
    """周五 / Fri"""
    return _WEEK_EN[d.weekday()] if is_en() else "周" + _WEEK_ZH[d.weekday()]


def month_day(d) -> str:
    """12 月 18 日 / Dec 18"""
    return f"{_MONTH_EN[d.month - 1]} {d.day}" if is_en() else f"{d.month} 月 {d.day} 日"


def output_rule() -> str:
    """英文界面时加在提示词最后：给人看的内容用英文，代码要解析的固定写法不动"""
    if not is_en():
        return ""
    return ("\n\n# Output language\nThe user's interface is in English. Write every piece of text meant for the user "
            "in natural, professional English, even though these instructions and the materials may be in Chinese. "
            "Keep JSON keys, and any fixed values or markers that the instructions above say to output exactly "
            "(for example 背景 / 方案 / 价值, 有依据 / 有夸大 / 没依据, and markers like 【环节 N/M · …】 or 【面试结束】 — "
            "keep the Chinese marker words, but a name after · may be in English), exactly as written. "
            "Text the instructions ask you to copy verbatim from the source (原文) stays in its original language. "
            "Keep names of companies, products, files and code as they are.")


def missing() -> list[str]:
    """代码里 t("…") 用到、en.json 里没有的原文"""
    import ast
    root = Path(__file__).resolve().parents[2]
    files = [root / "app.py", *(root / "views").glob("*.py"), *(root / "src" / "job_agent").glob("*.py")]
    used: dict[str, str] = {}
    for f in files:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", getattr(node.func, "attr", "")) == "t"
                    and node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str)):
                used.setdefault(node.args[0].value, f"{f.relative_to(root)}:{node.lineno}")
    # 通过变量传给 t() 的固定值（数据库里存的中文、模型按固定词返回的状态等）
    from . import agent, agent_ui, db, grounding, jd_match, projects, resume_ui, usage
    for v in [*db.STATUSES, *db.STAGES.values(), *db.LABELS.values(), *db.INTERVIEW_RESULTS, *db.INTERVIEW_MODES,
              *db.JOB_TYPES, *db.PROFILE_FIELDS.values(), *jd_match.KINDS, jd_match.MUST, jd_match.PLUS,
              jd_match.OK, jd_match.PART, jd_match.MISS, grounding.OK, grounding.WEAK, grounding.BAD, *projects.PARTS,
              *projects.ROLE_GUIDE, *projects.DEFAULT_SKILL_MAP.values(), *resume_ui.JD_MODES, *resume_ui.JD_SOURCES,
              *agent.TOOL_LABELS.values(), *agent.PAGES, *agent_ui.EXAMPLES, *usage.GROUP_COLORS]:
        used.setdefault(v, "（变量传入的固定值）")
    import re
    return [f"{where}  {s}" for s, where in used.items() if s not in _EN and re.search(r"[\u4e00-\u9fff]", s)]


if __name__ == "__main__":
    import sys
    sys.stdout.reconfigure(encoding="utf-8")
    gaps = missing()
    print("\n".join(gaps) or "en.json 齐全")
    print(f"{len(gaps)} missing, {len(_EN)} translated")
