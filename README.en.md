# Job Search Cockpit

[中文](README.md) | **English**

> **Understand your projects — and yourself — better.**

A general-purpose AI job-search assistant that runs locally in your browser (Streamlit). **It works for any role**: application tracking, resume writing, JD matching and mock interviews all follow the role and JD you enter.

**Specialised for data analyst roles**: resume writing (metric systems, A/B tests, SQL / pandas, BI dashboards) and mock interviews (hand-written SQL, anomaly attribution, experiment design, modelling) have been tuned for them. AI application engineer roles also get their own interview question types.

The interface is bilingual: switch between **中文 / English** at the bottom of the sidebar. In English mode the AI also writes its answers, resume bullets, interview questions and feedback in English.

| Module | Status |
|---|---|
| 🤖 Job assistant (Overview page): ask in plain language about applications / interviews / follow-ups / JD match / usage; add or update applications and log interviews in one sentence — it asks before changing anything | ✅ |
| 📊 Overview: today's activity, upcoming interviews, interview progress, conversion funnel, interview rate by resume version / channel | ✅ |
| 📮 Applications: read JD screenshots, filter and export the list, import from Excel | ✅ |
| 📅 Interview schedule: log interview times, 7-day reminders | ✅ |
| 📝 Resume: write project descriptions (scans a project folder) / project library / JD match (recommended projects, match score) / build a Word resume / file type → skill | ✅ |
| 🎤 Interviews: AI mock interview (upload JD and resume, follow-up questions, scored by dimension) / mock interview history / interview recording review (analyse your performance, learn the interviewer's style) | ✅ |
| ⚙️ Settings: model settings (pick a provider, enter a key, test each capability) / usage & cost (tokens and money per feature, monthly budget) / feedback (pre-filled GitHub issue) | ✅ |

## Download and run

All your data (applications, resumes, recordings, API keys) stays in the project folder on your own computer and is never uploaded to a server. Only when you use an AI feature is the relevant content sent to the model provider you chose.

### 1. Download

- Without git: on this repository's GitHub page click the green **Code → Download ZIP**, then unzip it into a folder whose path has **no spaces**, e.g. `D:\job-agent`.
- With git:
  ```powershell
  git clone https://github.com/JamesCHENG815/job-search-cockpit.git job-agent
  ```

### 2. Start

- **Windows**: double-click `start.bat` in the folder.
- **macOS**: the first time, open Terminal in this folder and run `chmod +x start.command`; after that just double-click `start.command` (if macOS says it can't verify the developer, right-click → Open).

The first start installs uv (which brings its own Python) and the dependencies, which takes a few minutes; later starts take seconds. Your browser opens http://localhost:8501 automatically. Close the black window when you're done.

From the command line: install [uv](https://docs.astral.sh/uv/), then run `uv sync` and `uv run streamlit run app.py` in the project folder.

Switch the interface to English with **English** at the bottom of the sidebar; the choice is remembered.

### 3. Set up a model (before using AI features)

Open **Settings → Model settings** in the sidebar, pick a provider, enter your own API key, save, then click **Check all** to see which capabilities work:

- **Qwen (Alibaba Cloud Model Studio, recommended)**: screenshot reading, audio transcription and semantic search all work. Outside mainland China, use an international account and the endpoint `https://dashscope-intl.aliyuncs.com/compatible-mode/v1`.
- **DeepSeek**: cheap, but can't read images and has no transcription or embeddings.
- **Ollama**: runs entirely on your computer for free; install Ollama and a model first, and you need a reasonably powerful machine.
- **Other (OpenAI-compatible)**: enter the endpoint and model names yourself, then test each capability.

In local single-user mode, the API key is stored in the project-root `.env` file **without encryption**. Do not share or commit that file. Multi-user deployments encrypt each user's key with the deployer's `JOB_AGENT_SECRET`.

The key is stored in the `.env` file in the project folder — don't share that file. Application tracking, the interview schedule and the overview work without a model. **Usage & cost** shows how much each feature has cost.

### 4. Optional: ffmpeg for transcribing recordings

Only needed when you upload audio to **Interview recording review** (uploading a transcript doesn't need it):

- Windows: `winget install Gyan.FFmpeg`, then start `start.bat` again
- macOS: `brew install ffmpeg`

### Updating

- ZIP download: download and unzip the new version, then copy the `data` folder, `resumes` folder and `.env` file from the old folder into the new one (these hold your data and settings).
- git: run `git pull` in the project folder, then start it again.

### Backup

Regularly copy the `data` and `resumes` folders and `.env` somewhere safe.

## How to use it

- **Job assistant** (top of the Overview page): just ask, e.g. "What interviews do I have this week? Which applications need a follow-up?" It decides what data to look up and answers. Say "Example Co. booked a 1st interview next Monday at 10am, online" and it logs it in the interview schedule. Anything that adds or changes an application or interview shows a confirmation card first and is only written when you click **Confirm**.
- **New application**: upload JD screenshots and click **Read screenshots**, or paste the JD text and click **Read with AI** — company, position and city are filled in and the key requirements go into the notes. Screenshots cost more and need a vision model (Qwen can, DeepSeek can't).
- **Write project descriptions** (Resume group): enter (or **Browse…** for) the archive folder of a work project and scan it, tick the files you made yourself (you can add notes per file), describe your responsibilities and enter a target role (any role). The AI writes only from what you ticked; missing numbers are marked **[TBD: …]**. Each project is written as **Background / Approach / Impact**: an approach bullet about a specific challenge starts with its name (e.g. "Hallucination control: …"); background and impact only use what's in your materials and responsibilities, so if you want concrete impact, write the results into your responsibilities. Every bullet shows its source (which file, or your responsibilities) and is checked for support. Save the results to the **Project library**, where you can filter by role and export Markdown.
- **JD match** (Resume group): pick an application's JD (or upload / paste one) and click **Analyse JD** to split it into requirements (required / nice to have). It recommends the combination of library projects that covers the most requirements, shows a match score (required items count double — a guide, not an ATS score), what in your resume backs each requirement, and JD keywords missing from your resume. **AI check** re-judges each requirement and only suggests what to add if you have done it — it never invents experience. Then **Build a resume with these** takes the selection to **Build resume**.
- **Build resume (Word)**: fill in your details, education and work history once (stored only in the local `data/` database), pick projects from the library (2 recommended), choose key strengths and skills, and click **Create Word resume** to download a one-page .docx. In English mode the section headings are in English.
- **AI mock interview** (Interviews group): upload the company's JD (screenshots, PDF, Word or text — **Read JD** fills in company, position and JD text) and your resume, then click **Start interview**. The interviewer plays that company; the focus areas follow the role (data analyst and AI application roles have dedicated question types; other roles are derived from the JD). It asks one question at a time and follows up when an answer lacks numbers, your own contribution or clear definitions. Click **Finish and score** at any time for scores and reasons per dimension, strengths, issues and 2–3 model answers you can adapt. Each turn is saved; **Mock interview history** lets you review, continue or delete sessions.
- **Interview recording review**: after a real interview, upload the recording (mp3 / m4a / wav…, needs ffmpeg; transcribed with Qwen's qwen3-asr-flash) or a transcript (.txt / .srt / .docx). It analyses your performance and summarises the interviewer's question order, follow-up style and actual questions. The next AI mock interview uses this approach (same company first, up to 3 recordings); you can edit it or turn it off.
- **Import a spreadsheet**: upload your own .xlsx / .csv under **Import Excel**. Columns are matched automatically (Chinese or English headers), you can fix the mapping, and preview before importing. A template is available to download.
- **Interview schedule**: log each round and its time; the Overview reminds you of interviews in the next 7 days. Written tests can be logged too, and their pass rate appears on the Overview.
- **Conversion funnel** (Overview): Applied → 1st interview → 2nd interview (3rd / final counts here) → HR interview → Offer, each level counting applications that reached at least that step, with the conversion from the previous step.
- **Feedback** (Settings group): choose a type, write a summary and details, and **Submit on GitHub** opens a pre-filled GitHub issue (needs a GitHub account). Environment info can be attached — never your API key. The app itself sends nothing.
- **Dark mode**: follows your system, or switch it in the top-right menu → Settings.

Data entered in one language stays as entered: statuses and interview rounds are stored once and shown in whichever language you pick, while free text (notes, project bullets) is not translated.

## Directory

See the [Chinese README](README.md#目录) for the file-by-file layout. Interface translations live in `src/job_agent/locales/en.json`, and `src/job_agent/i18n.py` handles language switching.

## License

Open source under [AGPL-3.0](LICENSE): free to use, modify and distribute. If you distribute a modified version, or run it as a website for others, you must publish your modified code under AGPL-3.0 as well.

## Support

Job Search Cockpit is free and open source. If it saved you time or landed you more interviews, you're welcome to buy me a coffee ☕ (suggested ¥10, any amount welcome) via WeChat Pay or Alipay — the QR codes are at the bottom of the [Chinese README](README.md#支持一下). A ⭐ star on the repository, or recommending it to a friend who's job hunting, helps just as much.
