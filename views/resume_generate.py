"""生成项目描述：选项目文件夹 → 勾选自己做的文件 → 按目标岗位生成项目描述和核心优势 → 存进项目库"""
from job_agent.i18n import t
from job_agent import resume_ui, ui

ui.setup()
ui.page_header(t("✨ 生成项目描述"), t("选一个项目文件夹，勾选你自己做的文件，按目标岗位生成项目描述和核心优势，存进项目库"))
resume_ui.render_generate()
