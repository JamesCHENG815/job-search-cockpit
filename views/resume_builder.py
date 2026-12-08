"""项目文件夹 → 简历：扫描交付物、确认哪些是自己做的、按目标岗位生成项目描述和核心优势、逐条存进项目库"""
import subprocess
import sys
from pathlib import Path

import pandas as pd
import streamlit as st

from job_agent import db, projects, ui

ui.setup()
ui.page_header("📝 项目 → 简历", "选一个项目文件夹，勾选你自己做的文件，按目标岗位生成项目描述和核心优势，存进项目库")

ss = st.session_state
ROLES = list(projects.ROLE_GUIDE)

_PICK_SCRIPT = ("import tkinter as tk; from tkinter import filedialog; r = tk.Tk(); r.withdraw(); "
                "r.attributes('-topmost', True); print(filedialog.askdirectory(title='选择项目文件夹') or '')")


def pick_folder():
    """在本机弹出选择文件夹的窗口（单独进程里跑 tkinter，避免卡住 Streamlit）"""
    try:
        out = subprocess.run([sys.executable, "-c", _PICK_SCRIPT], capture_output=True, text=True,
                             encoding="utf-8", timeout=600).stdout.strip()
    except Exception as e:  # noqa: BLE001
        ss["pick_error"] = f"打不开选择窗口：{e}，请直接粘贴路径"
        return
    if out:
        ss["proj_folder"] = str(Path(out))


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
              files_gen=ss.get("files_gen", 0) + 1)
    ss.pop("proj_result", None)


def set_mine(edited: pd.DataFrame, value: bool, folders: list[str] | None = None):
    df = edited.copy()
    mask = df["folder"].isin(folders) if folders else pd.Series(True, index=df.index)
    df.loc[mask, "mine"] = value
    ss["proj_files"] = df
    ss["files_gen"] = ss.get("files_gen", 0) + 1


def render_result(res: dict):
    """第 4 步：逐个项目检查、修改，勾选要保存的，存进项目库（同名项目 + 同目标岗位会更新）"""
    result, role = res["result"], res["role"]
    gen = ss.get("result_gen", 0)
    existing = {p["name"] for p in db.list_projects(role)}
    with st.container(border=True):
        st.markdown("##### 4. 检查、修改，保存到项目库")
        if result["questions"]:
            st.info("**建议补充这些信息，让描述更具体：**\n" + "\n".join(f"- {q}" for q in result["questions"]))
        st.caption(f"目标岗位：{role}。「[待补充：…]」是需要你自己填的数字或细节。"
                   "项目名和目标岗位都相同的，保存时会更新项目库里原来那条。")
        edited_projects = []
        for i, p in enumerate(result["projects"]):
            with st.container(border=True):
                h1, h2 = st.columns([5, 1], vertical_alignment="center")
                keep = h2.checkbox("保存", value=True, key=f"keep_{gen}_{i}")
                c1, c2, c3, c4 = st.columns([3, 2, 3, 2])
                name = c1.text_input("项目名", value=p["name"], key=f"pn_{gen}_{i}")
                h1.markdown(f"**项目 {i + 1}**" + ("　:orange[项目库里已有同名项目，保存会更新]"
                                                   if name.strip() in existing else ""))
                company = c2.text_input("公司", value=p["company"], key=f"pc_{gen}_{i}", placeholder="个人项目")
                prole = c3.text_input("角色", value=p["role"], key=f"pr_{gen}_{i}")
                period = c4.text_input("时间", value=p["period"], key=f"pp_{gen}_{i}")
                bullets = st.text_area("要点（一行一条）", value="\n".join(p["bullets"]), key=f"pb_{gen}_{i}",
                                       height=40 + 26 * max(3, len(p["bullets"])))
                if keep and name.strip():
                    edited_projects.append({"name": name, "company": company, "role": prole, "period": period,
                                            "target_role": role, "bullets": bullets})
        with st.container(border=True):
            k1, k2 = st.columns([5, 1], vertical_alignment="center")
            k1.markdown("**核心优势**")
            keep_s = k2.checkbox("保存", value=bool(result["strengths"]), key=f"keep_s_{gen}",
                                 help=f"保存后会替换项目库里「{role}」原来的核心优势")
            strengths = st.text_area("核心优势（一行一条）", value="\n".join(result["strengths"]), key=f"ps_{gen}",
                                     height=40 + 26 * max(3, len(result["strengths"])))
            if result["skills"]:
                st.caption("技能关键词：" + "、".join(result["skills"]))
        s1, s2, _ = st.columns([1.4, 1.2, 3])
        if s1.button("💾 保存到项目库", type="primary", width="stretch",
                     disabled=not edited_projects and not keep_s):
            added, updated = [], []
            for p in edited_projects:
                _, is_update = db.save_project(p)
                (updated if is_update else added).append(p["name"].strip())
            if keep_s:
                db.save_strengths(role, strengths.splitlines())
            msg = "，".join(x for x in [f"新增 {len(added)} 个项目" if added else "",
                                        f"更新 {len(updated)} 个项目（{'、'.join(updated)}）" if updated else "",
                                        "核心优势已更新" if keep_s else ""] if x)
            st.toast("已保存到项目库")
            st.success(f"{msg}。在「📚 项目库」里可以查看、导出。")
        s2.download_button("导出 Markdown", projects.library_markdown(
            edited_projects, {role: strengths.splitlines()} if keep_s else {}, title=f"项目描述 - {role}"
        ).encode("utf-8"), file_name=f"项目描述_{role}.md", mime="text/markdown", width="stretch", key="dl_result")


