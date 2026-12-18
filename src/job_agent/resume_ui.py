"""「简历」分组四个页面共用的界面逻辑：生成项目描述 / 项目库 / 组装简历 / 后缀 → 技能。
页面文件（views/resume_*.py、views/skill_map.py）只调这里的 render_*()。
页面之间靠 session_state 传数据；切页时 Streamlit 会清掉没渲染的控件状态，keep_state() 负责保住。"""
import difflib
import json
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

from . import db, grounding, jd_match, llm, paths, projects, resume_docx, ui
from .i18n import is_en, t

ss = st.session_state
ROLES = list(projects.ROLE_GUIDE)

PAGE_GENERATE = "views/resume_generate.py"
PAGE_LIBRARY = "views/resume_library.py"
PAGE_ASSEMBLE = "views/resume_assemble.py"
PAGE_SKILLS = "views/skill_map.py"
PAGE_JD = "views/jd_match.py"

# 「生成」页和「模拟面试」页（mi_）里要跨页面保留的控件状态（data_editor 不能这样保，单独同步到 proj_files）
_KEEP_PREFIXES = ("proj_", "keep_", "pn_", "pc_", "pr_", "pp_", "pb_", "ps_", "mi_", "asm_", "jdm_")


def keep_state() -> None:
    """app.py 每次运行时调用：把要保留的控件值重新写回 session_state，切到别的页面再回来不丢"""
    for k in list(ss.keys()):
        if isinstance(k, str) and k.startswith(_KEEP_PREFIXES):
            ss[k] = ss[k]

_PICK_SCRIPT = ("import tkinter as tk; from tkinter import filedialog; r = tk.Tk(); r.withdraw(); "
                "r.attributes('-topmost', True); print(filedialog.askdirectory(title=TITLE) or '')")


def pick_folder():
    """在本机弹出选择文件夹的窗口（单独进程里跑 tkinter，避免卡住 Streamlit）"""
    try:
        out = subprocess.run([sys.executable, "-c", f"TITLE = {t('选择项目文件夹')!r}; " + _PICK_SCRIPT],
                             capture_output=True, text=True,
                             encoding="utf-8", timeout=600).stdout.strip()
    except Exception as e:  # noqa: BLE001
        ss["pick_error"] = t("打不开选择窗口：{e}，请直接粘贴路径", e=e)
        return
    if out:
        ss["proj_folder"] = str(Path(out))


def upload_and_scan():
    """多用户模式：上传的 zip 解压到自己的目录，再扫描"""
    up = ss.get("zipproj_upload")
    if not up:
        return
    try:
        ss["proj_folder"] = str(projects.extract_zip(up.getvalue(), up.name))
    except Exception as e:  # noqa: BLE001
        ss["scan_error"] = t("解压失败：{e}", e=e)
        return
    do_scan()


def do_scan():
    folder = ss.get("proj_folder", "").strip().strip('"')
    try:
        files = projects.scan(folder)
    except Exception as e:  # noqa: BLE001
        ss["scan_error"] = str(e)
        return
    ss.pop("scan_error", None)
    files.insert(0, "mine", False)
    files["note"] = ""
    company, share = projects.infer_company(folder, files)
    ss.update(proj_files=files, proj_root=folder, proj_company=company, proj_share=share,
              proj_period=projects.period_from_files(files),  # 先用文件时间填，用户再改成实际项目时间
              files_gen=ss.get("files_gen", 0) + 1)
    ss.pop("proj_result", None)


def _sync_files(key: str) -> None:
    """文件表里的勾选和说明一改就写回 proj_files，切页回来还在"""
    df = ss["proj_files"].copy()
    for row, changes in (ss.get(key) or {}).get("edited_rows", {}).items():
        for col, val in changes.items():
            df.at[df.index[int(row)], col] = val
    ss["proj_files"] = df


def set_mine(edited: pd.DataFrame, value: bool, folders: list[str] | None = None):
    df = edited.copy()
    mask = df["folder"].isin(folders) if folders else pd.Series(True, index=df.index)
    df.loc[mask, "mine"] = value
    ss["proj_files"] = df
    ss["files_gen"] = ss.get("files_gen", 0) + 1


def strength_label(v: str) -> str:
    """核心优势来源选项（存的值是中文，显示时翻译）"""
    if v.startswith("用已保存的："):
        return t("用已保存的：{role}", role=t(v.removeprefix("用已保存的：")))
    return t(v)


JD_MODES = ["通用版（按市面常见要求）", "按 JD 定制"]  # 显示时 t()
JD_SOURCES = ["从投递列表选", "上传截图 / 文件", "直接粘贴"]


def _pick_app_jd():
    """从投递列表选了一条：把它的 JD 原文填进下面的文本框"""
    app_id = ss.get("proj_jd_app")
    df = db.list_df()
    row = df[df["id"] == app_id]
    if not row.empty:
        r = row.iloc[0]
        ss["proj_jd"] = str(r["jd_text"] or "")
        ss["proj_jd_label"] = f"{r['company']} · {r['position']}"
        if not str(ss.get("proj_role") or "").strip() and r["position"]:
            ss["proj_role"] = str(r["position"])


def _read_jd_files():
    from . import interview
    ups = ss.get("jd_upload") or []
    try:
        info = interview.read_jd_upload([(f.name, f.getvalue()) for f in ups], "生成项目描述")
        ss["proj_jd"] = info["jd_text"]
        ss["proj_jd_label"] = " · ".join(x for x in (info["company"], info["position"]) if x) or t("上传的 JD")
        if not str(ss.get("proj_role") or "").strip() and info["position"]:
            ss["proj_role"] = info["position"]
        ss.pop("jd_error", None)
    except Exception as e:  # noqa: BLE001
        ss["jd_error"] = t("识别失败：{e}（截图要用能看图的模型，可以去「模型设置」测试连接）", e=e)


def render_jd_target(role: str) -> str:
    """第 3 步里的写法选择：通用版，或者按一份 JD 定制。返回 JD 原文（通用版返回空字符串）"""
    mode = st.radio(t("写法"), JD_MODES, key="proj_mode", horizontal=True, format_func=t,
                    help=t("通用版：按招聘市场上这类岗位最常见的要求写，适合大多数投递。"
                         "按 JD 定制：针对某个岗位挑内容、用 JD 里的说法，还会列出 JD 要求里你有 / 缺的。"))
    if mode == JD_MODES[0]:
        st.caption(t("按市面上「{role}」岗位的常见要求写，用通用关键词，不针对某一家公司。", role=role))
        return ""
    with st.container(border=True):
        src = st.radio(t("JD 从哪来"), JD_SOURCES, key="proj_jd_src", horizontal=True, label_visibility="collapsed",
                       format_func=t)
        if src == JD_SOURCES[0]:
            df = db.list_df()
            df = df[df["jd_text"].fillna("").str.strip() != ""]
            if df.empty:
                st.caption(t("投递列表里还没有存了 JD 原文的投递，可以换成上传或粘贴。"))
            else:
                labels = {int(r.id): f"{r.company} · {r.position}" for r in df.itertuples()}
                st.selectbox(t("选一条投递（只列出存了 JD 原文的）"), list(labels), format_func=labels.get,
                             index=None, placeholder=t("选择投递"), key="proj_jd_app", on_change=_pick_app_jd)
        elif src == JD_SOURCES[1]:
            ui.capability_note("vision", t("当前模型不能看图，不收截图：请传 PDF / Word / 文本"))
            u1, u2 = st.columns([4, 1], vertical_alignment="bottom")
            u1.file_uploader(t("JD 截图（可多张）或 PDF / Word / 文本"), key="jd_upload", accept_multiple_files=True,
                             type=ui.jd_upload_types())
            u2.button(t("识别"), on_click=_read_jd_files, disabled=not ss.get("jd_upload"), width="stretch")
            if ss.get("jd_error"):
                st.error(ss.pop("jd_error"))
        jd = st.text_area(t("JD 原文（可以改）"), key="proj_jd", height=160,
                          placeholder=t("选投递 / 识别上传后会填在这里，也可以直接粘贴 JD"))
        if not jd.strip():
            st.warning(t("还没有 JD：没有 JD 时按通用版写。"))
    return jd


