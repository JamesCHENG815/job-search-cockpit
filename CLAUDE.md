# 求职 Agent

本地运行的求职助手，管理投递、生成简历、练习面试。界面中英双语（默认简体中文，侧边栏底部切 English），切到英文后模型也用英文回复。

## 目标方向

通用的求职 agent，任何岗位都能用：目标岗位由用户自己填，简历写法、JD 匹配、模拟面试考点都按岗位和 JD 来（其他岗位走通用写法 `projects.GENERIC_GUIDE`、通用面试官 `interview.GENERIC_PERSONA`）。新功能不要写死岗位。

特色是**数据分析师**，这个方向的写法和题型专门调过；AI 应用工程师也有专门的面试题型：

- **数据分析师（特色）**：SQL、Python（pandas）、Excel / BI（Tableau、Power BI）、指标体系、A/B 实验、业务分析与汇报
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
views/mock_interview.py / mock_history.py / recordings.py  「面试」分组：AI 模拟面试 / 面试记录 / 面试录音复盘
views/settings.py     模型设置 / 测试连接
views/feedback.py     意见反馈：生成预填的 GitHub Issue 链接（标题 / 正文 / 可选运行环境，不含 Key），网址超长时截断并让用户粘贴全文；应用不发送数据
src/job_agent/ui.py   页面共用：ui.setup()（注入样式）、page_header()、load()（全部数据）、timeline()、norm() 等
src/job_agent/i18n.py 界面语言：t()、lang() / set_lang()（存在 prefs 表的 ui_lang）、output_rule()（英文界面给模型的输出语言要求）、missing()（查缺的翻译）
src/job_agent/locales/en.json  英文翻译：键是代码里的中文原文
.streamlit/config.toml 主题（浅色/深色两套、主色、字体、圆角）
assets/logo.svg       侧边栏 logo
src/job_agent/db.py   SQLite 存储（data/jobs.db），表 applications、interviews；环境变量 JOB_AGENT_DB 可指向测试库
src/job_agent/excel_io.py  Excel/CSV 导入（猜列对应、转换状态/日期）和导出
src/job_agent/llm.py  大模型统一接口：chat()（可传 model=）、parse_json()、extract_jd()、transcribe()（录音转文字，LLM_ASR_MODEL，默认 qwen3-asr-flash）
src/job_agent/interview.py  模拟面试：通用人设 BUILTIN_PERSONAS、本地人设（data/interview_personas.json）、system_prompt()、interviewer_reply()、evaluate()
src/job_agent/interview_ui.py  「面试」页面共用：上传 JD/简历、开始/继续一场、对话、评分渲染
src/job_agent/recording.py  面试录音：ffmpeg 切段 + llm.transcribe() 转文字、analyze()、learned_for()（给模拟面试的逻辑）
src/job_agent/grounding.py  生成项目描述的检索 + 核对：select_materials()（BM25 挑相关文件和片段，编号 F1…）、verify()（代码检查 + 模型逐条核对）
resumes/              简历文件，投递时可选为"简历版本"
data/                 数据库（不进 git）
```

## 约定

- 界面文字都包 `t("中文原文")`（`from job_agent.i18n import t`），带变量的写 `t("共 {n} 条", n=...)`，不要用 f-string 拼进 t()；新加的文字同时在 `src/job_agent/locales/en.json` 加英文，然后跑 `$env:PYTHONPATH="src"; uv run python -m job_agent.i18n` 确认「0 missing」。查不到翻译会显示中文原文。
- 数据库里存的值（状态、面试环节、结果、形式、工作类型、录音环节等）一律存中文，只在显示时 `t()`：selectbox / radio / segmented_control 用 `format_func=t`；data_editor 的下拉列先把值换成 `t(v)`，保存前用反向字典换回中文。
- 模型按固定中文词返回、代码要解析的（背景 / 方案 / 价值、有依据 / 有夸大 / 没依据、有支撑 / 部分支撑 / 缺少、【环节 N/M · …】、【面试结束】）在 prompt 里保持中文；`llm.chat()` 在英文界面会自动加 `i18n.output_rule()`，让模型给人看的内容用英文、固定词照原样。解析时也认英文说法（`grounding.parse_verdict()`、`jd_match.parse_status()`），占位符认「[待补充：…]」和「[TBD: …]」。
- 函数里别用 `t` 当变量名（循环变量、参数），会盖住翻译函数。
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
- 测试别碰真实数据：`$env:JOB_AGENT_DB="某个临时路径\test.db"`（要测保存简历版本再加 `$env:JOB_AGENT_RESUME_DIR="某个临时文件夹"`）再启动；用户的 8501 可能在跑，测试用 `--server.port 8512` 这类别的端口。
- `.env`、`.venv/`、`data/*.db`、`data/*.json`、`resumes/` 里的简历不能提交。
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
- 投递列表的「当前进度」是下拉框（`ui.PROGRESS_OPTIONS`），保存时 `ui.progress_changes()` 换算成状态 / 环节勾选：选「自我放弃」= 状态改放弃、环节不动；选某个环节 = 勾上它、取消后面的。`ui.progress()` 里走到过某一环且状态是放弃的显示「自我放弃」
- 电话面（`phone_screen`，排在笔试前）：只记录，不算进面——进面率、漏斗用 `ui.INTERVIEW_COLS`，「约到面试」排除 `db.NOT_INTERVIEW` 里的环节
- 面试日程的「从投递列表补录」（`ui.backfill_rows()` + `db.bulk_add_interviews()`）：勾了环节但没有面试记录的按规则补一条——约到日期用投递日期估算（导入前可改），结果按后面环节 / 状态推断，面试时间留空；只新增面试记录、不改投递
- 面试环节显示名（`db.STAGES`）：电话面 / 笔试 / 业务一面 / 业务二面 / 三面/终面 / HR面；数据库列名不变。导入 Excel 按关键词包含匹配，「一面」「业务一面」都能认
- 转化漏斗（`ui.funnel()`）：投递 → 业务一面 → 业务二面 → HR面 → Offer，每层 = 至少走到这一步（勾了这一环或后面任何一环；三面/终面并进业务二面），显示占投递的比例和较上一步的转化。笔试不进主线，单独一块：`ui.written_results()` 判断通过 / 未通过 / 待结果——优先用面试日程里这场笔试记的结果，没记的走到业务一面算通过、状态是未通过算没过；通过率只算出了结果的

## 已完成：项目 → 简历（views/resume_builder.py + src/job_agent/projects.py）

- 输入路径或点「浏览…」选项目文件夹（tkinter 在子进程里弹窗；路径不写进代码）。扫描跳过隐藏文件、`.git`、`node_modules` 等，最多 3000 个文件
- 按后缀推断技能（映射表在「后缀 → 技能」标签页改，存 `data/skill_map.json`），显示技能分布、子文件夹、时间范围
- 推断公司：文件路径里覆盖 ≥50% 文件的名称，或文件夹名里带「公司/集团/银行…」字样；界面上可改
- 用户勾选自己做的文件（可按子文件夹批量勾），每个文件可写说明，另填整体职责；prompt 硬性要求只依据这些内容、不夸大职责、不编数字（用「[待补充：…]」占位），并返回需要用户补充的问题
- 摘要抽取 `projects.summarize_file()`：.py（docstring/导入/函数/注释）、.sql（表/函数/注释）、.ipynb、.xlsx/.csv 表头、.docx/.pptx 文本（zipfile 读 XML）、.pdf 前 3 页（pypdf）、文本类；读不了的只给文件名和技能。`build_prompt()` 有字数预算（约 1.2 万字），超出的只列文件名或计数
- 目标岗位自己填，`projects.role_guide()` 按岗位名匹配数据分析 / AI 应用 / 通用写法；可选「通用版」或「按 JD 定制」（JD 从投递列表选、上传识别或粘贴，结果带 JD 要求对照）；可选深度思考
- 每个项目按「背景 / 方案 / 价值」三段写：模型给每条 bullet 标 part（方案的可带难点短名 label，如「幻觉控制」），`projects._part_bullet()` 拼成「背景：……」；背景和价值只写材料 / 职责说明里有的，没有就「[待补充：…]」，不用空话凑。只有前缀 + 占位的条目（`grounding.only_placeholder()`）不核对、直接保留；职责说明 N 写了的算有依据
- 不超出文件范围（`grounding.py`）：勾选文件按和岗位 / JD / 职责说明的相关度检索（先按路径粗排、再读内容切片段精排，纯本地 BM25），交给模型的文件编号 F1…、职责说明是 N；每条经历 / 优势 / 技能必须带 src。生成后代码先查（没标来源、编号不存在、数字找不到、技能词字面找不到→交给模型判断），再让模型逐条核对（有依据 / 有夸大 / 没依据）；没依据的不预填进文本框
- 超过 10 MB 的 Excel / PDF / Word 不读内容（大 Excel 用 openpyxl 打开会吃掉几 GB 内存）；`summarize_file()` 按路径 + 修改时间缓存
- 结果在页面里改 Markdown + 预览，保存为 `resumes/<版本名>.md`（投递管理的简历版本下拉能选到），可导出 Markdown；「已保存的版本」标签页查看/导出/删除

## 已完成：AI 模拟面试 / 面试录音复盘（views/mock_*.py、views/recordings.py + interview.py、recording.py）

- 界面上不出现任何具体公司名，也不让用户选人设：只要求上传 JD 和简历。面试逻辑由 `interview.default_persona()` 按岗位自动定（`role_kind()`：本地逻辑的目标岗位名出现在岗位名里就优先用它；像 AI 应用工程师 → 内置 AI 逻辑；像数据分析 → 本地 `data/interview_personas.json` 里的数据分析逻辑，没有就用内置的通用数据分析；其他岗位 → 通用岗位面试官，考点从 JD 提炼）。本地逻辑文件里也不要写具体公司名
- 上传 JD：截图走 `llm.extract_jd_images()`，PDF/Word/文本先 `interview.file_text()` 再 `llm.extract_jd()`（`read_jd_upload()`）；简历本地转文本。JD 和简历都有才能开始
- 面试官的公司身份 = JD 里的公司（`system_prompt(..., target_company)`）；人设只是「面试逻辑参照」，prompt 要求不说出参照里的公司名
- 面试录音：`recording.split_audio()` 用 ffmpeg 转 16k 单声道 mp3、4 分钟一段（qwen3-asr-flash 一次最多 5 分钟 / 10 MB），逐段 `llm.transcribe()`；也可以传 .txt/.srt/.docx 文字稿。先存转写稿再分析，分析失败可以「重新分析」。`analyze()` 一次调用（开思考）返回问答、环节顺序、关注点、追问方式、logic（给下次用的逻辑）和表现评分（和模拟面试评分同一格式，`interview.render_result` 直接渲染）
- 学习：`recording.learned_for(company)` 取 `use_in_mock=1` 的录音（同公司优先，最多 3 场），把 logic + 原题拼进 `system_prompt(learned=...)`，放在考察重点之前、标「最优先」；有录音时轮次按录音的流程走，内置题型只做补充。用到的录音 id 和文本存在模拟面试记录的 persona JSON 里（learned / learned_from），继续面试时用同一份
- 对话：面试官每条消息开头写「【环节 N/总数 · 名称】」，页面据此显示当前环节；每轮在对话末尾追加 `TURN_REMINDER`（一次一个问题、含糊必须先追问）。收尾输出 `END_MARK`（【面试结束】）
- 面试官对话默认 `thinking=False`（可开深度思考）；评分和录音分析开思考，要一两分钟。总分在代码里按权重加权（`score_dims()` / `weighted_total()`，没考察到的维度 null 不计入）；回答示范只用候选人说过的事实，缺的用「[X]」「[如果做过：…]」占位
- 表 `mock_interviews`（模拟面试：对话、人设 JSON、评分）和 `real_interviews`（录音：转写稿、分析 JSON、logic、use_in_mock），`app_id` 关联投递（ON DELETE SET NULL）
- 控件 key 用 `mi_` 开头，`resume_ui.keep_state()` 切页时会保住；按钮、chat_input、file_uploader 不能用 `mi_` 开头。带默认值的控件用 `interview_ui._seed()` 先写进 session_state
- 测试录音上传：内置浏览器没有传文件的工具，可以起一个带 CORS 头的本地 http 服务放音频，页面里 fetch 后用 DataTransfer 塞进 file input

## 待开发

### 1. 投递追踪的可选增强（还没决定要不要做）

- 每条投递的进度时间线（各环节的日期），不只是勾选框
- 没有录音时的面试复盘笔记（现在只有每场面试的一行「备注」，结构化复盘靠「面试录音复盘」）

（JD 和简历的匹配度、缺少的关键词已经做完，见「JD 匹配」页 / `jd_match.py`）

## 当前状态 / 注意

- GitHub：https://github.com/JamesCHENG815/job-search-cockpit （main 分支）
- 国内网络直连 GitHub 不稳定，push 前可能要给 git 配代理（`git config --global http.proxy http://127.0.0.1:<端口>`）。