def project_label(p: dict, show_target: bool = False) -> str:
    meta = " · ".join(x for x in (p.get("role"), p.get("period"), p.get("target_role") if show_target else "") if x)
    return f"**{p['name']}** · {p.get('company') or '个人项目'}" + (f"　:gray[{meta}]" if meta else "")


def render_library():
    items = db.list_projects()
    strengths = db.list_strengths()
    if not items and not strengths:
        st.info("项目库还是空的。在「生成」里生成项目描述后点「保存到项目库」。")
    else:
        with st.container(border=True):
            f1, f2 = st.columns([4, 1.3], vertical_alignment="bottom")
            roles = list(dict.fromkeys([*ROLES, *(p["target_role"] for p in items)]))
            pick = f1.segmented_control("目标岗位", ["全部", *roles], default="全部", key="lib_role") or "全部"
            view = items if pick == "全部" else [p for p in items if p["target_role"] == pick]
            view_s = strengths if pick == "全部" else {k: v for k, v in strengths.items() if k == pick}
            f2.download_button("导出全部 Markdown", projects.library_markdown(view, view_s).encode("utf-8"),
                               file_name="项目库.md", mime="text/markdown", width="stretch", key="dl_lib",
                               disabled=not view and not view_s)
            for r, xs in view_s.items():
                with st.expander(f"**核心优势** · {r}", expanded=False):
                    st.markdown("\n".join(f"- {x}" for x in xs))
            st.markdown(f"###### 项目（{len(view)}）")
            if not view:
                st.caption("这个目标岗位下还没有项目。")
            for p in view:
                with st.expander(project_label(p, show_target=pick == "全部"), expanded=False):
                    st.markdown("\n".join(f"- {b}" for b in p["bullets"].splitlines() if b.strip()) or "（没有要点）")
                    st.caption(f"目标岗位：{p['target_role']} · 更新于 {p['updated_at'][:16].replace('T', ' ')}")
                    d1, d2, _ = st.columns([1.2, 1, 3])
                    d1.download_button("导出 Markdown", "\n".join(projects.project_markdown(p)).encode("utf-8"),
                                       file_name=f"{projects.safe_name(p['name'])}.md", mime="text/markdown",
                                       width="stretch", key=f"dl_p_{p['id']}")
                    with d2.popover("删除", width="stretch"):
                        st.caption("从项目库删除这个项目，不可恢复")
                        if st.button("确认删除", type="primary", key=f"del_p_{p['id']}"):
                            db.delete_project(p["id"])
                            st.rerun()

    versions = projects.list_versions()
    if versions:
        with st.expander(f"以前保存的简历版本（resumes 文件夹里的 {len(versions)} 个 .md，只读）"):
            names = {p.name: p for p in versions}
            path = names[st.selectbox("简历版本", list(names))]
            text = path.read_text("utf-8")
            for block in projects.split_markdown(text):
                if block["kind"] == "md":
                    st.markdown(block["text"])
                    continue
                st.markdown(block["title"])
                for item in block["items"]:
                    with st.expander(project_label(item)):
                        st.markdown(item["body"] or "（没有要点）")
            st.download_button("导出 Markdown", text.encode("utf-8"), file_name=path.name, mime="text/markdown",
                               key="dl_saved")


