# 部署上线

本机自己用不需要看这篇：`uv run streamlit run app.py` 就行，数据在 `data/`。

这篇讲怎么放到服务器上给多人用。

## 和本机模式有什么不同

环境变量 `JOB_AGENT_MULTIUSER=1` 打开多用户模式（Docker 镜像里已经打开）：

| | 本机模式 | 多用户模式 |
|---|---|---|
| 登录 | 不用 | 要注册 / 登录；密码 scrypt 加盐哈希，连续输错 5 次锁 10 分钟 |
| 数据 | `data/`、`resumes/` | 每人一个目录 `/data/users/<随机 id>/`，用户之间互相看不到 |
| 模型 Key | `.env` | 每人在「模型设置」里填自己的，用 `JOB_AGENT_SECRET` 加密存；用户自己付模型费用 |
| 项目文件 | 填本机路径 / 浏览 | 上传 zip（最多 5000 个文件、解压后 500 MB，挡住 ../ 路径和链接） |
| 模型接口地址 | 随便填 | 只能是 https 的公网地址（防止借服务器访问内网），不提供 Ollama |
| 账号页 | 无 | 导出全部数据、删除数据、改密码、注销账号、隐私说明 |

## 需要什么

- 一台能跑 Docker 的 Linux 服务器（1 核 2G 起步；用户多、录音多再加）
- 一个域名，解析到这台服务器
- 国内服务器对外提供网站要先做 ICP 备案

## 步骤

```bash
git clone <仓库地址> job-agent && cd job-agent
cp deploy.env.example deploy.env
# 编辑 deploy.env：填 JOB_AGENT_SECRET（必须）、注册方式和邀请码
docker compose up -d --build
```

容器只监听服务器本机的 8501 端口，外面要经过反向代理加 HTTPS。以 Caddy 为例（自动申请证书）：

```
求职.example.com {
    reverse_proxy 127.0.0.1:8501
}
```

Nginx 的话要记得转发 WebSocket（Streamlit 靠它通信）：

```nginx
location / {
    proxy_pass http://127.0.0.1:8501;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_read_timeout 600s;   # 录音转写、评分要一两分钟
}
```

部署好后先注册第一个账号（没有账号时总是允许注册），再按需要把 `JOB_AGENT_SIGNUP` 改成 `invite` 或 `closed`，然后 `docker compose up -d` 重启。

## 备份

所有数据在 `./deploy-data/`（`auth.db` 是账号，`users/` 是各人的数据）。定期打包备份，比如每天：

```bash
tar czf backup-$(date +%F).tgz deploy-data
```

`JOB_AGENT_SECRET` 要和数据一起妥善保存：丢了它，备份里的 API Key 就解不开了（用户重填即可，其他数据不受影响）。

## 已知限制

- 刷新浏览器页面要重新登录（Streamlit 的会话在刷新后就没了）
- 单进程 + SQLite，适合几十个人同时用；人更多要换数据库、多开实例
- 没有找回密码（没收邮箱）：忘了只能管理员删掉 `auth.db` 里这一行，再让用户重新注册
- 合规：收集简历、录音属于收集个人信息。`PRIVACY.md` 是隐私说明的模板，正式运营前请补上运营主体、联系方式，
  并按所在地法规（如《个人信息保护法》）完善；对公众提供生成式 AI 服务可能还需要备案或登记，请按实际情况确认