def render_jd_match(items: list[dict], label: str = ""):
    """生成结果里的 JD 对照：每条要求有没有支撑"""
    if not items:
        return
    icon = {"有支撑": "✅", "部分支撑": "🟡", "缺少": "❌"}
    have = sum(m["status"].startswith("有") for m in items)
    head = t("JD 要求对照") + (t("（{s}）", s=label) if label else "")
    with st.expander(t("{head}：{a}/{b} 条有支撑", head=head, a=have, b=len(items)), expanded=True):
        req, sta, evi = t("JD 要求"), t("情况"), t("对应经历 / 建议")
        st.dataframe(
            pd.DataFrame([{"": icon.get(m["status"].strip(), "•"), req: m["req"], sta: t(m["status"].strip()),
                           evi: m["evidence"]} for m in items]),
            hide_index=True, width="stretch",
            column_config={"": st.column_config.TextColumn(width=30), req: st.column_config.TextColumn(width="medium"),
                           sta: st.column_config.TextColumn(width="small")})
        st.caption(t("「缺少」的不会写进经历（AI 不会编），可以按建议准备，或者在职责说明里补上你确实做过的再重新生成。"))


def _kept(texts: list[str], keys: list[str], checks: dict) -> list[str]:
    """预填进文本框的内容：核对为「没依据」的去掉"""
    return [x for x, k in zip(texts, keys) if checks.get(k, {}).get("status") != grounding.BAD]


def source_labels(ids: list[str], materials: dict) -> list[str]:
    """来源编号 → 给人看的出处：文件路径 / 职责说明（编号每次生成都会变，所以存路径）"""
    return [t("职责说明") if i == grounding.NOTE_ID else materials[i]["path"] if i in materials
            else t("{id}（不在材料里）", id=i) for i in ids]


def gen_items(result: dict, checks: dict, materials: dict) -> dict[str, dict]:
    """生成结果里每一条（经历 P1-1… / 优势 S1… / 技能 K1…）的原文、出处和核对结果"""
    out = {}
    for c in grounding.claims(result):
        ck = checks.get(c["key"], {})
        out[c["key"]] = {"text": c["text"], "sources": source_labels(c["src"], materials),
                         "status": ck.get("status", ""), "reason": ck.get("reason", ""), "fix": ck.get("fix", "")}
    return out


def _match(line: str, items: list[dict]) -> tuple[dict | None, bool]:
    """文本框里的一行对应生成的哪一条：原样 → (条目, False)；改过一些 → (最像的条目, True)；新写的 → (None, False)"""
    line = line.strip()
    for it in items:
        if it["text"].strip() == line:
            return it, False
    best = max(items, key=lambda it: difflib.SequenceMatcher(None, it["text"], line).ratio(), default=None)
    if best and difflib.SequenceMatcher(None, best["text"], line).ratio() >= 0.6:
        return best, True
    return None, False


def render_sources(text: str, items: list[dict]) -> dict[str, list[str]]:
    """文本框下面逐条显示出处（跟着文本框的改动走），返回 {这一行: [出处]}，保存时一起存。
    生成时被判「没依据」、已从文本框去掉的，列在最后。"""
    lines = [x.strip() for x in text.splitlines() if x.strip()]
    if not lines and not items:
        return {}
    md, mapping, used = [], {}, set()
    for n, line in enumerate(lines, 1):
        short = line if len(line) <= 40 else line[:40] + "…"
        it, edited = _match(line, items)
        if it is None:
            md.append(f"{n}. ✍️ {short}  \n   :gray[" + t("出处：没有，这一条是手动写的，保存前确认有材料支撑") + "]")
            mapping[line] = []
            continue
        used.add(id(it))
        mapping[line] = it["sources"]
        icon = grounding.ICON.get(it["status"], "📎")
        src = t("；").join(f"`{s}`" for s in it["sources"]) or t("（模型没标）")
        extra = "　:gray[" + t("（改过，出处沿用原来那条）") + "]" if edited else ""
        note = "　".join(x for x in (it["reason"], t("建议：{fix}", fix=it["fix"]) if it["fix"] else "") if x) \
            if it["status"] in (grounding.WEAK, grounding.BAD) else ""
        md.append(f"{n}. {icon} {short}  \n   :gray[{t('出处：')}]{src}{extra}" + (f"  \n   :orange[{note}]" if note else ""))
    dropped = [it for it in items if id(it) not in used and it["status"] == grounding.BAD]
    st.markdown(t("**每条出处**") + "  \n" + "\n".join(md) if md else "")
    if dropped:
        st.markdown(":red[" + t("已去掉的（没依据）：") + "]  \n" + "\n".join(
            f"- ❌ ~~{it['text']}~~ :gray[{it['reason']}]" for it in dropped))
    return mapping


