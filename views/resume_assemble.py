"""组装简历：个人信息 / 教育 / 工作经历 + 从项目库挑项目，生成一页 Word 简历（「JD 匹配」页选好的会带过来）"""
from job_agent.i18n import t
from job_agent import resume_ui, ui

ui.setup()
ui.page_header(t("📄 组装简历"), t("填好个人信息、教育和工作经历，从项目库挑项目，生成一页 Word 简历下载"))
resume_ui.render_assemble()