tab_gen, tab_lib, tab_map = st.tabs(["🧾 生成", "📚 项目库", "🧩 后缀 → 技能"])

# ---------- 生成 ----------
with tab_gen:
    with st.container(border=True):
        st.markdown("##### 1. 选择项目文件夹")
        c1, c2, c3 = st.columns([6, 1.2, 1.2], vertical_alignment="bottom")
        c1.text_input("文件夹路径", key="proj_folder", placeholder=r"例：D:\工作归档\某项目",
                      help="可以直接粘贴资源管理器地址栏里的路径。路径只在本次使用，不会写进代码。")
        c2.button("📁 浏览…", on_click=pick_folder, width="stretch")
        c3.button("扫描", type="primary", on_click=do_scan, width="stretch",
                  disabled=not ss.get("proj_folder", "").strip())
        for k in ("pick_error", "scan_error"):
            if ss.get(k):
                st.error(ss.pop(k))

    files: pd.DataFrame | None = ss.get("proj_files")
    if files is None:
        st.info("扫描后会列出文件夹里的交付物（.py / .sql / .xlsx / .pbix / .ipynb / 文档等），按后缀推断用到的技能。")
    elif files.empty:
        st.warning("这个文件夹里没有找到文件。")
    else:
        stat = projects.stats(files)
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("文件数", stat["total"])
        m2.metric("能读取内容", int(files["readable"].sum()))
        m3.metric("推断出的技能", len(stat["by_skill"]))
        m4.metric("文件时间", f"{stat['date_range'][0][:7]} ~ {stat['date_range'][1][:7]}")
        if len(files) >= projects.MAX_FILES:
            st.warning(f"文件太多，只扫描了前 {projects.MAX_FILES} 个，建议选更具体的子文件夹。")

        left, right = st.columns([3, 2], gap="medium")
        with left.container(border=True):
            st.markdown("##### 技能分布（按文件后缀）")
            if stat["by_skill"]:
                st.bar_chart(pd.Series(stat["by_skill"], name="文件数"), horizontal=True, height=220,
                             color=ui.PRIMARY)
            else:
                st.caption("没有能对应到技能的后缀，可以在「后缀 → 技能」里补充。")
        with right.container(border=True):
            st.markdown("##### 公司")
            share = ss.get("proj_share", 0)
            st.text_input("在哪家公司做的", key="proj_company", placeholder="推断不出来就手动填，可以留空")
            if ss.get("proj_company") and share:
                st.caption(f"根据文件名推断：{share:.0%} 的文件名里带有这个名称，不对可以改。")
            elif not share:
                st.caption("文件名里没有占多数的公司名，推断不出来。")
            st.caption("子文件夹：" + "、".join(f"{k}（{v}）" for k, v in stat["by_folder"].items()))

        with st.container(border=True):
            st.markdown("##### 2. 勾选你自己做的文件")
            st.caption("AI 只会根据勾选的文件和你的说明来写。只负责一部分的项目，只勾你做的那部分；"
                       "「说明」列可以写这个文件里你具体做了什么。")
            base = ss["proj_files"]
            cfg = {
                "mine": st.column_config.CheckboxColumn("我做的", width="small"),
                "path": st.column_config.TextColumn("文件", disabled=True, width="medium"),
                "skill": st.column_config.TextColumn("技能", disabled=True, width="small"),
                "size_kb": st.column_config.NumberColumn("大小 KB", disabled=True, width="small"),
                "modified": st.column_config.TextColumn("修改日期", disabled=True),
                "readable": st.column_config.CheckboxColumn("可读内容", disabled=True, width="small"),
                "note": st.column_config.TextColumn("说明（可选）", width="medium"),
            }
            edited = st.data_editor(base, column_config=cfg, column_order=list(cfg), hide_index=True,
                                    width="stretch", height=min(420, 38 + 35 * len(base)),
                                    key=f"files_{ss.get('files_gen', 0)}")
            b1, b2, b3, b4 = st.columns([3, 1.3, 1, 1], vertical_alignment="bottom")
            folders_pick = b1.multiselect("按子文件夹批量勾选", sorted(base["folder"].unique()), placeholder="选子文件夹")
            b2.button("勾选这些文件夹", disabled=not folders_pick, width="stretch",
                      on_click=set_mine, args=(edited, True, folders_pick))
            b3.button("全选", width="stretch", on_click=set_mine, args=(edited, True))
            b4.button("全不选", width="stretch", on_click=set_mine, args=(edited, False))

        mine = edited[edited["mine"]].drop(columns=["mine"])
        with st.container(border=True):
            st.markdown("##### 3. 目标岗位和你的职责")
            g1, g2 = st.columns([1, 2], gap="medium")
            role = g1.radio("目标岗位", ROLES, key="proj_role")
            thinking = g1.checkbox("深度思考（更慢、更费 token）", value=False)
            notes = g2.text_area(
                "你在这些项目里的职责", key="proj_notes", height=150,
                placeholder="例：我是执行者，负责用户增长分析里的 SQL 取数和月度看板；问答助手只做了效果评测部分。\n"
                            "可以写项目背景、时间、合作方式，有数字成果也可以写上（AI 不会自己编数字）。")
            if mine.empty:
                st.warning("先在上面勾选你做过的文件。")
            prompt, usage = projects.build_prompt(ss["proj_root"], mine, role, ss.get("proj_company", ""), notes) \
                if not mine.empty else ("", {})
            if usage:
                st.caption(f"已勾选 {usage['files']} 个文件：{usage['summarized']} 个抽取了内容摘要，"
                           f"共列出 {usage['listed']} 个" + (f"，{usage['omitted']} 个因篇幅省略" if usage["omitted"] else "")
                           + f"；prompt 约 {usage['chars']} 字")
                with st.expander("查看发给模型的内容"):
                    st.code(prompt, language="markdown", wrap_lines=True)
            if st.button("✨ 生成项目描述和核心优势", type="primary", disabled=mine.empty):
                with st.spinner("生成中…（深度思考模式可能要一两分钟）"):
                    try:
                        result = projects.generate(prompt, thinking=thinking)
                        ss["proj_result"] = {"result": result, "role": role}
                        ss["result_gen"] = ss.get("result_gen", 0) + 1
                    except Exception as e:  # noqa: BLE001
                        st.error(f"生成失败：{e}（可以去「模型设置」测试连接）")

        res = ss.get("proj_result")
        if res:
            render_result(res)

# ---------- 项目库 ----------
with tab_lib:
    render_library()

# ---------- 后缀 → 技能 ----------
with tab_map:
    with st.container(border=True):
        st.markdown("##### 文件后缀对应的技能")
        st.caption(f"扫描时按这张表推断技能，可以增删改，保存在 {projects.SKILL_MAP_PATH}（改完重新扫描生效）")
        smap = projects.load_skill_map()
        map_df = pd.DataFrame({"ext": list(smap), "skill": list(smap.values())})
        edited_map = st.data_editor(
            map_df, num_rows="dynamic", hide_index=True, width="stretch", key="skill_map",
            column_config={"ext": st.column_config.TextColumn("后缀（如 .py）", required=True),
                           "skill": st.column_config.TextColumn("技能", required=True)})
        k1, k2, _ = st.columns([1, 1, 3])
        if k1.button("保存", type="primary", width="stretch"):
            projects.save_skill_map(dict(zip(edited_map["ext"], edited_map["skill"])))
            st.toast("已保存")
            st.rerun()
        if k2.button("恢复默认", width="stretch"):
            projects.SKILL_MAP_PATH.unlink(missing_ok=True)
            st.rerun()
