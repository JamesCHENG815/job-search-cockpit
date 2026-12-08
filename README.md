# 求职 Agent

本地运行的求职助手，Streamlit 网页界面，面向 **数据分析师** 和 **AI 应用工程师** 两个方向的求职。

| 模块 | 状态 |
|---|---|
| 📊 概览：今日动态、接下来的面试、面试进度、转化漏斗、按简历版本/渠道的进面率 | ✅ 可用 |
| 📮 投递管理：JD 截图识别、投递列表筛选导出、导入 Excel | ✅ 可用 |
| 📅 面试日程：记录面试时间、未来 7 天提醒 | ✅ 可用 |
| 📝 项目文件夹 → 简历项目经历 / 核心优势 | 计划中 |
| 🎤 AI 模拟面试（可配置业务面面试官逻辑） | 计划中 |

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
views/settings.py     模型设置 / 测试连接
src/job_agent/ui.py   页面共用的样式和组件
.streamlit/config.toml  界面主题
src/job_agent/db.py   数据库（SQLite）
src/job_agent/llm.py  大模型调用（云端 API / Ollama 统一接口）
data/               数据库文件
resumes/            简历文件
```
