# 求职 Agent

本地运行的求职助手，Streamlit 网页界面，面向 **数据分析师** 和 **AI 应用工程师** 两个方向的求职。

| 模块 | 状态 |
|---|---|
| 📊 概览：今日动态、接下来的面试、面试进度、转化漏斗、按简历版本/渠道的进面率 | ✅ 可用 |
| 📮 投递管理：JD 截图识别、投递列表筛选导出、导入 Excel | ✅ 可用 |
| 📅 面试日程：记录面试时间、未来 7 天提醒 | ✅ 可用 |
| 📝 简历：生成项目描述（扫描项目文件夹）/ 项目库 / JD 匹配（推荐项目、匹配度）/ 组装简历导出 Word / 后缀 → 技能 | ✅ 可用 |
| 🎤 面试：AI 模拟面试（上传 JD 和简历、多轮追问、按维度评分）/ 面试记录 / 面试录音复盘（分析表现、学习面试官的问法） | ✅ 可用 |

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
- **生成项目描述**（左侧「简历」分组）：输入（或点「浏览…」选）一个工作项目的归档文件夹并扫描，勾选你自己做的文件（可以给文件写说明），写上你的职责，选目标岗位（数据分析师 / AI 应用工程师）后生成。AI 只按你勾选的内容写，缺的数字会标成「[待补充：…]」。逐个项目改好后点「保存到项目库」（同名项目、同目标岗位会直接更新），在「项目库」页面里按岗位查看、删除、导出 Markdown。文件后缀对应什么技能，可以在「后缀 → 技能」页面里改。勾选的文件很多时，会按和岗位 / JD / 职责说明的相关程度挑材料：读文件全文，按结构切成片段（代码按函数、SQL 按语句、notebook 按单元格、文档按段落），用关键词（BM25）打分，配了向量模型时再加一路语义相似度一起排（千问默认用 text-embedding-v4，向量缓存在 `data/embeddings.db`，同一份文件只算一次；DeepSeek 没有向量接口，就只用关键词）；还会按同义词表把「留存 / retention」「看板 / dashboard」这类不同说法一起找，同义词表也在「后缀 → 技能」页面里改。生成的每一条都标出处（哪个文件、还是你写的职责说明），并逐条核对有没有依据。生成的结果切到别的页面再回来不会丢。
- **JD 匹配**（左侧「简历」分组）：选一条投递的 JD（或上传截图 / 粘贴），点「分析 JD」把它拆成一条条要求（必须 / 加分）。从项目库推荐最能覆盖这些要求的项目组合（照顾覆盖面，不会推荐两个讲同一件事的），项目会按推荐预先选好，可以改，也可以加上工作经历、核心优势和技能。下面会显示这份简历对 JD 的匹配度（必须项算 2 倍，只是参考分）、每条要求在简历里对应哪一条，以及 JD 里有、简历里没出现的关键词；可以点「AI 逐条核对」让模型再判一遍，缺的要求只给「如果做过，可以补充…」的建议，不会替你编经历。匹配在本地算（关键词 + 同义词 + 向量），只有拆 JD 和核对要调用模型。点「用这些去组装简历」，选好的内容会带到「组装简历」页，直接导出 Word。
- **组装简历（Word）**：在「组装简历」页面里填个人信息、教育经历、工作经历（只存在本机 `data/` 数据库里，填一次下次自动带出），再勾选要放进去的教育/工作、从项目库挑项目（建议 2 个，按选择的先后排序）、选核心优势和技能，点「生成 Word 简历」下载 .docx（一页、微软雅黑）。以前存在 `resumes/` 里的 .md 会在「项目库」页面底部逐条列出项目，点「导入项目库」就能选来用。
- **AI 模拟面试**（左侧「面试」分组）：上传投递公司的 JD（截图可以多张，也可以是 PDF / Word / 文本，点「识别 JD」自动填公司、岗位和 JD 原文，能自动关联到同公司的投递记录）和你的简历（PDF / Word / Markdown / 文本），点「开始面试」。JD 和简历都上传了才能开始。面试官以 JD 里这家公司的身份面试，先自我介绍、请你自我介绍，然后一次问一个问题；回答没有数字、没讲清自己做了什么、口径不清时会追问。随时可以点「结束并评分」：每个评分维度给分和理由，列出答得好的地方和问题，给 2–3 个可以直接改着用的回答示范。每一轮都会自动保存，「面试记录」里能查看、继续没面完的、删除。
- **面试录音复盘**：面完真实面试后，上传录音（mp3 / m4a / wav 等，需要本机装了 ffmpeg，用千问的 qwen3-asr-flash 转文字；也可以直接传转写好的 .txt / .srt / .docx），可以关联到投递记录、选是几面。会分析你这场的表现（打分、问题、回答示范），并总结这位面试官的出题顺序、追问方式和原题。总结出来的「面试逻辑」可以手改；下一次 AI 模拟面试会参考它（同公司的录音优先，最多 3 场），开始前可以关掉。
- **简历版本**：把每版简历放进 `resumes/` 文件夹，新增时可以直接选；统计页会按版本算进面率，看哪版效果好。
- **导入已有表格**：「导入 Excel」里上传自己记的 .xlsx / .csv，系统会猜每列对应什么，不对可以改，预览没问题再导入。也可以先下载导入模板照着填。
- **面试日程**：约到面试后在「面试日程」里记下环节和时间，「概览」会提醒未来 7 天的面试。笔试也可以记成一场，结果选「通过 / 未通过」，概览里的笔试通过率就按你记的算。
- **转化漏斗**（概览）：投递 → 业务一面 → 业务二面（三面 / 终面算在这里）→ HR 面 → Offer，每一层是「至少走到这一步」的投递数，旁边写着从上一步走到这一步的转化率。笔试单独一块：有几条笔试、通过 / 未通过 / 待结果各几条、笔试通过率，点「看是哪几条」列出具体投递。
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
views/jd_match.py      JD 匹配（推荐项目、匹配度、缺的关键词）
views/resume_assemble.py 组装简历（导出 Word）
views/skill_map.py    后缀 → 技能、检索同义词
views/mock_interview.py AI 模拟面试（选 JD / 简历 / 面试官 → 对话 → 评分）
views/mock_history.py 面试记录
views/recordings.py   面试录音复盘
views/settings.py     模型设置：选服务（千问 / DeepSeek / Ollama / 其他兼容接口），对话 / 看图 / 录音转写 / 向量分别设，逐项检测；写进 .env（JOB_AGENT_ENV 可指向测试文件）
views/usage.py        额度监控：每次调用 AI 的 tokens 和估算费用，按功能 / 每天 / 每月 / 模型看，可设单价和月预算
src/job_agent/ui.py   页面共用的样式和组件
.streamlit/config.toml  界面主题
src/job_agent/db.py   数据库（SQLite）
src/job_agent/llm.py  大模型调用（云端 API / Ollama 统一接口）
src/job_agent/paths.py  数据放在哪：本机模式用 data/；多用户模式（JOB_AGENT_MULTIUSER=1）每人一个目录
src/job_agent/auth.py  多用户模式的账号（注册、登录、锁定、改密码、注销）
views/login.py / views/account.py  登录注册页、账号与数据页（导出 / 删除）
Dockerfile / docker-compose.yml / DEPLOY.md  上线部署（见 DEPLOY.md）
src/job_agent/agent.py  求职助手（概览页）：工具定义（查投递 / 面试 / 待跟进 / JD 匹配 / 用量，新增改投递、记改面试、打开页面）、调用循环（最多 8 步）、写操作先确认
src/job_agent/agent_ui.py  求职助手的对话卡片
src/job_agent/usage.py  用量记录（llm_usage 表）、单价和预算（data/model_prices.json，测试时 JOB_AGENT_PRICES 指向临时文件）
src/job_agent/resume_ui.py  「简历」分组四个页面的界面逻辑（页面文件只调这里的 render_*）
src/job_agent/projects.py  项目文件夹扫描、技能推断、简历生成
src/job_agent/grounding.py  生成项目描述的检索（BM25 + 同义词 + 向量）和逐条核对
src/job_agent/jd_match.py  JD 匹配：拆要求、从项目库推荐项目、匹配度和缺的关键词
src/job_agent/resume_docx.py  生成 Word 简历（python-docx）
src/job_agent/interview.py  模拟面试：面试逻辑（内置 + 本地）、拼 system prompt、对话、评分
src/job_agent/recording.py  面试录音：切段转文字、分析表现、总结面试官的逻辑
src/job_agent/interview_ui.py  「面试」分组页面共用的界面逻辑
data/               数据库文件、本地配置、本地面试逻辑（不进 git）
resumes/            简历文件（不进 git）
```
