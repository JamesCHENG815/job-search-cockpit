"""JD 匹配：给一份 JD，拆成要求，从项目库推荐项目，看简历对 JD 的匹配度和缺的关键词，再带去组装简历"""
from job_agent.i18n import t
from job_agent import resume_ui, ui

ui.setup()
ui.page_header(t("🎯 JD 匹配"), t("给一份 JD：拆成一条条要求，从项目库推荐最匹配的项目，看简历覆盖了哪些、缺哪些关键词"))
resume_ui.render_jd_page()