def render_result(res: dict):
    """第 4 步：逐个项目检查、修改，勾选要保存的，存进项目库（同名项目 + 同目标岗位会更新）"""
    result, role = res["result"], res["role"]
    checks = res.get("checks") or {}
    materials = {m["id"]: m for m in res.get("materials") or []}
    items = gen_items(result, checks, materials)
    gen = ss.get("result_gen", 0)
    existing = {p["name"] for p in db.list_projects(role)}
    with st.container(border=True):
        st.markdown(t("##### 4. 检查、修改，保存到项目库"))
        render_jd_match(result.get("jd_match") or [], res.get("jd_label", ""))
        if result["questions"]:
            st.info(t("**建议补充这些信息，让描述更具体：**") + "\n" + "\n".join(f"- {q}" for q in result["questions"]))
        st.caption(t("目标岗位：{role}。每个项目按「背景 / 方案 / 价值」三段写；「[待补充：…]」是需要你自己填的数字或细节。"
                     "项目名和目标岗位都相同的，保存时会更新项目库里原来那条。", role=role))
        if checks:
            n_bad = sum(c["status"] == grounding.BAD for c in checks.values())
            n_weak = sum(c["status"] == grounding.WEAK for c in checks.values())
            st.caption(t("核对：共 {n} 条，✅ {ok} 条有依据、🟡 {weak} 条有夸大、❌ {bad} 条没依据。"
                         "没依据的已经从文本框里去掉；有夸大的保留了，按「改写建议」改一下再保存。",
                         n=len(checks), ok=len(checks) - n_bad - n_weak, weak=n_weak, bad=n_bad))
        elif "checks" in res:
            st.caption(t("这次没有做逐条核对。"))
        edited_projects = []
        for i, p in enumerate(result["projects"]):
            bkeys = [f"P{i + 1}-{j + 1}" for j in range(len(p["bullets"]))]
            for k, v in {"keep": True, "pn": p["name"], "pc": p["company"], "pr": p["role"], "pp": p["period"],
                         "pb": "\n".join(_kept(p["bullets"], bkeys, checks))}.items():
                ss.setdefault(f"{k}_{gen}_{i}", v)
            with st.container(border=True):
                h1, h2 = st.columns([5, 1], vertical_alignment="center")
                keep = h2.checkbox(t("保存"), key=f"keep_{gen}_{i}")
                c1, c2, c3, c4 = st.columns([3, 2, 3, 2])
                name = c1.text_input(t("项目名"), key=f"pn_{gen}_{i}")
                h1.markdown(t("**项目 {n}**", n=i + 1) + ("　:orange[" + t("项目库里已有同名项目，保存会更新") + "]"
                                                          if name.strip() in existing else ""))
                company = c2.text_input(t("公司"), key=f"pc_{gen}_{i}", placeholder=t("个人项目"))
                prole = c3.text_input(t("角色"), key=f"pr_{gen}_{i}")
                period = c4.text_input(t("时间"), key=f"pp_{gen}_{i}")
                bullets = st.text_area(t("要点（一行一条）"), key=f"pb_{gen}_{i}",
                                       height=40 + 26 * max(3, len(p["bullets"])))
                sources = render_sources(bullets, [items[k] for k in bkeys if k in items])
                if keep and name.strip():
                    edited_projects.append({"name": name, "company": company, "role": prole, "period": period,
                                            "target_role": role, "bullets": bullets,
                                            "sources": json.dumps(sources, ensure_ascii=False)})
        skeys = [f"S{j + 1}" for j in range(len(result["strengths"]))]
        kkeys = [f"K{j + 1}" for j in range(len(result["skills"]))]
        ss.setdefault(f"keep_s_{gen}", bool(result["strengths"]))
        ss.setdefault(f"ps_{gen}", "\n".join(_kept(result["strengths"], skeys, checks)))
        with st.container(border=True):
            k1, k2 = st.columns([5, 1], vertical_alignment="center")
            k1.markdown(t("**核心优势**"))
            keep_s = k2.checkbox(t("保存"), key=f"keep_s_{gen}",
                                 help=t("保存后会替换项目库里「{role}」原来的核心优势", role=role))
            strengths = st.text_area(t("核心优势（一行一条）"), key=f"ps_{gen}",
                                     height=40 + 26 * max(3, len(result["strengths"])))
            render_sources(strengths, [items[k] for k in skeys if k in items])
            skills = _kept(result["skills"], kkeys, checks)
            if result["skills"]:
                st.markdown(t("**技能关键词**（只列有依据的）：") + "  \n" + "\n".join(
                    f"- {it['text']}　:gray[{t('出处：')}]" + (t("；").join(f"`{x}`" for x in it["sources"]) or t("（模型没标）"))
                    for k in kkeys if k in items and (it := items[k])["text"] in skills))
        s1, s2, _ = st.columns([1.4, 1.2, 3])
        if s1.button(t("💾 保存到项目库"), type="primary", width="stretch",
                     disabled=not edited_projects and not keep_s):
            added, updated = [], []
            for p in edited_projects:
                _, is_update = db.save_project(p)
                (updated if is_update else added).append(p["name"].strip())
            if keep_s:
                db.save_strengths(role, strengths.splitlines())
            msg = t("，").join(x for x in [t("新增 {n} 个项目", n=len(added)) if added else "",
                                           t("更新 {n} 个项目（{names}）", n=len(updated), names=t("、").join(updated))
                                           if updated else "",
                                           t("核心优势已更新") if keep_s else ""] if x)
            st.toast(t("已保存到项目库"))
            st.success(msg + t("。"))
            st.page_link(PAGE_LIBRARY, label=t("去项目库查看"), icon=":material/arrow_forward:")
        s2.download_button(t("导出 Markdown"), projects.library_markdown(
            edited_projects, {role: strengths.splitlines()} if keep_s else {}, title=t("项目描述") + f" - {role}"
        ).encode("utf-8"), file_name=t("项目描述") + f"_{role}.md", mime="text/markdown", width="stretch", key="dl_result")


def bullets_with_sources(p: dict) -> str:
    """项目库里的一个项目：每条要点下面带出处（以前保存、没有出处记录的标出来）"""
    try:
        src = json.loads(p.get("sources") or "{}")
    except ValueError:
        src = {}
    out = []
    for b in (x.strip() for x in (p.get("bullets") or "").splitlines()):
        if not b:
            continue
        if b in src:
            where = t("；").join(f"`{t(x)}`" for x in src[b]) or t("没有（手动写的）")
        else:
            where = t("没有记录（保存时还没有出处功能，或保存后改过）")
        out.append(f"- {b}  \n  :gray[{t('出处：')}]{where}")
    return "\n".join(out)


def project_label(p: dict, show_target: bool = False) -> str:
    meta = " · ".join(x for x in (p.get("role"), p.get("period"), p.get("target_role") if show_target else "") if x)
    return f"**{p['name']}** · {p.get('company') or t('个人项目')}" + (f"　:gray[{meta}]" if meta else "")


def render_library():
    items = db.list_projects()
    strengths = db.list_strengths()
    if not items and not strengths:
        st.info(t("项目库还是空的。先生成项目描述并「保存到项目库」。"))
        st.page_link(PAGE_GENERATE, label=t("去生成项目描述"), icon=":material/arrow_forward:")
    else:
        with st.container(border=True):
            f1, f2 = st.columns([4, 1.3], vertical_alignment="bottom")
            roles = list(dict.fromkeys([*ROLES, *(p["target_role"] for p in items)]))
            pick = f1.segmented_control(t("目标岗位"), ["全部", *roles], default="全部", key="lib_role",
                                        format_func=t) or "全部"
            view = items if pick == "全部" else [p for p in items if p["target_role"] == pick]
            view_s = strengths if pick == "全部" else {k: v for k, v in strengths.items() if k == pick}
            f2.download_button(t("导出全部 Markdown"), projects.library_markdown(view, view_s).encode("utf-8"),
                               file_name=t("项目库") + ".md", mime="text/markdown", width="stretch", key="dl_lib",
                               disabled=not view and not view_s)
            for r, xs in view_s.items():
                with st.expander(t("**核心优势**") + f" · {t(r)}", expanded=False):
                    st.markdown("\n".join(f"- {x}" for x in xs))
            st.markdown("###### " + t("项目（{n}）", n=len(view)))
            st.page_link(PAGE_ASSEMBLE, label=t("挑项目组装简历、导出 Word"), icon=":material/arrow_forward:")
            if not view:
                st.caption(t("这个目标岗位下还没有项目。"))
            for p in view:
                with st.expander(project_label(p, show_target=pick == "全部"), expanded=False):
                    st.markdown(bullets_with_sources(p) or t("（没有要点）"))
                    st.caption(t("目标岗位：{role} · 更新于 {at}", role=t(p["target_role"]),
                                 at=p["updated_at"][:16].replace("T", " ")))
                    d1, d2, _ = st.columns([1.2, 1, 3])
                    d1.download_button(t("导出 Markdown"), "\n".join(projects.project_markdown(p)).encode("utf-8"),
                                       file_name=f"{projects.safe_name(p['name'])}.md", mime="text/markdown",
                                       width="stretch", key=f"dl_p_{p['id']}")
                    with d2.popover(t("删除"), width="stretch"):
                        st.caption(t("从项目库删除这个项目，不可恢复"))
                        if st.button(t("确认删除"), type="primary", key=f"del_p_{p['id']}"):
                            db.delete_project(p["id"])
                            st.rerun()

    olds = projects.old_projects()
    if olds:
        with st.container(border=True):
            st.markdown("###### " + t("以前保存的项目（{n}）", n=len(olds)))
            st.caption(t("来自以前存在 resumes 文件夹里的 .md，只读；点「导入项目库」后就能在「组装简历」里选。"))
            in_lib = {(p["name"], p["target_role"]) for p in items}
            for i, p in enumerate(olds):
                with st.expander(project_label(p), expanded=False):
                    st.markdown("\n".join(f"- {b}" for b in p["bullets"].splitlines()) or t("（没有要点）"))
                    target = p["target_role"] or ROLES[0]
                    st.caption(t("来源：{src} · 目标岗位：{role}", src=p["source"], role=t(target)))
                    if (p["name"], target) in in_lib:
                        st.caption(t("✅ 已在项目库里"))
                    elif st.button(t("导入项目库"), key=f"imp_{i}"):
                        db.save_project(p | {"target_role": target})
                        st.toast(t("已导入：{name}", name=p["name"]))
                        st.rerun()


