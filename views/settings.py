"""模型设置：选模型服务（预设）、每项能力分别设模型、逐项检测。保存写进 .env，马上生效"""
import html

import pandas as pd
import streamlit as st

from job_agent import llm, paths, ui

ui.setup()
ui.page_header("⚙️ 模型设置", "选一家模型服务，对话 / 看图 / 录音转写 / 向量四项能力可以分别设置；保存后马上生效")

ss = st.session_state
s = llm.settings()
CAPS = {  # 能力 → (显示名, .env 键, settings 里的键, 用在哪, 关掉后怎样)
    "vision": ("看图", "LLM_VISION_MODEL", "vision_model", "识别 JD 截图",
               "只能粘贴 JD 文字或传 PDF / Word"),
    "asr": ("录音转写", "LLM_ASR_MODEL", "asr_model", "面试录音复盘", "只能上传转写好的文字稿"),
    "embed": ("向量", "LLM_EMBED_MODEL", "embed_model", "生成项目描述的检索、JD 匹配",
              "只用关键词检索，换了说法的内容可能找不到"),
}


def masked(key: str) -> str:
    return (key[:4] + "****" + key[-4:]) if len(key) > 8 else ("已填写" if key else "未填写")


def seed_from_settings() -> None:
    """第一次打开（或保存后）：控件的值取当前 .env"""
    ss["ms_provider"] = s["provider"] if s["provider"] in llm.presets() else "custom"
    ss["ms_base_url"] = s["base_url"]
    ss["ms_model"] = s["model"]
    ss["ms_key"] = ""
    ss["ms_vision_on"] = s["vision_on"]
    ss["ms_vision"] = s["vision_model"]
    for cap in ("asr", "embed"):
        ss[f"ms_{cap}_on"] = bool(s[CAPS[cap][2]])
        ss[f"ms_{cap}"] = s[CAPS[cap][2]]


def apply_preset() -> None:
    """换了预设：地址和各项模型填成这家的推荐值"""
    if not ss.get("ms_provider"):  # 再点一下已选中的会取消选中：当作没换
        ss["ms_provider"] = ss.get("_ms_last_provider", "custom")
        return
    ss["_ms_last_provider"] = ss["ms_provider"]
    p = llm.PRESETS[ss["ms_provider"]]
    ss["ms_base_url"], ss["ms_model"] = p["base_url"], p["model"]
    for cap in CAPS:
        v = p[cap]
        ss[f"ms_{cap}_on"] = v != llm.OFF
        ss[f"ms_{cap}"] = "" if v == llm.OFF else v


if "ms_provider" not in ss or ss.pop("ms_reseed", False):
    seed_from_settings()
    ss["_ms_last_provider"] = ss["ms_provider"]

# ---------- 当前状态 ----------
caps = llm.capabilities()
checks = ss.get("ms_checks", {})
ICON = {"ok": "✅", "warn": "🟡", "fail": "❌", "off": "⏸️"}
with st.container(border=True):
    st.markdown("##### 📋 当前配置")
    rows = [{"能力": "对话", "模型": s["model"], "状态": "已开", "用在哪": "所有 AI 功能"}]
    for cap, (name, _, key, where, _off) in CAPS.items():
        model = (s[key] or f"同对话模型（{s['model']}）") if cap == "vision" else s[key]
        rows.append({"能力": name, "模型": model if caps[cap] else "—", "状态": "已开" if caps[cap] else "没开",
                     "用在哪": where})
    for r, cap in zip(rows, ["chat", *CAPS]):
        c = checks.get(cap)
        r["检测"] = f"{ICON[c['status']]} {c['msg']}" if c else "还没检测"
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(f"服务：{html.escape(llm.PRESETS.get(s['provider'], {}).get('label', s['provider']))}　｜　"
               f"接口：{html.escape(s['base_url'] or '（未填）')}　｜　API Key：{masked(s['api_key'])}")

