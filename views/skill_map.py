"""后缀 → 技能：扫描项目文件夹时按文件后缀推断技能的映射表"""
from job_agent import resume_ui, ui

ui.setup()
ui.page_header("🧩 后缀 → 技能", "扫描项目文件夹时，按这张表把文件后缀对应到技能")
resume_ui.render_skill_map()
