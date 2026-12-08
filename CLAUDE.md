# 求职 Agent

本地运行的求职助手，管理投递、生成简历、练习面试。界面和回复都用简体中文。

## 目标方向

面向两类岗位做求职辅助，新功能（简历写法、JD 匹配、模拟面试题型）都按这两个方向区分：

- **数据分析师**：SQL、Python（pandas）、Excel / BI（Tableau、Power BI）、指标体系、A/B 实验、业务分析与汇报
- **AI 应用工程师**：大模型 API 调用、Prompt 工程、RAG、Agent / 工具调用、效果评测、把模型能力做成可用的产品或服务

## 运行

```powershell
uv sync
uv run streamlit run app.py      # http://localhost:8501
```

模型配置在 `.env`（模板见 `.env.example`）：`LLM_PROVIDER=qwen | deepseek | ollama`，当前用阿里云百炼 `qwen3.7-plus`。

## 结构

```
app.py                入口，st.navigation 分组注册页面（新模块在这里加 st.Page）、侧边栏 logo
views/dashboard.py    概览：指标卡片、接下来的面试、每日动态、面试进度、转化漏斗、按简历版本/渠道
views/applications.py 投递管理：投递列表（筛选/编辑/导出）、新增投递（JD 截图/文字识别）、导入 Excel
views/interviews.py   面试日程：未来 7 天时间线、记一场面试、全部面试安排
views/settings.py     模型设置 / 测试连接
src/job_agent/ui.py   页面共用：ui.setup()（注入样式）、page_header()、load()（全部数据）、timeline()、norm() 等
.streamlit/config.toml 主题（浅色/深色两套、主色、字体、圆角）
assets/logo.svg       侧边栏 logo
src/job_agent/db.py   SQLite 存储（data/jobs.db），表 applications、interviews；环境变量 JOB_AGENT_DB 可指向测试库
src/job_agent/excel_io.py  Excel/CSV 导入（猜列对应、转换状态/日期）和导出
src/job_agent/llm.py  大模型统一接口：chat()、parse_json()、extract_jd()
resumes/              简历文件，投递时可选为"简历版本"
data/                 数据库（不进 git）
```

## 约定

- 所有大模型调用都走 `llm.chat()`，不要在页面里直接创建 OpenAI client；三家都是 OpenAI 兼容接口。
- 让模型返回结构化结果时，用 prompt 要求输出 JSON，再用 `llm.parse_json()` 解析（会去掉 ```json 代码块和 `<think>` 思考内容）。
- `views/` 里的页面文件不是包，靠 `app.py` 把 `src/` 加进 `sys.path` 来 `from job_agent import ...`。
- Streamlit ≥ 1.50：用 `width="stretch"`，不要用已弃用的 `use_container_width`。
- `st.data_editor` 的 DateColumn 要求 datetime 类型列：用 `pd.to_datetime(..., errors="coerce")` 转换。
- 写入 SQLite 前把 numpy.bool_ / numpy.int64 转成 Python int（见 `ui.norm()`）。
- 每个页面开头 `ui.setup()`，标题用 `ui.page_header(标题, 副标题)`；分块内容放 `st.container(border=True)` 卡片里，小标题用 `#####`。
- 颜色：主色和图表色在 `.streamlit/config.toml`，图表里写死的颜色要和它对应（`ui.METRIC_COLORS`），选中间色调让浅色/深色都看得清；图表文字标签用 `ui.text_color()`。
- 用户数据拼进 HTML（`st.html`）前要 `html.escape`。
- `db.update()` 只接受 `EDITABLE` 白名单里的列名。新加字段时，同时改 `SCHEMA`、`TEXT_FIELDS`/`STAGES` 和 `LABELS`。表已经存在时，`CREATE TABLE IF NOT EXISTS` 不会补新列：在 `db.MIGRATIONS` 里加一行，`connect()` 会自动 `ALTER TABLE`。可导入的字段在 `excel_io.IMPORT_FIELDS`。
- 测试别碰真实数据：`$env:JOB_AGENT_DB="某个临时路径\test.db"` 再启动。
- `.env`、`.venv/`、`data/*.db` 不能提交。
- 仓库里（代码、文档、提交说明、示例数据）不能出现个人姓名、真实投递的公司名、做过的项目名；示例统一用「示例公司」「某项目」这类占位。真实数据只存在 `data/` 里。