# ---------- 修改 ----------
with st.container(border=True):
    st.markdown("##### 🔧 选择模型服务")
    st.segmented_control("服务", list(llm.presets()), format_func=lambda k: llm.PRESETS[k]["label"],
                         key="ms_provider", on_change=apply_preset, label_visibility="collapsed")
    provider = ss.get("ms_provider") or "custom"
    p = llm.PRESETS[provider]
    st.caption(p["note"] + (f"　[去申请 API Key ↗]({p['key_url']})" if p["key_url"] else ""))
    c1, c2 = st.columns(2)
    c1.text_input("接口地址（Base URL）", key="ms_base_url", placeholder="https://…/v1")
    have_key = llm.saved_key(provider)
    c2.text_input(f"{p['label']} 的 API Key", key="ms_key", type="password",
                  help="每家服务的 Key 分开存，换服务不会把这家的 Key 发给别家",
                  placeholder=f"已存：{masked(have_key)}，不改就留空" if have_key else
                  ("Ollama 不用填" if provider == "ollama" else "sk-…"))
    st.text_input("对话模型（必填）", key="ms_model", help="所有 AI 功能都用它：识别 JD、生成项目描述、JD 匹配、模拟面试、评分…")

    st.markdown("**其他能力**（不支持的就关掉，用到时会提示）")
    for cap, (name, _, _, where, off_text) in CAPS.items():
        a, b = st.columns([1.2, 4], vertical_alignment="center")
        on = a.toggle(name, key=f"ms_{cap}_on", help=f"用在：{where}。关掉后：{off_text}")
        b.text_input(f"{name}模型", key=f"ms_{cap}", disabled=not on, label_visibility="collapsed",
                     placeholder="留空 = 用对话模型看图" if cap == "vision" else f"{name}模型名")
    st.caption("换了向量模型，之前算好的向量缓存用不上，第一次检索会重新算（花一次钱）。")

    problems = []
    if not ss["ms_model"].strip():
        problems.append("对话模型不能为空")
    if not ss["ms_base_url"].strip():
        problems.append("接口地址不能为空")
    if not (ss["ms_key"].strip() or have_key) and provider != "ollama":
        problems.append(f"还没填 {p['label']} 的 API Key")
    for cap in ("asr", "embed"):
        if ss[f"ms_{cap}_on"] and not ss[f"ms_{cap}"].strip():
            problems.append(f"开了{CAPS[cap][0]}但没填模型名")
    for m in problems:
        st.warning(m, icon="⚠️")

    if st.button("保存", type="primary", disabled=bool(problems)):
        values = {"LLM_PROVIDER": provider, "LLM_BASE_URL": ss["ms_base_url"], "LLM_MODEL": ss["ms_model"]}
        for cap, (_, env, _, _, _) in CAPS.items():
            values[env] = ss[f"ms_{cap}"].strip() if ss[f"ms_{cap}_on"] else llm.OFF
        try:
            llm.save_settings(values, ss["ms_key"])  # Key 没重填就不动原来的
        except RuntimeError as e:
            st.error(str(e))
            st.stop()
        ss["ms_reseed"] = True
        ss.pop("ms_checks", None)
        st.toast("已保存，马上生效；建议点下面的「检测全部」确认一下")
        st.rerun()
    st.caption("保存在你自己的账号下，API Key 加密存储。" if paths.MULTIUSER else
               f"保存到 `{paths.env_path()}`（只改模型相关的几行）。")

# ---------- 检测 ----------
with st.container(border=True):
    st.markdown("##### 🩺 逐项检测")
    st.caption("每项真的调一次接口（花费不到一分钱），检测的是已保存的配置。"
               "看图：让模型说出一张红色图片的颜色；JSON：各功能都要模型返回 JSON，弱一些的模型容易出错。")
    if st.button("检测全部"):
        res = {}
        bar = st.progress(0.0)
        for i, (cap, name) in enumerate(llm.CHECKS.items()):
            bar.progress(i / len(llm.CHECKS), text=f"检测{name}…")
            res[cap] = llm.check(cap)
        bar.empty()
        ss["ms_checks"] = res
        st.rerun()
    if checks:
        st.dataframe(pd.DataFrame([{"": ICON[c["status"]], "能力": llm.CHECKS[cap], "模型": c["model"] or "—",
                                    "结果": c["msg"], "耗时（秒）": round(c["ms"] / 1000, 1)}
                                   for cap, c in checks.items()]), hide_index=True, width="stretch")
        bad = [llm.CHECKS[k] for k, c in checks.items() if c["status"] == "fail"]
        if bad:
            st.error("不能用：" + "、".join(bad) + "。检查模型名和接口地址；这家不支持的话就把这项关掉。")