# ---------- 组装简历：按 JD 推荐项目 + 匹配度 ----------

def proj_option(p: dict) -> str:
    return f"{p['name']} · {p['company'] or t('个人项目')}" + t("（{s}）", s=t(p["target_role"]))


def _jdm_pick_app_jd():
    row = db.list_df()
    row = row[row["id"] == ss.get("jdm_jd_app")]
    if not row.empty:
        r = row.iloc[0]
        ss["jdm_jd"] = str(r["jd_text"] or "")
        ss["jdm_jd_label"] = f"{r['company']} · {r['position']}"


def _jdm_read_jd_files():
    from . import interview
    ups = ss.get("jdmjd_upload") or []
    try:
        info = interview.read_jd_upload([(f.name, f.getvalue()) for f in ups], "JD 匹配")
        ss["jdm_jd"] = info["jd_text"]
        ss["jdm_jd_label"] = " · ".join(x for x in (info["company"], info["position"]) if x) or t("上传的 JD")
        ss.pop("jdm_jd_error", None)
    except Exception as e:  # noqa: BLE001
        ss["jdm_jd_error"] = t("识别失败：{e}", e=e)


def _jdm_matrix(reqs: list[dict], units: list[dict]):
    """匹配矩阵按（要求, 证据文本）缓存在 session 里：页面每次刷新都要用，别每次都重算向量"""
    key = (tuple(r["id"] + r["text"] for r in reqs), tuple(u["text"] for u in units))
    cache = ss.setdefault("_jdm_matrix_cache", {})
    if key not in cache:
        if len(cache) > 20:
            cache.clear()
        with llm.task("JD 匹配·向量"):
            cache[key] = jd_match.match_matrix(reqs, units, projects.load_synonyms(), jd_match.embedder())
    return cache[key]


def _jd_input() -> list[dict] | None:
    """第 1 步：给 JD、拆要求。返回要求列表（还没分析返回 None）"""
    with st.container(border=True):
        st.markdown(t("##### 1. 给一份 JD"))
        src = st.radio(t("JD 从哪来"), JD_SOURCES, key="jdm_jd_src", horizontal=True, label_visibility="collapsed",
                       format_func=t)
        if src == JD_SOURCES[0]:
            df = db.list_df()
            df = df[df["jd_text"].fillna("").str.strip() != ""]
            if df.empty:
                st.caption(t("投递列表里还没有存了 JD 原文的投递，可以换成上传或粘贴。"))
            else:
                labels = {int(r.id): f"{r.company} · {r.position}" for r in df.itertuples()}
                st.selectbox(t("选一条投递（只列出存了 JD 原文的）"), list(labels), format_func=labels.get, index=None,
                             placeholder=t("选择投递"), key="jdm_jd_app", on_change=_jdm_pick_app_jd)
        elif src == JD_SOURCES[1]:
            ui.capability_note("vision", t("当前模型不能看图，不收截图：请传 PDF / Word / 文本"))
            u1, u2 = st.columns([4, 1], vertical_alignment="bottom")
            u1.file_uploader(t("JD 截图（可多张）或 PDF / Word / 文本"), key="jdmjd_upload", accept_multiple_files=True,
                             type=ui.jd_upload_types())
            u2.button(t("识别"), on_click=_jdm_read_jd_files, disabled=not ss.get("jdmjd_upload"), width="stretch",
                      key="jdmjd_read")
            if ss.get("jdm_jd_error"):
                st.error(ss.pop("jdm_jd_error"))
        jd = st.text_area(t("JD 原文（可以改）"), key="jdm_jd", height=150,
                          placeholder=t("选投递 / 识别上传后会填在这里，也可以直接粘贴 JD"))
        b1, b2 = st.columns([1, 3], vertical_alignment="center")
        if b1.button(t("🔍 分析 JD"), type="primary", disabled=not jd.strip(), width="stretch", key="jdmjd_analyze"):
            with st.spinner(t("正在把 JD 拆成一条条要求…")):
                try:
                    label = ss.get("jdm_jd_label") if src != JD_SOURCES[2] else ""
                    ss["jdm_reqs"] = {"jd": jd.strip(), "reqs": jd_match.extract_requirements(jd),
                                      "label": label or t("粘贴的 JD")}
                    ss.pop("jdm_verified", None)
                    ss.pop("jdm_seeded", None)   # 新的 JD：项目选择重新按推荐预填
                except Exception as e:  # noqa: BLE001
                    st.error(t("分析失败：{e}", e=e))
        data = ss.get("jdm_reqs")
        if not data:
            b2.caption(t("会调一次模型把 JD 拆成要求（约 10 秒），之后推荐和匹配都在本地算。"))
            return None
        if data["jd"] != jd.strip():
            b2.caption(t(":orange[JD 改过了，下面还是上一次的分析，点「分析 JD」重新拆。]"))
        reqs = data["reqs"]
        if not reqs:
            st.warning(t("没从这份 JD 里拆出要求，检查一下 JD 原文。"))
            return None
        st.markdown(t("**拆出 {n} 条要求**（必须 {m} 条，其余是加分项）", n=len(reqs),
                      m=sum(r["level"] == jd_match.MUST for r in reqs)))
        c_req, c_lvl = t("要求"), t("级别")
        st.dataframe(pd.DataFrame([{t("编号"): r["id"], c_req: r["text"], t("类型"): t(r["kind"]), c_lvl: t(r["level"]),
                                    t("关键词"): t("、").join(r["keywords"])} for r in reqs]),
                     hide_index=True, width="stretch",
                     column_config={c_req: st.column_config.TextColumn(width="large"),
                                    c_lvl: st.column_config.TextColumn(width=50)})
        return reqs


