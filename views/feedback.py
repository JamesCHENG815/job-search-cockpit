"""意见反馈：填好问题 / 建议，生成一条预填好的 GitHub Issue，点按钮去 GitHub 提交（应用本身不发送任何数据）"""
import platform
import re
import sys
from pathlib import Path
from urllib.parse import quote

import streamlit as st

from job_agent import llm, paths, ui
from job_agent.i18n import t

ISSUE_URL = "https://github.com/JamesCHENG815/job-search-cockpit/issues/new"
MAX_URL = 7000  # 浏览器 / GitHub 对网址长度有限制，超出的部分让用户自己粘贴
KINDS = {"🐞 问题 / Bug": "问题", "💡 功能建议": "建议", "💬 其他": "其他"}
PAGES = ["（不确定 / 不涉及）", "概览 · 求职助手", "投递管理", "面试日程", "生成项目描述", "项目库", "JD 匹配",
         "组装简历", "后缀 → 技能", "AI 模拟面试", "面试记录", "面试录音复盘", "模型设置", "额度监控"]


def app_version() -> str:
    m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', (Path(__file__).parents[1] / "pyproject.toml").read_text("utf-8"))
    return m.group(1) if m else t("未知")


def env_info() -> str:
    """运行环境：只有版本、系统和模型名，不含 Key、地址、任何个人数据"""
    s = llm.settings()
    return "\n".join([
        t("- 版本：{v}", v=app_version()),
        t("- 系统：{v}", v=f"{platform.system()} {platform.release()}"),
        t("- Python：{py}，Streamlit：{st}", py=sys.version.split()[0], st=st.__version__),
        t("- 模型服务：{v}", v=f"{s['provider']} / {s['model'] or t('未配置')}"),
        t("- 模式：{v}", v=t("多用户") if paths.MULTIUSER else t("本机")),
    ])


def issue_body(kind: str, page: str, content: str, steps: str, env: bool) -> str:
    parts = [t("**类型**：{v}", v=t(kind))]
    if page != PAGES[0]:
        parts.append(t("**页面**：{v}", v=t(page)))
    parts += ["", "### " + t("描述"), content.strip()]
    if steps.strip():
        parts += ["", "### " + t("怎么出现的 / 期望的效果"), steps.strip()]
    if env:
        parts += ["", "### " + t("运行环境"), env_info()]
    return "\n".join(parts)


def issue_link(title: str, body: str) -> tuple[str, bool]:
    """返回 (网址, 正文是否因为太长被截断)"""
    url = f"{ISSUE_URL}?title={quote(title)}&body={quote(body)}"
    if len(url) <= MAX_URL:
        return url, False
    note = "\n\n" + t("（内容太长，剩下的部分请从应用里复制粘贴到这里）")
    keep = len(body)
    while keep > 0 and len(f"{ISSUE_URL}?title={quote(title)}&body={quote(body[:keep] + note)}") > MAX_URL:
        keep -= 200
    return f"{ISSUE_URL}?title={quote(title)}&body={quote(body[:max(keep, 0)] + note)}", True


ui.setup()
ui.page_header("💬 " + t("意见反馈"), t("遇到问题、想要新功能，都可以告诉我：填好下面的内容，点按钮到 GitHub 提交"))

with st.container(border=True):
    st.markdown("##### " + t("写反馈"))
    c1, c2 = st.columns([1, 1])
    kind_label = c1.radio(t("类型"), list(KINDS), horizontal=True, key="fb_kind", format_func=t)
    page = c2.selectbox(t("和哪个页面有关"), PAGES, key="fb_page", format_func=t)
    title = st.text_input(t("一句话概括"), key="fb_title", max_chars=80,
                          placeholder=t("比如：JD 截图识别后城市没填上 / 希望投递列表能按城市筛选"))
    content = st.text_area(t("详细说说"), key="fb_content", height=140,
                           placeholder=t("遇到了什么问题，或者想要什么功能、为什么需要它"))
    steps = st.text_area(t("怎么出现的 / 期望的效果（可选）"), key="fb_steps", height=90,
                         placeholder=t("问题：做了哪几步之后出现的，报错信息是什么\n建议：希望它变成什么样"))
    with_env = st.checkbox(t("附上运行环境（版本、系统、模型服务商；不含 API Key 和任何个人数据）"), value=True, key="fb_env")
    st.caption(":orange[" + t("GitHub 上的反馈所有人都能看到：不要写 API Key、手机号、邮箱，也不要贴含真实公司名或个人信息的截图。") + "]")

    ready = bool(title.strip() and content.strip())
    if not ready:
        st.caption(t("写好「一句话概括」和「详细说说」后，就能提交。"))
    kind = t(KINDS[kind_label])
    body = issue_body(kind_label, page, content, steps, with_env) if ready else ""
    url, cut = issue_link(f"[{kind}] {title.strip()}", body) if ready else (ISSUE_URL, False)
    st.link_button(t("到 GitHub 提交反馈"), url, type="primary", icon=":material/open_in_new:", disabled=not ready)
    if cut:
        st.caption(":orange[" + t("内容比较长，网址里只带了前面一部分，提交时把下面的全文粘贴进去。") + "]")

if ready:
    with st.expander(t("预览 / 复制全文"), expanded=cut):
        st.caption(t("没有 GitHub 账号的话，可以复制这段文字，通过你看到这个项目的渠道（小红书、B 站等）私信给我。"))
        st.code(f"[{kind}] {title.strip()}\n\n{body}", language="markdown", wrap_lines=True)

with st.container(border=True):
    st.markdown("##### " + t("说明"))
    st.markdown(t(
        "- 点按钮会在浏览器里打开 GitHub 的新建 Issue 页面，内容已经填好，确认后点 **Create** 才会提交；"
        "应用本身不会发送任何数据。\n"
        "- 提交需要登录 GitHub 账号（免费注册）。\n"
        "- 也可以直接打开 [GitHub Issues]({url}) 查看别人提过的问题，有相同的就点个 👍。",
        url=ISSUE_URL.rsplit("/", 1)[0]))
