# 小红书内容工坊

> 采集 → 分析 → 拆解 → AI 仿写 → 生图 → 一键发布

**免责声明**：仅供学习研究，请遵守小红书服务条款与当地法律法规。

---

## 5 分钟上手（小白零基础）

### 第一步：一键安装

打开终端（Terminal），进入项目目录后执行：

```bash
chmod +x install.sh
./install.sh
```

等待完成（首次约 2–3 分钟，会下载 Python 依赖和浏览器）。

### 第二步：配置 API Key（可选，用于 AI 仿写和生图）

编辑 `config.json`，填入 OpenRouter API Key：

```json
{
  "openrouter_api_key": "sk-or-v1-你的Key"
}
```

- 获取地址：https://openrouter.ai/keys  
- 也可不填，在网页里手动输入；部分模型有免费额度。

### 第三步：启动服务

**需要开两个终端：**

**终端 1**：启动 MCP（小红书采集/发布依赖）

```bash
./xiaohongshu-mcp-darwin-arm64
```

> 若无此文件，请从项目 Release 或 xiaohongshu-mcp 仓库下载对应系统版本，并放在项目根目录。

**终端 2**：启动 Web

```bash
./run.sh
```

### 第四步：打开浏览器

访问：**http://localhost:8080**

点击右上角 **扫码登录**，用小红书 App 扫码，即可开始使用。

---

## 功能一览

| 步骤 | 功能 |
|------|------|
| 1 | 采集：关键词搜索，获取爆款笔记 |
| 2 | 排行：按互动数据排序 |
| 3 | 拆解：分析笔记结构和风格 |
| 4 | AI 仿写：根据参考生成新内容 |
| 生图 | 上传解构、文生图、素材库 |
| 5 | 发布：一键/定时发布到小红书 |

---

## 常见问题

**Q: 安装时报错「未找到 Python3」？**  
A: 先安装 Python：`brew install python3`（macOS）或从 python.org 下载。

**Q: 扫码后还是未登录？**  
A: 确认终端 1 的 MCP 服务在运行，且终端无报错。

**Q: AI 仿写/生图报错？**  
A: 在 `config.json` 或网页里填入有效的 OpenRouter API Key。

**Q: 想给团队用？**  
A: 服务绑定 `0.0.0.0`，局域网其他人访问 `http://你的IP:8080` 即可。详见 [团队使用](docs/TEAM_SETUP.md)。

---

## 目录结构

```
├── app.py           # Web 入口
├── install.sh       # 一键安装
├── run.sh           # 启动 Web
├── config.json      # 配置（API Key 等）
├── templates/       # 前端页面
├── xhs_crawler/     # 采集、分析、发布逻辑
├── xhs_cms/         # 内容管理
├── img_gen/         # 生图模块
└── outputs/         # 生成结果、上传图片
```

---

## 其他命令

```bash
make setup    # 手动安装依赖
make web      # 启动 Web（等同 run.sh）
make clean    # 清理缓存
```