def _jd_recommend(reqs: list[dict], lib: list[dict], works: list[dict]) -> list[str]:
    """第 2 步：从项目库推荐项目。返回推荐组合的选项名"""
    with st.container(border=True):
        st.markdown(t("##### 2. 从项目库推荐项目"))
        if not lib:
            st.caption(t("项目库还是空的，没有可推荐的项目；下面仍然可以用工作经历、核心优势、技能算匹配度。"))
            st.page_link(PAGE_GENERATE, label=t("去生成项目描述"), icon=":material/arrow_forward:")
            return []
        units = jd_match.project_units(lib)
        base_units = jd_match.other_units(works, [], "")
        matrix, vec = _jdm_matrix(reqs, units + base_units)
        base = [max([row[len(units) + j] for j in range(len(base_units))], default=0.0) for row in matrix]
        recs = jd_match.recommend(reqs, lib, units, [row[:len(units)] for row in matrix], base=base)
        short = {r["id"]: r["text"][:14] + ("…" if len(r["text"]) > 14 else "") for r in reqs}
        c_score, c_cov = t("匹配度"), t("能覆盖的要求")
        st.dataframe(pd.DataFrame([{
            "": "⭐ " + t("推荐") if x["recommended"] else "", t("项目"): proj_option(x["project"]),
            c_score: round(x["score"] * 100), c_cov: t("；").join(f"{i} {short[i]}" for i in x["covers"]) or "—"}
            for x in recs]), hide_index=True, width="stretch",
            column_config={"": st.column_config.TextColumn(width=70),
                           c_score: st.column_config.ProgressColumn(c_score, min_value=0, max_value=100, format="%d%%",
                                                                    width="small"),
                           c_cov: st.column_config.TextColumn(width="large")})
        st.caption(t("匹配度 = 这个项目自己能覆盖多少要求（必须项算 2 倍）；⭐ 是一起放进简历覆盖面最大的组合")
                   + (t("（已经算上工作经历覆盖到的要求）") if works else "") + t("。")
                   + (t("语义匹配（向量）已开。") if vec == "已开" else
                      t("只按关键词和同义词匹配（当前模型服务没有向量接口）。") if vec == "没开" else vec))
        return [proj_option(x["project"]) for x in recs if x["recommended"]]


def render_jd_coverage(reqs: list[dict], projects_: list[dict], works: list[dict], strengths: list[str],
                       skills: str):
    """选好内容后：这份简历对 JD 的匹配度、每条要求的情况、缺的关键词；可让 AI 逐条核对"""
    units = jd_match.project_units(projects_) + jd_match.other_units(works, strengths, skills)
    with st.container(border=True):
        st.markdown(t("##### 4. 匹配度"))
        if not units:
            st.caption(t("先在上面选项目 / 工作经历，或填核心优势、技能。"))
            return
        matrix, _ = _jdm_matrix(reqs, units)
        cov = jd_match.coverage(reqs, units, matrix)
        sig = (tuple(r["id"] + r["text"] for r in reqs), tuple(u["text"] for u in units))
        verified = ss.get("jdm_verified")
        if verified and verified["sig"] == sig:
            cov = verified["cov"]
        n = {k: sum(r["status"] == k for r in cov["rows"]) for k in (jd_match.OK, jd_match.PART, jd_match.MISS)}
        m1, m2, m3 = st.columns([1, 1.4, 1.8], vertical_alignment="center")
        how = t("AI 核对后") if cov.get("verified") else t("本地估算")
        m1.metric(t("匹配度"), f"{cov['score']:.0%}", help=how)
        m2.markdown(f"**{how}**  \n✅ " + t("有支撑 {n} 条", n=n[jd_match.OK]) + "  \n🟡 "
                    + t("部分支撑 {n} 条", n=n[jd_match.PART]) + "  \n❌ " + t("缺少 {n} 条", n=n[jd_match.MISS]))
        if m3.button(t("🤖 AI 逐条核对（约 10-30 秒）"), width="stretch", key="jdmjd_verify",
                     disabled=bool(cov.get("verified"))):
            with st.spinner(t("AI 正在逐条核对…")):
                try:
                    ss["jdm_verified"] = {"sig": sig, "cov": jd_match.verify(reqs, units, cov)}
                    st.rerun()
                except Exception as e:  # noqa: BLE001
                    st.error(t("核对失败：{e}", e=e))
        m3.caption(t("必须项算 2 倍、部分支撑算一半。只是参考分，不是招聘系统的打分。")
                   + (t("改了选择会回到本地估算。") if cov.get("verified") else ""))
        c_req, c_lvl, c_evi, c_sug = t("要求"), t("级别"), t("简历里对应的内容"), t("建议")
        st.dataframe(pd.DataFrame([{
            "": jd_match.ICON[r["status"]], c_req: f"{r['id']} {r['text']}", c_lvl: t(r["level"]),
            c_evi: r["evidence"], c_sug: r["suggestion"]} for r in cov["rows"]]),
            hide_index=True, width="stretch",
            column_config={"": st.column_config.TextColumn(width=30), c_req: st.column_config.TextColumn(width="medium"),
                           c_lvl: st.column_config.TextColumn(width=50),
                           c_evi: st.column_config.TextColumn(width="medium"),
                           c_sug: st.column_config.TextColumn(width="medium")})
        miss = jd_match.missing_keywords(reqs, units, projects.load_synonyms())
        if miss:
            st.markdown(t("**JD 里有、简历里一个字都没出现的关键词**（投递系统常按字面筛；确实做过的，"
                          "改项目描述 / 技能时用上这些说法）：") + "  \n" + "　".join(f"`{k}`" for k in miss))
        if n[jd_match.MISS] and not cov.get("verified"):
            st.caption(t("「缺少」的不会替你编进简历：点「AI 逐条核对」会给出「如果做过，可以补充…」的建议。"))


