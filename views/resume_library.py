"""项目库：按目标岗位查看、导出、删除保存的项目和核心优势；以前存的 resumes/*.md 可以导入"""
from job_agent.i18n import t
from job_agent import resume_ui, ui

ui.setup()
ui.page_header(t("📚 项目库"), t("生成后保存的项目描述和核心优势，按目标岗位筛选、导出 Markdown"))
resume_ui.render_library()
