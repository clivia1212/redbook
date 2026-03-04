# 团队使用指南：如何让小伙伴一起用

> 小红书内容工坊支持多人使用，每人可用自己的小红书账号登录。

---

## 方式一：同一局域网内共用（推荐）

一台电脑运行服务，其他人通过浏览器访问。

### 1. 运行 MCP 服务（采集/发布依赖）

```bash
# 项目根目录执行
./xiaohongshu-mcp-darwin-arm64    # macOS Apple Silicon
# 或 xiaohongshu-mcp-darwin-amd64 / xiaohongshu-mcp-linux-amd64
```

MCP 默认监听 `http://localhost:18060/mcp`。若部署在其他机器，需设置环境变量：
```bash
export MCP_URL=http://<MCP所在机器IP>:18060/mcp
```

### 2. 启动 Web 服务

```bash
cd /path/to/redbook
.venv/bin/python app.py
# 或
.venv/bin/uvicorn app:app --host 0.0.0.0 --port 8080 --reload
```

`host=0.0.0.0` 表示允许局域网内其他设备访问。

### 3. 获取本机 IP，分享给小伙伴

```bash
# macOS
ifconfig | grep "inet " | grep -v 127.0.0.1

# 示例输出：inet 192.168.1.100
```

小伙伴在浏览器打开：**http://192.168.1.100:8080**

### 4. 每人单独登录小红书

- 每人点击右上角「检查登录状态」→ 扫码登录
- 登录态保存在运行 MCP 的那台机器上，**多人共用一个 MCP 时，会共用同一小红书账号**
- 若需多人各自账号：每人本地跑一套「MCP + Web」，或部署多实例（见方式二）

### 5. API Key 配置

- **OpenRouter API Key**（AI 仿写、生图）：可在页面内填写，或预先写入 `config.json`
- 建议：团队共用一个 Key，或每人自己的 Key 填在浏览器里（不落盘）

---

## 方式二：每人本地跑一套（各自账号）

每人 clone 项目，本地启动，互不干扰。

```bash
# 1. 克隆项目
git clone <repo-url>
cd redbook

# 2. 一键安装
./install.sh

# 3. 启动 MCP（新终端）
./xiaohongshu-mcp-darwin-arm64

# 4. 启动 Web
./run.sh
```

浏览器打开 http://localhost:8080，扫码登录自己的小红书。

---

## 方式三：部署到公网服务器

适用于远程团队，通过域名或公网 IP 访问。

### 前置条件

- 服务器可访问外网（调用 OpenRouter、小红书 API）
- MCP 与 Web 建议部署在同一台机器，或 MCP 对 Web 所在机器可访问

### 示例：云服务器部署

```bash
# 1. 上传代码到服务器
scp -r ./redbook user@your-server:/opt/

# 2. 服务器上
cd /opt/redbook
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 3. 用 systemd / supervisord 常驻运行 MCP 和 Web
# 4. Nginx 反向代理 8080 端口（可选，配置 HTTPS）
```

⚠️ **安全建议**：
- 公网部署时建议加认证（如 Nginx 基础认证、JWT）
- 不要将 `config.json`（含 API Key）提交到 Git

---

## 快速对照表

| 场景           | 运行位置   | 访问方式                    | 小红书账号       |
|----------------|------------|-----------------------------|------------------|
| 办公室共用     | 一台电脑   | http://&lt;内网IP&gt;:8080  | 共用 MCP 则同号  |
| 各自本地       | 每人电脑   | http://localhost:8080      | 各自账号         |
| 远程团队       | 云服务器   | https://your-domain.com     | 视部署方式而定   |

---

## 常见问题

**Q: 小伙伴访问不了我的 8080 端口？**  
A: 检查防火墙是否放行 8080，以及电脑与手机/他人电脑是否在同一局域网。

**Q: 扫码后提示未登录？**  
A: MCP 需持续运行，且与 Web 连接正常。查看终端是否有 `MCP 服务已就绪` 日志。

**Q: 数据会混在一起吗？**  
A: 采集结果、草稿、素材库存在同一数据库（`cms.db`、`outputs/`）。多人共用时内容会混合，可按需定期备份或拆分部署。