def render_jd_page():
    """「JD 匹配」页：给 JD → 拆要求 → 推荐项目 → 选内容 → 匹配度 → 带去组装简历"""
    lib = db.list_projects()
    works = db.list_work()
    strengths = db.list_strengths()
    reqs = _jd_input()
    if not reqs:
        return
    picked = _jd_recommend(reqs, lib, works)

    proj_lab = {proj_option(p): p for p in lib}
    work_lab = {f"{w['company']} · {db.work_title(w)}".strip(" ·"): w for w in works}
    # 新分析的 JD：项目按推荐预填、工作经历默认全选；之后用户自己改的不动
    if ss.get("jdm_seeded") != ss["jdm_reqs"]["jd"]:
        ss["jdm_pick_proj"] = picked
        ss.setdefault("jdm_pick_work", list(work_lab))
        ss["jdm_seeded"] = ss["jdm_reqs"]["jd"]
    ss["jdm_pick_proj"] = [x for x in ss.get("jdm_pick_proj", []) if x in proj_lab][:4]
    ss["jdm_pick_work"] = [x for x in ss.get("jdm_pick_work", list(work_lab)) if x in work_lab]
    s_opts = ["不放", *[f"用已保存的：{r}" for r in strengths]]
    if ss.get("jdm_strength_src") not in s_opts:
        ss["jdm_strength_src"] = s_opts[1] if len(s_opts) > 1 else s_opts[0]

    with st.container(border=True):
        st.markdown(t("##### 3. 选要放进简历的内容"))
        st.caption(t("项目已按推荐选好，可以改；匹配度按这里选的内容算。"))
        pick_proj = st.multiselect(t("项目经历（建议 2 个）"), list(proj_lab), max_selections=4, placeholder=t("选项目"),
                                   key="jdm_pick_proj")
        a1, a2 = st.columns(2, gap="medium")
        pick_work = a1.multiselect(t("工作经历"), list(work_lab), placeholder=t("不放"), key="jdm_pick_work")
        s_src = a2.selectbox(t("核心优势"), s_opts, key="jdm_strength_src", format_func=strength_label)
        skills = st.text_input(t("专业技能（可选，一行写完，如：SQL、Python（pandas）、Power BI）"), key="jdm_skills")
    s_lines = strengths.get(s_src.removeprefix("用已保存的："), []) if s_src.startswith("用已保存的") else []
    render_jd_coverage(reqs, [proj_lab[x] for x in pick_proj], [work_lab[x] for x in pick_work], s_lines, skills)

    with st.container(border=True):
        c1, c2 = st.columns([1.4, 3], vertical_alignment="center")
        if c1.button(t("📄 用这些去组装简历"), type="primary", width="stretch", key="jdmjd_to_assemble"):
            ss["asm_pick_proj"] = list(pick_proj)
            ss["asm_pick_work"] = list(pick_work)
            ss["asm_strength_src"] = s_src
            ss["asm_skills"] = skills
            ss["asm_from_jd"] = ss["jdm_reqs"]["label"]
            st.switch_page(PAGE_ASSEMBLE)
        c2.caption(t("把选好的项目、工作经历、核心优势和技能带到「组装简历」页，补上个人信息和教育经历就能导出 Word。"))


def render_assemble():
    """组装简历：个人信息 / 教育 / 工作经历存在本地数据库，项目从项目库里挑，生成 Word"""
    st.caption(t("个人信息、教育和工作经历只存在本机的 data/ 数据库里（不进 git），填一次下次自动带出。"))

    with st.container(border=True):
        st.markdown(t("##### 👤 个人信息"))
        prof = db.get_profile()
        with st.form("profile_form", border=False):
            cols = st.columns(4)
            vals = {k: cols[i % 4].text_input(t(label) + (" *" if k == "name" else ""), value=prof[k],
                                              placeholder={"name": t("张三"), "headline": t("数据分析师")}.get(k, ""))
                    for i, (k, label) in enumerate(db.PROFILE_FIELDS.items())}
            if st.form_submit_button(t("保存个人信息")):
                db.save_profile(vals)
                st.toast(t("个人信息已保存"))
                st.rerun()

    with st.container(border=True):
        st.markdown(t("##### 🎓 教育经历"))
        st.caption(t("可以加多行；时间写成 2019.09 这种格式。删除：选中行左侧后按 Delete。"))
        edu = pd.DataFrame(db.list_education(), columns=["school", *db.EDU_FIELDS[1:]])
        edu_cfg = {"school": st.column_config.TextColumn(t("学校"), required=True),
                   "degree": st.column_config.TextColumn(t("学历")), "major": st.column_config.TextColumn(t("专业")),
                   "start_date": st.column_config.TextColumn(t("开始")), "end_date": st.column_config.TextColumn(t("结束")),
                   "note": st.column_config.TextColumn(t("说明（可选）"), width="large")}
        edu_new = st.data_editor(edu, column_config=edu_cfg, column_order=list(edu_cfg), num_rows="dynamic",
                                 hide_index=True, width="stretch", key=f"edu_{ss.get('edu_gen', 0)}")
        if st.button(t("保存教育经历")):
            db.save_education(edu_new.to_dict("records"))
            ss["edu_gen"] = ss.get("edu_gen", 0) + 1
            st.toast(t("教育经历已保存"))
            st.rerun()

    with st.container(border=True):
        st.markdown(t("##### 🏢 工作经历"))
        st.caption(t("最后一栏是空的，填上就是新加一条；勾「删除」再保存就去掉。要点一行一条。"))
        works = db.list_work()
        g = ss.get("work_gen", 0)
        with st.form("work_form", border=False):
            rows = []
            for i, w in enumerate([*works, dict.fromkeys(db.WORK_FIELDS, "")]):
                new = i == len(works)
                st.markdown(f"**{t('新增一条') if new else w['company']}**")
                c = st.columns([3, 2.4, 1.3, 1.5, 1.5, 1], vertical_alignment="bottom")
                row = {"company": c[0].text_input(t("公司"), w["company"], key=f"wc_{g}_{i}", placeholder=t("示例公司")),
                       "title": c[1].text_input(t("职位"), w["title"], key=f"wt_{g}_{i}"),
                       "job_type": c[2].selectbox(
                           t("类型"), db.JOB_TYPES, key=f"wk_{g}_{i}", format_func=t,
                           index=db.JOB_TYPES.index(w.get("job_type")) if w.get("job_type") in db.JOB_TYPES else 0,
                           help=t("兼职 / 实习会在简历的职位后面标出来，全职不标")),
                       "start_date": c[3].text_input(t("开始"), w["start_date"], key=f"ws_{g}_{i}", placeholder="2022.07"),
                       "end_date": c[4].text_input(t("结束"), w["end_date"], key=f"we_{g}_{i}", placeholder=t("至今"))}
                drop = False if new else c[5].checkbox(t("删除"), key=f"wd_{g}_{i}")
                row["bullets"] = st.text_area(t("要点（一行一条）"), w["bullets"], key=f"wb_{g}_{i}", height=90)
                if not drop:
                    rows.append(row)
            if st.form_submit_button(t("保存工作经历")):
                db.save_work(rows)
                ss["work_gen"] = g + 1
                st.toast(t("工作经历已保存"))
                st.rerun()

    lib = db.list_projects()
    strengths = db.list_strengths()
    edus, works = db.list_education(), db.list_work()
    with st.container(border=True):
        st.markdown(t("##### 📄 选择放进这份简历的内容"))
        if ss.get("asm_from_jd"):
            i1, i2 = st.columns([3, 1], vertical_alignment="center")
            i1.info(t("项目、核心优势和技能是按 JD「{label}」选的，可以再改。", label=ss["asm_from_jd"]))
            i2.page_link(PAGE_JD, label=t("回去看匹配度"), icon=":material/arrow_back:")
        prof = db.get_profile()
        edu_lab = {f"{e['school']} · {e['degree']} {e['major']}".strip(): e for e in edus}
        work_lab = {f"{w['company']} · {db.work_title(w)}".strip(" ·"): w for w in works}
        proj_lab = {proj_option(p): p for p in lib}
        a1, a2 = st.columns(2, gap="medium")
        pick_edu = a1.multiselect(t("教育经历"), list(edu_lab), default=list(edu_lab), placeholder=t("不放"))
        ss["asm_pick_work"] = [x for x in ss.get("asm_pick_work", list(work_lab)) if x in work_lab]
        pick_work = a2.multiselect(t("工作经历"), list(work_lab), placeholder=t("不放"), key="asm_pick_work")
        ss["asm_pick_proj"] = [x for x in ss.get("asm_pick_proj", []) if x in proj_lab][:4]
        pick_proj = st.multiselect(t("项目经历（从项目库里选，建议 2 个；按选择的先后排序）"), list(proj_lab),
                                   max_selections=4, placeholder=t("选项目"), key="asm_pick_proj")
        if len(pick_proj) > 2:
            st.caption(t(":orange[选了超过 2 个项目，一页可能放不下。]"))
        if not lib:
            st.caption(t("项目库还是空的：先生成并保存项目，或在项目库里导入以前的项目。"))
            st.page_link(PAGE_GENERATE, label=t("去生成项目描述"), icon=":material/arrow_forward:")
        s1, s2 = st.columns([1, 2], gap="medium")
        s_opts = ["不放", *[f"用已保存的：{r}" for r in strengths], "手填"]
        if ss.get("asm_strength_src") not in s_opts:
            ss["asm_strength_src"] = s_opts[0]
        src = s1.selectbox(t("核心优势"), s_opts, key="asm_strength_src", format_func=strength_label)
        default_s = "\n".join(strengths.get(src.removeprefix("用已保存的："), [])) if src.startswith("用已保存的") else ""
        strengths_text = s2.text_area(t("核心优势（一行一条，可以改）"), value=default_s, key=f"st_{src}", height=110,
                                      disabled=src == "不放")
        skills = st.text_input(t("专业技能（可选，一行写完，如：SQL、Python（pandas）、Power BI、Prompt 工程）"),
                               key="asm_skills")
        if not prof["name"]:
            st.warning(t("先在上面填写并保存姓名。"))
        if st.button(t("📝 生成 Word 简历"), type="primary", disabled=not prof["name"]):
            ss["resume_docx"] = resume_docx.build(
                prof, [edu_lab[x] for x in pick_edu], [work_lab[x] for x in pick_work],
                [proj_lab[x] for x in pick_proj], strengths_text.splitlines() if src != "不放" else [], skills)
            st.toast(t("已生成，点下面的按钮下载"))
        if ss.get("resume_docx"):
            st.download_button(t("⬇️ 下载简历（.docx）"), ss["resume_docx"],
                               file_name=f"{projects.safe_name(prof['name'] or t('简历'))}_{t('简历')}.docx",
                               mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                               key="dl_docx")


