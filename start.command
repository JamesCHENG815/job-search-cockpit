#!/bin/bash
# macOS：双击运行（第一次要在终端执行 chmod +x start.command）；Linux：./start.command
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:$PATH"
if ! command -v uv >/dev/null 2>&1; then
    echo "第一次运行：正在安装 uv（Python 包管理工具，会顺带装好 Python）..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi
echo "正在检查依赖（第一次要下载几分钟）..."
uv sync || { echo "安装依赖失败，请检查网络后重试。"; read -r; exit 1; }
echo "启动中，浏览器会自动打开 http://localhost:8501 ；用完关掉这个窗口即可。"
uv run streamlit run app.py
