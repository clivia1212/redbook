#!/bin/bash
# 小红书内容工坊 - 一键安装脚本
# 适用：macOS / Linux，小白零基础

set -e
cd "$(dirname "$0")"

echo "🌸 小红书内容工坊 - 一键安装"
echo "================================"

# 1. 检查 Python
if ! command -v python3 &>/dev/null; then
    echo "❌ 未找到 Python3，请先安装："
    echo "   macOS: brew install python3"
    echo "   或从 https://www.python.org/downloads/ 下载"
    exit 1
fi
echo "✓ Python: $(python3 --version)"

# 2. 创建虚拟环境
if [ ! -d ".venv" ]; then
    echo ""
    echo "📦 创建虚拟环境..."
    python3 -m venv .venv
fi

# 3. 安装依赖
echo ""
echo "📦 安装 Python 依赖..."
.venv/bin/pip install -q --upgrade pip
.venv/bin/pip install -q -r requirements.txt

# 4. Playwright 浏览器
echo ""
echo "🌐 安装浏览器（首次约 1 分钟）..."
.venv/bin/playwright install chromium

# 5. 配置文件
if [ ! -f "config.json" ]; then
    if [ -f "config.example.json" ]; then
        cp config.example.json config.json
        echo ""
        echo "📝 已创建 config.json，请编辑填入 openrouter_api_key（AI 仿写/生图用）"
    fi
fi

# 6. 检查 MCP 二进制
MCP_BIN=""
for name in xiaohongshu-mcp-darwin-arm64 xiaohongshu-mcp-darwin-amd64 xiaohongshu-mcp-linux-amd64; do
    if [ -f "$name" ] && [ -x "$name" ]; then
        MCP_BIN="$name"
        break
    fi
done

echo ""
echo "================================"
echo "✅ 安装完成！"
echo ""
echo "【下一步】请按顺序操作："
echo ""
echo "1️⃣  启动 MCP 服务（新开一个终端）："
if [ -n "$MCP_BIN" ]; then
    echo "   ./$MCP_BIN"
else
    echo "   请从项目 release 获取 xiaohongshu-mcp 并放到项目目录"
fi
echo ""
echo "2️⃣  启动 Web 服务："
echo "   ./run.sh"
echo "   或: .venv/bin/python app.py"
echo ""
echo "3️⃣  浏览器打开：http://localhost:8080"
echo "   点击右上角扫码登录小红书"
echo ""
echo "📖 详细说明见 README.md"
