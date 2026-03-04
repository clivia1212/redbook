#!/bin/bash
# 启动小红书内容工坊 Web 服务
cd "$(dirname "$0")"

if [ ! -d ".venv" ]; then
    echo "❌ 请先运行 ./install.sh 安装"
    exit 1
fi

echo "🌸 小红书内容工坊 → http://localhost:8080"
.venv/bin/python app.py
