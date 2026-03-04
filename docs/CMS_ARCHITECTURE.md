# 内容管理后台 — 架构规划

> 版本：v1.0 | 定位：小红书内容工坊的统一内容管理中心

---

## 一、现状与缺口

### 1.1 当前能力

| 模块 | 数据形态 | 管理能力 |
|------|----------|----------|
| 采集笔记 | notes_cache.json、CSV | 无统一入口，仅内存/文件 |
| 生成内容 | outputs/generations/*.json | /manage 简单列表、删除、去发布 |
| 图片素材 | outputs/uploads/ | 无分类、无检索 |
| 发布记录 | 无 | 发布后无追溯 |

### 1.2 核心缺口

- **无统一内容库**：采集、生成、图片分散存储，缺乏统一视图
- **生命周期断层**：从采集→生成→发布缺乏完整流水线追踪
- **检索与筛选弱**：无法按关键词、日期、状态、爆款分等维度筛选
- **协作与版本**：无草稿/版本管理，不支持多人或排期协作
- **数据沉淀不足**：发布后无反馈数据回流，难以评估内容表现

---

## 二、目标与原则

### 2.1 目标

1. **统一内容中心**：采集、生成、图片、发布在一个后台统一管理
2. **全生命周期**：从「灵感→草稿→待发布→已发布」可追溯
3. **高效检索**：多维度筛选、搜索、排序
4. **可扩展**：为后续「排期、协作、数据看板」留足空间

### 2.2 设计原则

- **渐进式**：先打通主链路，再逐步增强
- **数据优先**：用数据库替代 JSON/CSV 碎片化存储
- **API 优先**：后台以 REST API 为核心，前后端解耦

---

## 三、整体架构

```
┌─────────────────────────────────────────────────────────────────────────┐
│                        内容管理后台 (CMS)                                 │
├─────────────────────────────────────────────────────────────────────────┤
│  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐  ┌─────────────┐    │
│  │ 采集素材库   │  │ 生成内容库   │  │ 图片素材库   │  │ 发布记录    │    │
│  │ (爆款笔记)   │  │ (仿写草稿)   │  │ (AI/上传)   │  │ (已发/待发)  │    │
│  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘  └──────┬──────┘    │
│         │                │                │                │            │
│         └────────────────┴────────────────┴────────────────┘            │
│                                    │                                     │
│                          ┌─────────▼─────────┐                           │
│                          │  统一内容模型      │  (Note/Draft/Publish)     │
│                          │  + 关联关系       │                           │
│                          └─────────┬─────────┘                           │
│                                    │                                     │
│  ┌────────────────────────────────▼────────────────────────────────┐   │
│  │                    FastAPI 后端 (REST API)                         │   │
│  │  /api/cms/notes  /api/cms/drafts  /api/cms/images  /api/cms/pubs  │   │
│  └────────────────────────────────┬────────────────────────────────┘   │
│                                    │                                     │
│  ┌────────────────────────────────▼────────────────────────────────┐   │
│  │                    SQLite + 可选迁移 PostgreSQL                   │   │
│  └─────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────┘
```

---

## 四、数据模型

### 4.1 核心实体

```
┌──────────────────┐     ┌──────────────────┐     ┌──────────────────┐
│   CrawlNote      │     │   ContentDraft    │     │  PublishRecord    │
│ (采集的爆款笔记)   │     │  (生成/编辑草稿)   │     │   (发布记录)      │
├──────────────────┤     ├──────────────────┤     ├──────────────────┤
│ id               │     │ id               │     │ id               │
│ note_id (XHS)    │     │ title            │     │ draft_id (FK)    │
│ title            │     │ content          │     │ status           │
│ content          │     │ tags[]           │     │ published_at     │
│ cover_url        │     │ ref_note_ids[]   │◄────┤ xhs_note_id      │
│ viral_score      │     │ topic            │     │ xhs_url          │
│ likes/collects   │     │ images[]         │     │ ...              │
│ keyword          │     │ status           │     └──────────────────┘
│ crawled_at       │     │ created_at       │
└────────┬─────────┘     └────────┬─────────┘
         │                        │
         │  ref_note_ids          │ images
         └──────────────►┌────────▼─────────┐
                         │   ImageAsset     │  (图片素材)
                         ├──────────────────┤
                         │ id               │
                         │ path/url         │
                         │ source (crawl/   │
                         │   gen/upload)    │
                         │ created_at       │
                         └──────────────────┘
```

### 4.2 状态流转

```
[采集] CrawlNote (只读)
         │
         ▼
[生成] ContentDraft  status: draft | ready
         │
         ├── 去发布 ──► PublishRecord status: scheduled | publishing | published | failed
         │
         └── 可选：关联 CrawlNote (ref_notes)
```

### 4.3 表结构草图（SQLite）

```sql
-- 采集笔记（与现有 notes_cache 对齐）
CREATE TABLE crawl_notes (
  id TEXT PRIMARY KEY,
  note_id TEXT UNIQUE,
  title TEXT,
  content TEXT,
  cover_url TEXT,
  viral_score REAL,
  likes INTEGER, collects INTEGER, comments INTEGER,
  keyword TEXT,
  crawled_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  raw_json TEXT  -- 原始数据备份
);

-- 内容草稿（替代 outputs/generations/*.json）
CREATE TABLE content_drafts (
  id TEXT PRIMARY KEY,
  topic TEXT,
  title TEXT,
  content TEXT,
  tags TEXT,  -- JSON array
  ref_note_ids TEXT,  -- JSON array
  images TEXT,  -- JSON array of paths
  status TEXT DEFAULT 'draft',
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
  updated_at DATETIME
);

-- 发布记录
CREATE TABLE publish_records (
  id TEXT PRIMARY KEY,
  draft_id TEXT REFERENCES content_drafts(id),
  status TEXT,  -- scheduled | publishing | published | failed
  xhs_note_id TEXT,
  xhs_url TEXT,
  scheduled_at DATETIME,
  published_at DATETIME,
  error_message TEXT,
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- 图片素材（可选，用于统一管理 uploads + 生成图）
CREATE TABLE image_assets (
  id TEXT PRIMARY KEY,
  path TEXT,
  source TEXT,  -- upload | ai_generate | crawl
  related_id TEXT,  -- draft_id or note_id
  created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);
```

---

## 五、API 设计

### 5.1 路由规划

| 模块 | 方法 | 路径 | 说明 |
|------|------|------|------|
| 采集笔记 | GET | `/api/cms/notes` | 列表，支持 keyword/viral_score 筛选、分页 |
| 采集笔记 | GET | `/api/cms/notes/{id}` | 详情 |
| 草稿 | GET | `/api/cms/drafts` | 列表，支持 status 筛选、分页 |
| 草稿 | POST | `/api/cms/drafts` | 创建（由 /api/generate 写入） |
| 草稿 | GET | `/api/cms/drafts/{id}` | 详情 |
| 草稿 | PUT | `/api/cms/drafts/{id}` | 更新 |
| 草稿 | DELETE | `/api/cms/drafts/{id}` | 删除 |
| 图片 | GET | `/api/cms/images` | 列表，支持 source 筛选 |
| 发布 | GET | `/api/cms/publish-records` | 列表，支持 status 筛选 |
| 发布 | POST | `/api/cms/drafts/{id}/publish` | 发布指定草稿 |
| 统计 | GET | `/api/cms/stats` | 数量统计、趋势（可选） |

### 5.2 与现有 API 的衔接

| 现有 | 调整 |
|------|------|
| `POST /api/generate` | 成功后同时写入 `content_drafts` |
| `GET /api/generate/history` | 改为 `GET /api/cms/drafts`，或做一层兼容代理 |
| `DELETE /api/generate/history/{id}` | 改为 `DELETE /api/cms/drafts/{id}` |
| `GET /api/notes` | 采集完成后同步写入 `crawl_notes`；`GET /api/cms/notes` 提供增强筛选 |

---

## 六、前端结构

### 6.1 后台布局建议

```
/manage (内容管理后台)
├── 侧边导航
│   ├── 采集素材 (crawl notes)
│   ├── 内容草稿 (drafts)
│   ├── 图片素材 (images)
│   ├── 发布记录 (publish records)
│   └── 统计概览 (stats, 可选)
│
├── 主内容区
│   ├── 筛选栏：关键词、状态、日期、排序
│   ├── 列表/卡片视图
│   └── 详情/编辑抽屉
│
└── 操作链
    ├── 采集笔记 → 选为参考 → 生成草稿
    ├── 草稿 → 编辑 → 去发布
    └── 发布记录 → 查看小红书链接
```

### 6.2 与主流程的衔接

- 顶部保留「采集」「爆款排行」「拆解」「仿写」「发布」五步流程
- 「内容管理」作为**平行入口**：查看全量内容、筛选、批量操作、历史追溯
- 二者共享同一套 API 与数据模型

---

## 七、分阶段实施

### Phase 1：数据层统一（1–2 周）

1. 引入 SQLite 表（或扩展现有 xhs.db）
2. 采集完成时写入 `crawl_notes`
3. 生成完成时写入 `content_drafts`（与现 outputs/generations 双写，过渡期兼容）
4. 提供 `GET /api/cms/drafts` 替代现有 history 接口

### Phase 2：后台骨架（1–2 周）

1. 新建 `/manage` 多 Tab 布局（采集、草稿、图片、发布）
2. 草稿列表：分页、搜索、状态筛选
3. 草稿详情：查看、编辑、删除、去发布
4. 与主流程的「去发布」打通

### Phase 3：能力增强（2–3 周）

1. 采集笔记管理：筛选、排序、选为参考
2. 图片素材库：分类、关联草稿
3. 发布记录：状态、链接、错误信息
4. 迁移脚本：将现有 JSON/CSV 数据导入数据库

### Phase 4：进阶能力（可选）

1. 排期发布：选择草稿设置 scheduled_at
2. 简单统计：草稿数、发布数、按日趋势
3. 多账号：若 MCP 支持多账号，可增加账号维度

---

## 八、技术选型建议

| 层次 | 建议 | 说明 |
|------|------|------|
| 数据存储 | SQLite（现状）→ 可选 PostgreSQL | 单机足够时用 SQLite，多实例时迁 PostgreSQL |
| ORM | SQLModel（已用） | 与 FastAPI 生态一致 |
| 前端 | 沿用现有 HTML/CSS/JS | 或引入轻量 SPA（Vue/React）做后台 |
| 认证 | 暂不需要 | 本地工具；若对外提供服务再加 JWT/Session |

---

## 九、风险与注意

1. **数据迁移**：现有 notes_cache、generations 需平滑迁移，保留回滚能力
2. **性能**：采集/笔记量增大时，注意索引（note_id、keyword、crawled_at、status）
3. **存储路径**：图片继续用 outputs/uploads，数据库只存 path，避免重复存储
4. **发布一致性**：发布成功与否需可靠回写 PublishRecord，避免与 MCP 状态不一致

---

## 十、附录：与主流程的集成点

| 主流程步骤 | 集成点 | CMS 侧 |
|------------|--------|--------|
| 采集完成 | 写入 crawl_notes | GET /api/cms/notes 可查 |
| 选为参考 | ref_note_ids | 生成时关联 |
| AI 生成 | 写入 content_drafts | GET /api/cms/drafts 可查 |
| 去发布 | 从 draft 读取 | 发布后写入 publish_records |
| 发布成功 | MCP 回调或轮询 | 更新 publish_records.status |

---

*文档版本 v1.0 | 可作为实施蓝图使用*