def render_generate():
    with st.container(border=True):
        if paths.MULTIUSER:
            st.markdown(t("##### 1. 上传项目文件"))
            c1, c2 = st.columns([6, 1.2], vertical_alignment="bottom")
            c1.file_uploader(t("把项目文件夹压缩成 zip 上传"), type=["zip"], key="zipproj_upload",
                             help=t("右键文件夹 → 压缩。只打包你做的交付物就行，最多 5000 个文件、解压后 500 MB。"
                                  "上传的文件只保存在你的账号下，可在「账号与数据」里删除"))
            c2.button(t("上传并扫描"), type="primary", on_click=upload_and_scan, width="stretch",
                      disabled=not ss.get("zipproj_upload"))
        else:
            st.markdown(t("##### 1. 选择项目文件夹"))
            c1, c2, c3 = st.columns([6, 1.2, 1.2], vertical_alignment="bottom")
            c1.text_input(t("文件夹路径"), key="proj_folder", placeholder=t(r"例：D:\工作归档\某项目"),
                          help=t("可以直接粘贴资源管理器地址栏里的路径。路径只在本次使用，不会写进代码。"))
            c2.button(t("📁 浏览…"), on_click=pick_folder, width="stretch")
            c3.button(t("扫描"), type="primary", on_click=do_scan, width="stretch",
                      disabled=not ss.get("proj_folder", "").strip())
        for k in ("pick_error", "scan_error"):
            if ss.get(k):
                st.error(ss.pop(k))

    files: pd.DataFrame | None = ss.get("proj_files")
    if files is None:
        st.info(t("扫描后会列出文件夹里的交付物（.py / .sql / .xlsx / .pbix / .ipynb / 文档等），按后缀推断用到的技能。"))
    elif files.empty:
        st.warning(t("这个文件夹里没有找到文件。"))
    else:
        stat = projects.stats(files)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric(t("文件数"), stat["total"])
        m2.metric(t("能读取内容"), int(files["readable"].sum()))
        m3.metric(t("推断出的技能"), len(stat["by_skill"]))
        m4.text_input(t("项目时间（可改）"), key="proj_period", placeholder=t("例：2024.03 - 2024.08"),
                      help=t("先按文件修改时间填的（{a} ~ {b}），文件时间不一定是项目时间，改成实际的起止时间；"
                             "写「2024.03 - 至今」也可以。生成的项目经历按这里的时间写",
                             a=stat["date_range"][0][:7], b=stat["date_range"][1][:7]))
        if len(files) >= projects.MAX_FILES:
            st.warning(t("文件太多，只扫描了前 {n} 个，建议选更具体的子文件夹。", n=projects.MAX_FILES))

        left, right = st.columns([3, 2], gap="medium")
        with left.container(border=True):
            st.markdown(t("##### 技能分布（按文件后缀）"))
            if stat["by_skill"]:
                st.bar_chart(pd.Series(stat["by_skill"], name=t("文件数")), horizontal=True, height=220,
                             color=ui.PRIMARY)
            else:
                st.caption(t("没有能对应到技能的后缀，可以在「后缀 → 技能」页面里补充。"))
        with right.container(border=True):
            st.markdown(t("##### 公司"))
            share = ss.get("proj_share", 0)
            st.text_input(t("在哪家公司做的"), key="proj_company", placeholder=t("推断不出来就手动填，可以留空"))
            if ss.get("proj_company") and share:
                st.caption(t("根据文件名推断：{p} 的文件名里带有这个名称，不对可以改。", p=f"{share:.0%}"))
            elif not share:
                st.caption(t("文件名里没有占多数的公司名，推断不出来。"))
            st.caption(t("子文件夹：") + t("、").join(k + t("（{s}）", s=v) for k, v in stat["by_folder"].items()))

        with st.container(border=True):
            st.markdown(t("##### 2. 勾选你自己做的文件"))
            st.caption(t("AI 只会根据勾选的文件和你的说明来写。只负责一部分的项目，只勾你做的那部分；"
                       "「说明」列可以写这个文件里你具体做了什么。"))
            base = ss["proj_files"]
            cfg = {
                "mine": st.column_config.CheckboxColumn(t("我做的"), width="small"),
                "path": st.column_config.TextColumn(t("文件"), disabled=True, width="medium"),
                "skill": st.column_config.TextColumn(t("技能"), disabled=True, width="small"),
                "size_kb": st.column_config.NumberColumn(t("大小 KB"), disabled=True, width="small"),
                "modified": st.column_config.TextColumn(t("修改日期"), disabled=True),
                "readable": st.column_config.CheckboxColumn(t("可读内容"), disabled=True, width="small"),
                "note": st.column_config.TextColumn(t("说明（可选）"), width="medium"),
            }
            fkey = f"files_{ss.get('files_gen', 0)}"
            edited = st.data_editor(base, column_config=cfg, column_order=list(cfg), hide_index=True,
                                    width="stretch", height=min(420, 38 + 35 * len(base)), key=fkey,
                                    on_change=_sync_files, args=(fkey,))
            b1, b2, b3, b4 = st.columns([3, 1.3, 1, 1], vertical_alignment="bottom")
            folders_pick = b1.multiselect(t("按子文件夹批量勾选"), sorted(base["folder"].unique()), placeholder=t("选子文件夹"))
            b2.button(t("勾选这些文件夹"), disabled=not folders_pick, width="stretch",
                      on_click=set_mine, args=(edited, True, folders_pick))
            b3.button(t("全选"), width="stretch", on_click=set_mine, args=(edited, True))
            b4.button(t("全不选"), width="stretch", on_click=set_mine, args=(edited, False))

        mine = edited[edited["mine"]].drop(columns=["mine"])
        with st.container(border=True):
            st.markdown(t("##### 3. 目标岗位和你的职责"))
            g1, g2 = st.columns([1, 2], gap="medium")
            role = g1.text_input(t("目标岗位"), key="proj_role", placeholder=t("任何岗位都行，例：产品经理 / 用户运营 / 数据分析师"),
                                 help=t("自己填。选了 JD 而这里还空着，会自动填上 JD 里的岗位名。"
                                      "项目库按这里的岗位名分组保存")).strip()
            thinking = g1.checkbox(t("深度思考（更慢、更费 token）"), value=False)
            notes = g2.text_area(
                t("你在这些项目里的职责"), key="proj_notes", height=150,
                placeholder=t("自己写：你在项目里具体负责哪些部分、是执行者还是负责人、和谁合作、有哪些成果数字。\n"
                            "AI 只按你写的范围来写，不会夸大职责，也不会自己编数字。"))
            jd = render_jd_target(role)
            if mine.empty:
                st.warning(t("先在上面勾选你做过的文件。"))
            elif not role:
                st.warning(t("先填目标岗位。"))
            prompt, usage = "", {}
            if not mine.empty and role:
                # 第一次读勾选文件的内容会慢一点（大 Excel / PDF），读过的有缓存
                with st.spinner(t("正在读取勾选的 {n} 个文件的内容…", n=len(mine))):
                    prompt, usage = projects.build_prompt(ss["proj_root"], mine, role, ss.get("proj_company", ""),
                                                          notes, period=ss.get("proj_period", ""), jd=jd)
            if usage:
                st.caption(t("已勾选 {files} 个文件：按和{by}、职责说明的相关程度读了 {read} 个的全文（切成 {chunks} 段），"
                             "取了 {summ} 个文件的片段，共交给 AI {listed} 个", files=usage["files"],
                             by="JD" if jd else t("岗位").lower(), read=usage["read"], chunks=usage.get("chunks", 0),
                             summ=usage["summarized"], listed=usage["listed"])
                           + (t("，{n} 个相关度低的省略", n=usage["omitted"]) if usage["omitted"] else "")
                           + t("；prompt 约 {n} 字", n=usage["chars"]))
                vec = usage.get("vector", "没开")
                st.caption(t("语义检索（向量）：") + (t("已开，用 {m}，和关键词检索的结果合并", m=llm.settings()["embed_model"])
                                                   if vec == "已开" else
                                                   t("没开（当前模型服务没有向量接口，可在 .env 填 LLM_EMBED_MODEL），只用关键词检索")
                                                   if vec == "没开" else vec))
                if usage.get("expanded"):
                    st.caption(t("检索时按同义词表多找了：") + t("、").join(usage["expanded"][:20])
                               + ("…" if len(usage["expanded"]) > 20 else "") + t("（同义词表在「后缀 → 技能」页改）"))
                with st.expander(t("查看检索到的材料（按相关度排序）")):
                    c_score = t("相关度")
                    st.dataframe(pd.DataFrame([{t("编号"): m["id"], t("文件"): m["path"], c_score: m["score"],
                                                t("内容片段"): len(m["snippets"]), t("说明"): m["note"]}
                                               for m in usage["materials"]]),
                                 hide_index=True, width="stretch", height=260,
                                 column_config={c_score: st.column_config.ProgressColumn(
                                     c_score, min_value=0, max_value=1, format="%.2f")})
                with st.expander(t("查看发给模型的内容")):
                    st.code(prompt, language="markdown", wrap_lines=True)
            do_check = st.checkbox(t("生成后逐条核对有没有依据（多一次 AI 调用，约半分钟）"), value=True, key="proj_check")
            if st.button(t("✨ 生成项目描述和核心优势"), type="primary", disabled=mine.empty or not role):
                try:
                    with st.spinner(t("生成中…（深度思考模式可能要一两分钟）")):
                        result = projects.generate(prompt, thinking=thinking)
                    checks = {}
                    if do_check:
                        with st.spinner(t("逐条核对中：每条经历、优势、技能在材料里有没有依据…")):
                            checks = grounding.verify(result, usage["materials"], notes)
                    ss["proj_result"] = {"result": result, "role": role, "checks": checks, "notes": notes,
                                         "materials": usage["materials"],
                                         "jd_label": ss.get("proj_jd_label", "") if jd else ""}
                    ss["result_gen"] = ss.get("result_gen", 0) + 1
                except Exception as e:  # noqa: BLE001
                    st.error(t("生成失败：{e}（可以去「模型设置」测试连接）", e=e))

        res = ss.get("proj_result")
        if res:
            render_result(res)


