"""后缀 → 技能：扫描项目文件夹时按文件后缀推断技能的映射表；检索用的同义词表"""
from job_agent.i18n import t
from job_agent import resume_ui, ui

ui.setup()
ui.page_header(t("🧩 后缀 → 技能"), t("扫描项目文件夹时按后缀推断技能；生成项目描述时按同义词表找相关文件"))
resume_ui.render_skill_map()
