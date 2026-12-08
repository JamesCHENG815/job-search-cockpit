"""面试官人设：通用人设（代码里）只读可复制；本地人设（data/interview_personas.json，不进 git）可编辑"""
import pandas as pd
import streamlit as st

from job_agent import interview, ui
from job_agent import interview_ui as iu

ss = st.session_state
ui.setup()
ui.page_header("🧑‍💼 面试官人设", "面试官怎么出题、怎么追问、怎么打分，都由这些字段拼成 system prompt")

st.info("💡 带具体公司名的人设只存在本机 `data/interview_personas.json`（不进 git）。"
        "面完一场真实面试后，把记得的**面试题原话、面试官的追问习惯和风格**补进「补充：真实面试题 / 面试官风格」，"
        "模拟面试会优先照着问。", icon=None)

opts = iu.persona_options()
if "pe_next" in ss:  # 保存 / 删除后要切到的人设（控件渲染后不能再改它的 key，只能下一轮先设好）
    nxt = ss.pop("pe_next")
    ss["pe_pick"] = nxt if nxt in opts else list(opts)[0]
name = st.selectbox("选择人设", list(opts), key="pe_pick", help="📌 本地人设；其他是内置的通用人设")
base = opts[name]
gen = ss.get("pe_gen", 0)

with st.container(border=True):
    if base["local"]:
        st.markdown("##### ✏️ 编辑本地人设")
    else:
        st.markdown("##### 📋 通用人设（内置）")
        st.caption("通用人设不能直接改：改完点「另存为本地人设」，建议在名称里写上目标公司，例如「示例外企 · 数据分析业务面」。")
    k = f"{gen}_{name}"
    with st.form(f"pe_form_{k}", border=False):
        a, b = st.columns([3, 1])
        vals = {"name": a.text_input("人设名称", base["name"] if base["local"] else f"{base['name']}（我的）"),
                "target_role": b.selectbox("目标岗位", ["数据分析师", "AI 应用工程师"],
                                           index=0 if base.get("target_role") != "AI 应用工程师" else 1)}
        vals["company"] = st.text_area("公司类型和业务", base.get("company", ""), height=90)
        vals["interviewer"] = st.text_area("面试官角色", base.get("interviewer", ""), height=70)
        x, y = st.columns(2)
        vals["focus"] = x.text_area("考察重点", base.get("focus", ""), height=220)
        vals["structure"] = y.text_area("题型和轮次结构（一行一个环节，按顺序问）", base.get("structure", ""), height=220)
        vals["followup"] = st.text_area("追问风格", base.get("followup", ""), height=120)
        vals["extra"] = st.text_area(
            "补充：真实面试题 / 面试官风格（可选，填了会优先参考）", base.get("extra", ""), height=120,
            placeholder="例：\n- 一面问过：用 SQL 算每个品牌近 30 天的复购率\n- 面试官会让你用英文讲项目，然后连续追问数字口径")
        st.markdown("###### 评分维度和权重")
        st.caption("权重加起来不必正好是 100，会按比例换算；删一行：选中行左侧后按 Delete")
        sc = pd.DataFrame(base.get("scoring") or [], columns=["name", "weight", "desc"])
        sc_new = st.data_editor(sc, num_rows="dynamic", hide_index=True, width="stretch", column_config={
            "name": st.column_config.TextColumn("维度", required=True),
            "weight": st.column_config.NumberColumn("权重", min_value=0, max_value=100, step=1),
            "desc": st.column_config.TextColumn("看什么", width="large")})
        label = "💾 保存" if base["local"] else "💾 另存为本地人设"
        if st.form_submit_button(label, type="primary"):
            vals["scoring"] = sc_new.to_dict("records")
            try:
                if base["local"] and vals["name"] != base["name"]:
                    interview.delete_local(base["name"])  # 改名
                interview.upsert_local(vals)
            except ValueError as e:
                st.error(str(e))
            else:
                ss["pe_gen"] = gen + 1
                ss["pe_next"] = "📌 " + vals["name"].strip()
                st.toast(f"已保存：{vals['name']}")
                st.rerun()

    if base["local"]:
        with st.popover("删除这个本地人设"):
            st.caption("从 data/interview_personas.json 里删除，不可恢复")
            if st.button("确认删除", type="primary"):
                interview.delete_local(base["name"])
                ss["pe_next"] = ""
                st.rerun()

with st.expander("预览拼出来的 system prompt"):
    st.code(interview.system_prompt(base, "（这里会放 JD）", "（这里会放简历）"), language="markdown")