def render_skill_map():
    with st.container(border=True):
        st.markdown(t("##### 文件后缀对应的技能"))
        st.caption(t("扫描时按这张表推断技能，可以增删改，保存在 {p}（改完重新扫描生效）", p=projects.skill_map_path()))
        smap = projects.load_skill_map()
        map_df = pd.DataFrame({"ext": list(smap), "skill": list(smap.values())})
        edited_map = st.data_editor(
            map_df, num_rows="dynamic", hide_index=True, width="stretch", key="skill_map",
            column_config={"ext": st.column_config.TextColumn(t("后缀（如 .py）"), required=True),
                           "skill": st.column_config.TextColumn(t("技能"), required=True)})
        k1, k2, _ = st.columns([1, 1, 3])
        if k1.button(t("保存"), type="primary", width="stretch"):
            projects.save_skill_map(dict(zip(edited_map["ext"], edited_map["skill"])))
            st.toast(t("已保存"))
            st.rerun()
        if k2.button(t("恢复默认"), width="stretch"):
            projects.skill_map_path().unlink(missing_ok=True)
            st.rerun()
    with st.container(border=True):
        st.markdown(t("##### 检索同义词"))
        st.caption(t("生成项目描述时按字面找相关文件：JD、职责说明里写「留存」，文件里写的是「retention」就对不上。"
                     "这里一行一组，用逗号分隔；JD / 职责说明 / 目标岗位里出现一组里的任何一个词，就会把这组其他的词一起拿去找。"
                     "保存在 {p}", p=projects.synonyms_path()))
        syn_df = pd.DataFrame({"group": [", ".join(g) for g in projects.load_synonyms()]})
        edited_syn = st.data_editor(
            syn_df, num_rows="dynamic", hide_index=True, width="stretch", key="synonym_map",
            column_config={"group": st.column_config.TextColumn(t("同义词（逗号分隔，至少两个）"), required=True)})
        y1, y2, _ = st.columns([1, 1, 3])
        if y1.button(t("保存"), type="primary", width="stretch", key="save_synonyms"):
            projects.save_synonyms([projects.parse_synonym_line(x) for x in edited_syn["group"].dropna()])
            st.toast(t("已保存"))
            st.rerun()
        if y2.button(t("恢复默认"), width="stretch", key="reset_synonyms"):
            projects.synonyms_path().unlink(missing_ok=True)
            st.rerun()
