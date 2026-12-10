import streamlit as st

from job_agent import llm, ui

ui.setup()
ui.page_header("⚙️ 模型设置", "改项目根目录下的 .env 切换模型，保存后刷新本页")

s = llm.settings()
key = s["api_key"]
masked = (key[:4] + "****" + key[-4:]) if len(key) > 8 else ("已填写" if key else "未填写")

st.markdown(
    f"""
| 项目 | 当前值 |
|---|---|
| LLM_PROVIDER | `{s['provider']}` |
| LLM_MODEL | `{s['model']}` |
| LLM_BASE_URL | `{s['base_url']}` |
| LLM_API_KEY | `{masked}` |
"""
)
st.caption(f"修改项目根目录下的 `.env` 文件即可切换模型（{llm.ENV_PATH}），保存后刷新本页。")

if st.button("测试连接"):
    with st.spinner("正在调用模型…"):
        try:
            reply = llm.chat([{"role": "user", "content": "用一句话回复：连接成功"}], task="模型设置·测试连接")
            st.success(f"模型回复：{reply}")
        except Exception as e:  # noqa: BLE001
            st.error(f"调用失败：{e}")