## 已完成：概览 / 投递管理 / 面试日程

- 概览：总数指标 + 今日沟通/投递/约面（和昨天比）、未来 7 天面试时间线（今天/明天/N 天后）、每日动态柱状图（沟通公司数按天去重、投递数、约到面试数）、当前面试进度分布、转化漏斗、按简历版本/渠道的进面率
- 面试安排（interviews 表）：环节、面试时间、约到日期、形式、地点；添加时自动勾上环节并把状态改成流程中
- 导入 Excel/CSV：自动猜列对应（可手动改）、识别"二面/挂了/offer"这类状态写法、按公司+岗位去重；有导入模板
- 投递列表按状态/渠道/投递日期/关键词筛选，导出筛选结果为 Excel 或 CSV（带当前进度和面试安排）
- 新增投递：公司、岗位、城市、渠道、沟通日期、投递日期、状态、简历版本、JD 链接/原文、备注、下一步和日期
- 粘贴 JD，AI 自动识别公司/岗位/城市，核心要求写进备注
- 上传 JD 截图（可多张），`llm.extract_jd_images()` 识别并抄出 JD 原文，表单里可改错字。用 `chat(vision=True)`，模型取 `LLM_VISION_MODEL`，留空用 `LLM_MODEL`（qwen3.7-plus 能看图，DeepSeek 不能）
- 简单提取任务用 `chat(thinking=False)` 关掉千问思考模式，省输出 token
- 列表直接编辑：状态（待投递/已投递/流程中/Offer/未通过/放弃），勾选笔试/一面/二面/三面/HR面
- 筛选、搜索、到期待办提醒、查看 JD、删除、导出 CSV
- 统计：已投递数、流程中、进面率、Offer 数；转化漏斗；按简历版本和渠道统计进面率

## 待开发

### 1. 项目文件夹 → 简历项目经历（优先）

我的设计：
- 选择一个项目文件夹，扫描里面的交付物文件。
- 按文件后缀推断技能，比如 .py → Python、.sql → SQL、.xlsx → Excel、.pbix → Power BI、.ipynb → Jupyter。映射表写成可配置的。
- 如果一个大文件夹里全是同一家公司的文件，推断我在那家公司工作过。
- 生成简历里的「项目经历」和「核心优势」。

实现时注意：
- 生成前要让我在界面上确认哪些文件是我自己做的：有的项目我只负责一部分，是执行者。AI 只能根据我确认的文件和我补充的说明来写，不能夸大职责范围。
- 能读的文件（.py/.sql/.md/.txt/.xlsx 表头、.pdf/.docx 文本）抽取摘要给模型；读不了的只用文件名和类型。文件太多时先汇总统计，不要整个塞进 prompt。
- 按目标岗位（数据分析师 / AI 应用工程师）生成不同写法。
- 结果保存为一个简历版本，放进 `resumes/` 或存数据库，投递追踪里可以选。可以导出 Markdown，之后再考虑 docx。
- 需要我提供：项目文件夹路径（例如某段工作经历的项目归档文件夹），在界面上选，不写进代码。

### 2. AI 模拟面试

- 面试官按目标公司业务面面试官的逻辑出题、追问、点评。具体逻辑和题型要我来提供，先留好 system prompt 的配置位置；带具体公司名的配置存在本地（如 `data/`），不进 git。
- 输入：目标岗位的 JD（可以从投递记录里选）+ 简历版本。
- 多轮对话（st.chat_message），面试官根据回答追问；结束后给出评分和改进建议。
- 保存面试记录，能关联到对应的投递记录，方便复盘。

### 3. 投递追踪的可选增强（还没决定要不要做）

- JD 和简历的匹配度分析，指出缺少的关键词
- 每条投递的进度时间线（各环节的日期），不只是勾选框
- 面试复盘笔记

## 当前状态 / 注意

- GitHub：https://github.com/JamesCHENG815/brillant_future_startfrom_job （main 分支）
- 国内网络直连 GitHub 不稳定，push 前可能要给 git 配代理（`git config --global http.proxy http://127.0.0.1:<端口>`）。
