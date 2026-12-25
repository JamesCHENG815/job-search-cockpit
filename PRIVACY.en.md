**What this app collects and stores**

- What you enter or upload: applications, JDs, resumes and personal details, project files, interview recordings and transcripts, mock interview conversations.
- Your model provider settings. The page only shows the first and last few characters of an API key. **In local single-user mode**, the key is stored unencrypted in the project-root `.env` file; protect that file and never share or commit it. **In multi-user deployments**, each user's key is encrypted with the deployer's `JOB_AGENT_SECRET`.
- Account details: username, password hash (the plain password is never stored), sign-up and sign-in times.

**Where it is stored and who can see it**

- Each account's data is kept in its own folder; other users can't see it.
- The server administrator technically has access to the storage, but won't look at your data unless it's needed to fix a problem, and will tell you first.

**Who it is sent to**

- When you use AI features (reading JDs, writing your resume, mock interviews, transcribing recordings…), the relevant content is sent to **the model provider you chose in Model settings** (e.g. Alibaba Cloud Model Studio, DeepSeek) and handled under that provider's privacy policy.
- Apart from that, your data is never shared with any third party.

**At any time you can**

- Export all your data (zip) on the Account & data page.
- Delete all your data, or close your account. Deletion can't be undone.

**Please note**

- Don't upload other people's personal information, or files containing confidential company material.
- Whoever deploys this app should add their operator details and contact information, and follow the personal-data laws where they operate.
