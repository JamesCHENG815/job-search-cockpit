"""模型设置：选模型服务（预设）、每项能力分别设模型、逐项检测。保存写进 .env，马上生效"""
import html

import pandas as pd
import streamlit as st

from job_agent import llm, paths, ui
from job_agent.i18n import t

ui.setup()
ui.page_header("⚙️ " + t("模型设置"), t("选一家模型服务，对话 / 看图 / 录音转写 / 向量四项能力可以分别设置；保存后马上生效"))

ss = st.session_state
s = llm.settings()
CAPS = {  # 能力 → (显示名, .env 键, settings 里的键, 用在哪, 关掉后怎样)
    "vision": (t("看图"), "LLM_VISION_MODEL", "vision_model", t("识别 JD 截图"),
               t("只能粘贴 JD 文字或传 PDF / Word")),
    "asr": (t("录音转写"), "LLM_ASR_MODEL", "asr_model", t("面试录音复盘"), t("只能上传转写好的文字稿")),
    "embed": (t("向量"), "LLM_EMBED_MODEL", "embed_model", t("生成项目描述的检索、JD 匹配"),
              t("只用关键词检索，换了说法的内容可能找不到")),
}


def masked(key: str) -> str:
    return (key[:4] + "****" + key[-4:]) if len(key) > 8 else (t("已填写") if key else t("未填写"))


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
    st.markdown("##### 📋 " + t("当前配置"))
    rows = [{t("能力"): t("对话"), t("模型"): s["model"], t("状态"): t("已开"), t("用在哪"): t("所有 AI 功能")}]
    for cap, (name, _, key, where, _off) in CAPS.items():
        model = (s[key] or t("同对话模型（{m}）", m=s["model"])) if cap == "vision" else s[key]
        rows.append({t("能力"): name, t("模型"): model if caps[cap] else "—",
                     t("状态"): t("已开") if caps[cap] else t("没开"), t("用在哪"): where})
    for r, cap in zip(rows, ["chat", *CAPS]):
        c = checks.get(cap)
        r[t("检测")] = f"{ICON[c['status']]} {c['msg']}" if c else t("还没检测")
    st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch")
    st.caption(t("服务：{p}　｜　接口：{url}　｜　API Key：{key}",
                 p=html.escape(t(llm.PRESETS.get(s["provider"], {}).get("label", s["provider"]))),
                 url=html.escape(s["base_url"] or t("（未填）")), key=masked(s["api_key"])))

# ---------- 修改 ----------
with st.container(border=True):
    st.markdown("##### 🔧 " + t("选择模型服务"))
    st.segmented_control(t("服务"), list(llm.presets()), format_func=lambda k: t(llm.PRESETS[k]["label"]),
                         key="ms_provider", on_change=apply_preset, label_visibility="collapsed")
    provider = ss.get("ms_provider") or "custom"
    p = llm.PRESETS[provider]
    label = t(p["label"])
    st.caption(t(p["note"]) + ("　[" + t("去申请 API Key ↗") + f"]({p['key_url']})" if p["key_url"] else ""))
    c1, c2 = st.columns(2)
    c1.text_input(t("接口地址（Base URL）"), key="ms_base_url", placeholder="https://…/v1")
    have_key = llm.saved_key(provider)
    c2.text_input(t("{p} 的 API Key", p=label), key="ms_key", type="password",
                  help=t("每家服务的 Key 分开存，换服务不会把这家的 Key 发给别家"),
                  placeholder=t("已存：{key}，不改就留空", key=masked(have_key)) if have_key else
                  (t("Ollama 不用填") if provider == "ollama" else "sk-…"))
    st.text_input(t("对话模型（必填）"), key="ms_model",
                  help=t("所有 AI 功能都用它：识别 JD、生成项目描述、JD 匹配、模拟面试、评分…"))

    st.markdown(t("**其他能力**（不支持的就关掉，用到时会提示）"))
    for cap, (name, _, _, where, off_text) in CAPS.items():
        a, b = st.columns([1.2, 4], vertical_alignment="center")
        on = a.toggle(name, key=f"ms_{cap}_on", help=t("用在：{where}。关掉后：{off}", where=where, off=off_text))
        b.text_input(t("{name}模型", name=name), key=f"ms_{cap}", disabled=not on, label_visibility="collapsed",
                     placeholder=t("留空 = 用对话模型看图") if cap == "vision" else t("{name}模型名", name=name))
    st.caption(t("换了向量模型，之前算好的向量缓存用不上，第一次检索会重新算（花一次钱）。"))

    problems = []
    if not ss["ms_model"].strip():
        problems.append(t("对话模型不能为空"))
    if not ss["ms_base_url"].strip():
        problems.append(t("接口地址不能为空"))
    if not (ss["ms_key"].strip() or have_key) and provider != "ollama":
        problems.append(t("还没填 {p} 的 API Key", p=label))
    for cap in ("asr", "embed"):
        if ss[f"ms_{cap}_on"] and not ss[f"ms_{cap}"].strip():
            problems.append(t("开了{name}但没填模型名", name=CAPS[cap][0]))
    for m in problems:
        st.warning(m, icon="⚠️")

    if st.button(t("保存"), type="primary", disabled=bool(problems)):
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
        st.toast(t("已保存，马上生效；建议点下面的「检测全部」确认一下"))
        st.rerun()
    st.caption(t("保存在你自己的账号下，API Key 加密存储。") if paths.MULTIUSER else
               t("保存到 `{path}`（只改模型相关的几行）。", path=paths.env_path()))

# ---------- 检测 ----------
with st.container(border=True):
    st.markdown("##### 🩺 " + t("逐项检测"))
    st.caption(t("每项真的调一次接口（花费不到一分钱），检测的是已保存的配置。"
                 "看图：让模型说出一张红色图片的颜色；JSON：各功能都要模型返回 JSON，弱一些的模型容易出错。"))
    if st.button(t("检测全部")):
        res = {}
        bar = st.progress(0.0)
        for i, (cap, name) in enumerate(llm.CHECKS.items()):
            bar.progress(i / len(llm.CHECKS), text=t("检测{name}…", name=t(name)))
            res[cap] = llm.check(cap)
        bar.empty()
        ss["ms_checks"] = res
        st.rerun()
    if checks:
        st.dataframe(pd.DataFrame([{"": ICON[c["status"]], t("能力"): t(llm.CHECKS[cap]), t("模型"): c["model"] or "—",
                                    t("结果"): c["msg"], t("耗时（秒）"): round(c["ms"] / 1000, 1)}
                                   for cap, c in checks.items()]), hide_index=True, width="stretch")
        bad = [t(llm.CHECKS[k]) for k, c in checks.items() if c["status"] == "fail"]
        if bad:
            st.error(t("不能用：{names}。检查模型名和接口地址；这家不支持的话就把这项关掉。", names=t("、").join(bad)))
