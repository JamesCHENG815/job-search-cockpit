# 求职 Agent

本地运行的求职助手，Streamlit 网页界面，面向 **数据分析师** 和 **AI 应用工程师** 两个方向的求职。

| 模块 | 状态 |
|---|---|
| 📊 概览：今日动态、接下来的面试、面试进度、转化漏斗、按简历版本/渠道的进面率 | ✅ 可用 |
| 📮 投递管理：JD 截图识别、投递列表筛选导出、导入 Excel | ✅ 可用 |
| 📅 面试日程：记录面试时间、未来 7 天提醒 | ✅ 可用 |
| 📝 简历：生成项目描述（扫描项目文件夹）/ 项目库 / 组装简历导出 Word / 后缀 → 技能 | ✅ 可用 |
| 🎤 面试：AI 模拟面试（可编辑的面试官人设、多轮追问、按维度评分）/ 面试官人设 / 面试记录 | ✅ 可用 |

## 第一次运行（Windows）

1. 安装 uv（已装过可跳过），在 PowerShell 里执行：
   ```powershell
   powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
   ```
   装完关掉 PowerShell 再重新打开。

2. 进入项目、安装依赖：
   ```powershell
   cd D:\job-agent
   uv sync
   ```

3. 配置模型：把 `.env.example` 复制一份，命名为 `.env`，填写：
   - 用 DeepSeek：`LLM_PROVIDER=deepseek`，`LLM_API_KEY=你的key`
   - 用通义千问：`LLM_PROVIDER=qwen`，`LLM_API_KEY=你的key`
   - 用本地 Ollama：`LLM_PROVIDER=ollama`，`LLM_MODEL=` 填 `ollama list` 里显示的模型名

   不配置也能用投递追踪，只是「AI 识别 JD」功能用不了。

4. 启动：
   ```powershell
   uv run streamlit run app.py
   ```
   浏览器会自动打开 http://localhost:8501 。

## 用法

- **新增投递**：可以上传 JD 截图点「识别截图」，或把 JD 文字粘进去点「AI 识别」，自动填公司、岗位、城市，核心要求会写进备注。截图更费额度，也需要能看图的模型（通义千问可以，DeepSeek 不行）。
- **生成项目描述**（左侧「简历」分组）：输入（或点「浏览…」选）一个工作项目的归档文件夹并扫描，勾选你自己做的文件（可以给文件写说明），写上你的职责，选目标岗位（数据分析师 / AI 应用工程师）后生成。AI 只按你勾选的内容写，缺的数字会标成「[待补充：…]」。逐个项目改好后点「保存到项目库」（同名项目、同目标岗位会直接更新），在「项目库」页面里按岗位查看、删除、导出 Markdown。文件后缀对应什么技能，可以在「后缀 → 技能」页面里改。生成的结果切到别的页面再回来不会丢。
- **组装简历（Word）**：在「组装简历」页面里填个人信息、教育经历、工作经历（只存在本机 `data/` 数据库里，填一次下次自动带出），再勾选要放进去的教育/工作、从项目库挑项目（建议 2 个，按选择的先后排序）、选核心优势和技能，点「生成 Word 简历」下载 .docx（一页、微软雅黑）。以前存在 `resumes/` 里的 .md 会在「项目库」页面底部逐条列出项目，点「导入项目库」就能选来用。
- **AI 模拟面试**（左侧「面试」分组）：上传投递公司的 JD（截图可以多张，也可以是 PDF / Word / 文本，点「识别 JD」自动填公司、岗位和 JD 原文，能自动关联到同公司的投递记录）和你的简历（PDF / Word / Markdown / 文本），再选一种面试逻辑，点「开始面试」。JD 和简历都有了才能开始；不想上传也可以从投递记录里选 JD、从项目库拼简历或直接粘贴。面试官以 JD 里这家公司的身份面试，按选的面试逻辑出题、追问、打分（逻辑参照里的公司名不会出现在面试里）。面试官先自我介绍、请你自我介绍，然后一次问一个问题；回答没有数字、没讲清自己做了什么、口径不清时会追问。随时可以点「结束并评分」：每个评分维度给分和理由，列出答得好的地方和问题，给 2–3 个可以直接改着用的回答示范。每一轮都会自动保存，「面试记录」里能查看、继续没面完的、删除。
- **面试官人设**：内置了几位通用面试官（外企 4A / 营销传播集团 · 数据分析、互联网 / 电商 · 数据分析、互联网 · AI 应用工程师），字段有公司类型和业务、面试官角色、考察重点、题型和轮次结构、追问风格、评分维度和权重，拼成面试官的 system prompt（页面底部可以预览）。内置的不能直接改，点「另存为本地人设」后再改；带具体公司名的人设只存在本机 `data/interview_personas.json`（不进 git）。面过真实面试后，把记得的题目和面试官风格补进「补充：真实面试题 / 面试官风格」，模拟面试会优先照着问。
- **简历版本**：把每版简历放进 `resumes/` 文件夹，新增时可以直接选；统计页会按版本算进面率，看哪版效果好。
- **导入已有表格**：「导入 Excel」里上传自己记的 .xlsx / .csv，系统会猜每列对应什么，不对可以改，预览没问题再导入。也可以先下载导入模板照着填。
- **面试日程**：约到面试后在「面试日程」里记下环节和时间，「概览」会提醒未来 7 天的面试。
- **深色模式**：跟随系统，也可以在右上角菜单 → Settings 里切换。
- **导出**：在投递列表里筛选好，点「导出 Excel」或「导出 CSV」，导出的就是筛出来的那些。
- **更新进度**：在列表里直接勾笔试/一面/二面、改状态，然后点「保存修改」。
- **待办提醒**：填了「下一步日期」，到期后列表顶部会提醒。
- 数据存在 `data/jobs.db`，可以在列表页导出 CSV（Excel 能直接打开）。

## 目录

```
app.py                入口，页面导航
views/dashboard.py    概览
views/applications.py 投递管理
views/interviews.py   面试日程
views/resume_generate.py 生成项目描述
views/resume_library.py 项目库
views/resume_assemble.py 组装简历（导出 Word）
views/skill_map.py    后缀 → 技能
views/mock_interview.py AI 模拟面试（选 JD / 简历 / 面试官 → 对话 → 评分）
views/mock_personas.py 面试官人设
views/mock_history.py 面试记录
views/settings.py     模型设置 / 测试连接
src/job_agent/ui.py   页面共用的样式和组件
.streamlit/config.toml  界面主题
src/job_agent/db.py   数据库（SQLite）
src/job_agent/llm.py  大模型调用（云端 API / Ollama 统一接口）
src/job_agent/resume_ui.py  「简历」分组四个页面的界面逻辑（页面文件只调这里的 render_*）
src/job_agent/projects.py  项目文件夹扫描、技能推断、简历生成
src/job_agent/resume_docx.py  生成 Word 简历（python-docx）
src/job_agent/interview.py  模拟面试：通用人设、本地人设读写、拼 system prompt、对话、评分
src/job_agent/interview_ui.py  「面试」分组三个页面共用的界面逻辑
data/               数据库文件、本地配置、本地面试官人设（不进 git）
resumes/            简历文件（不进 git）
```
