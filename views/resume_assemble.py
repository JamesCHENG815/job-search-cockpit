"""组装简历：按 JD 推荐项目 + 匹配度；个人信息 / 教育 / 工作经历 + 从项目库挑项目，生成一页 Word 简历"""
from job_agent import resume_ui, ui

ui.setup()
ui.page_header("📄 组装简历", "可以先给一份 JD 推荐项目、看匹配度；填好个人信息、教育和工作经历，从项目库挑项目，生成一页 Word 简历")
resume_ui.render_assemble()
