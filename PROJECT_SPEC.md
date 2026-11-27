# PhotoLibrary 项目说明文档

> 版本：v0.1  
> 当前阶段：MVP 设计阶段  
> 开发方式：以 Codex 辅助开发为主，按阶段逐步实现  
> 核心原则：Local First（本地优先）、不破坏原始照片、先完成可用 MVP，再逐步扩展

---

## 1. 项目背景

随着相机照片数量增加，仅依靠 Windows 文件夹进行管理，会逐渐出现以下问题：

- 很难快速浏览大量照片；
- 文件夹只能表达单一层级，无法同时按时间、地点、题材、设备、评分等方式组织；
- RAW、JPG、导出照片混在一起时不方便筛选；
- 后续如果需要跨设备访问、远程选片或制作线上相册，需要重新建立照片索引；
- 手工整理成本会随照片数量快速增加。

因此计划开发一个个人照片管理应用 **PhotoLibrary**。

PhotoLibrary 不负责替代原始文件系统，而是在现有照片目录之上建立一个独立的“索引层”和“浏览层”。

---

# 2. 项目目标

PhotoLibrary 的最终目标是建立一个个人智能照片库，并重点服务于旅行摄影场景。

长期核心浏览维度为：

```text
时间
+
空间 / 地区
+
旅行 / Trip
+
相册 / Album
+
标签 / Tag
```

整体能力可以逐步扩展为：

```text
本地照片目录
    ↓
照片扫描与索引
    ↓
EXIF / GPS 元数据提取
    ↓
缩略图生成
    ↓
数据库管理
    ↓
照片墙 / 时间轴 / 地图
    ↓
地区 / Trip / Album / Tag
    ↓
AI 图片理解与语义搜索
    ↓
NAS / 云端 / 远程访问
```

但当前阶段只开发 **本地 MVP**。

---

# 3. 核心设计原则

## 3.1 Local First

原始照片始终保存在用户指定的本地目录中。

例如：

```text
D:\Photos\
```

PhotoLibrary 只读取照片，并维护自己的：

- 数据库；
- 缩略图；
- 缓存；
- 配置文件。

应用本身不应强制移动、重命名或修改原始照片。

---

## 3.2 原始照片只读优先

MVP 阶段默认：

- 不删除原始照片；
- 不移动原始照片；
- 不修改 RAW 文件；
- 不修改 JPG 原文件；
- 不直接写入 EXIF；
- 不改变用户已有目录结构。

所有评分、标签、相册等信息优先存储在 PhotoLibrary 数据库中。

后续若需要“删除 / 移动 / 重命名”等能力，应独立设计，并默认提供确认与恢复机制。

---

## 3.3 数据库与照片文件解耦

照片文件仍然由文件系统管理。

数据库只记录照片的逻辑信息，例如：

```text
photo_id
file_path
file_name
capture_time
camera
lens
width
height
rating
tags
album
```

因此即使 PhotoLibrary 数据库损坏，原始照片依然存在。

---

## 3.4 渐进式开发

项目不一次性实现全部功能。

按照：

```text
扫描
→ 建库
→ 缩略图
→ 浏览
→ 筛选
→ 标签
→ 相册
→ AI
→ 远程访问
```

逐步推进。

每个阶段完成后都应保证程序可以独立运行。

---

# 4. MVP 范围

第一版 MVP 只解决一个问题：

> **让 PhotoLibrary 能扫描一个本地照片目录，并通过网页快速浏览照片及其基础信息。**

MVP 包含：

1. 指定照片根目录；
2. 递归扫描照片；
3. 提取基础文件信息；
4. 提取 EXIF；
5. 建立 SQLite 数据库；
6. 为照片生成缩略图；
7. 在网页中显示照片墙；
8. 按拍摄时间排序；
9. 查看单张照片基础信息；
10. 支持重新扫描并避免重复入库。

MVP 暂不包含：

- AI 分类；
- 人脸识别；
- 云同步；
- NAS；
- 外网访问；
- 多用户；
- 图片编辑；
- RAW 调色；
- Lightroom 同步；
- 自动移动照片；
- 自动删除照片；
- 手机 App；
- 完整 Map / Places 页面；
- Trip 行程管理。

说明：MVP 阶段虽然不实现完整地图页面，但数据模型和 EXIF 读取应为后续 GPS / Places / Map 功能保留扩展空间。

---

# 5. 推荐技术栈

## 5.1 后端

优先：

```text
Python 3.11+
FastAPI
SQLAlchemy
SQLite
Pillow
ExifTool / exifread
```

作用：

- FastAPI：提供本地 HTTP API；
- SQLAlchemy：数据库 ORM；
- SQLite：保存照片索引；
- Pillow：处理 JPG / PNG 和生成缩略图；
- ExifTool：读取照片 EXIF，尤其用于后续兼容 RAW。

MVP 初期可以先使用 Pillow / exifread。

如果 RAW 元数据兼容性不足，再引入 ExifTool。

---

## 5.2 前端

推荐：

```text
React
Vite
TypeScript
```

MVP 可优先实现：

- 照片网格；
- 时间排序；
- 图片详情页；
- 基础筛选。

暂时不追求复杂 UI。

---

## 5.3 数据库

使用：

```text
SQLite
```

数据库建议保存在：

```text
data/photolibrary.db
```

优点：

- 无需额外安装数据库；
- 适合单用户本地应用；
- 后续迁移 PostgreSQL 也比较容易。

---

## 5.4 运行形态：单端口单入口（Task 22 已实现）

日常使用推荐单进程：

```text
python scripts/run_app.py   （或双击 start.bat）
        ↓
FastAPI (127.0.0.1:8000)
  ├── /api/*      只读照片 / 逻辑照片 / 地点 API + 写入 API
  ├── /health, /docs
  └── /            frontend/dist 构建产物（index.html + hashed assets）
```

- 启动脚本会执行 `init_db()`、缺少构建产物时自动 `npm run build`（`--build` 强制重建）、检查端口占用并可自动打开浏览器。
- 前端默认使用同源 `/api`；生产不再需要 Vite/第二个端口。
- 前端开发仍可使用两进程（Vite 5173 + 后端 8000），Vite 将 `/api` 代理到后端，HMR 不受影响。
- 不引入新的 Python 依赖；运行只需要 Python，首次构建前端需要 Node/npm。
- 可选环境变量 `PHOTOLIBRARY_DATA_DIR` 可切换数据库目录（默认 `data/`；演示/测试库与真实图库隔离）。

---

# 6. 建议项目目录

```text
PhotoLibrary/
│
├── README.md
├── PROJECT_SPEC.md
├── .gitignore
│
├── backend/
│   ├── app/
│   │   ├── main.py
│   │   │
│   │   ├── api/
│   │   │   ├── photos.py
│   │   │   ├── library.py
│   │   │   └── system.py
│   │   │
│   │   ├── core/
│   │   │   ├── config.py
│   │   │   └── database.py
│   │   │
│   │   ├── models/
│   │   │   ├── photo.py
│   │   │   ├── album.py
│   │   │   └── tag.py
│   │   │
│   │   ├── services/
│   │   │   ├── scanner.py
│   │   │   ├── exif_reader.py
│   │   │   └── thumbnail.py
│   │   │
│   │   └── schemas/
│   │       └── photo.py
│   │
│   ├── tests/
│   └── requirements.txt
│
├── frontend/
│   ├── src/
│   ├── public/
│   └── package.json
│
├── data/
│   ├── photolibrary.db
│   └── thumbnails/
│
└── scripts/
    ├── scan_library.py
    └── run_dev.py
```

注意：

```text
data/
```

中的数据库和缩略图一般不提交到 Git。

---

# 7. 照片目录设计

PhotoLibrary 不强制用户修改现有目录。

例如用户照片可以继续保持：

```text
D:\Photos\
├── 2025\
├── 2026\
│   ├── 2026-08-15_旅行\
│   ├── 2026-09-01_日常\
│   └── 2026-09-15_街拍\
└── Unsorted\
```

PhotoLibrary 只保存：

```text
library_root = D:\Photos
```

然后递归扫描。

---

# 8. 第一阶段支持的图片格式

MVP 优先支持：

```text
.jpg
.jpeg
.png
```

第二阶段加入：

```text
.arw
.cr2
.cr3
.nef
.raf
.dng
.orf
.rw2
```

对于 RAW 文件：

- MVP 可以先读取 EXIF；
- 缩略图优先尝试使用 RAW 内嵌 Preview；
- 如果处理复杂，可以暂时只显示同目录 JPG；
- 后续再引入 rawpy / ExifTool。

不要为了 RAW 支持阻塞第一版 MVP。

---

# 9. 数据模型设计

## 9.1 Photo

建议字段：

```text
id
file_path
file_name
extension

file_size
file_modified_time

capture_time

width
height
orientation

camera_make
camera_model
lens_model

focal_length
aperture
shutter_speed
iso

latitude
longitude

country
region
city
district
place_name
location_source

rating
favorite

thumbnail_path

created_at
updated_at
last_seen_at
```

其中：

```text
file_path
```

必须唯一。

---

## 9.2 Tag

```text
id
name
created_at
```

照片与标签关系：

```text
Photo <-> Tag
```

为多对多。

例如一张照片可以同时拥有：

```text
街拍
夜景
人物
上海
```

---

## 9.3 Album

```text
id
name
description
cover_photo_id
created_at
updated_at
```

照片与相册同样采用多对多关系。

一张照片可以同时属于：

```text
2026年度精选
上海街拍
夜景合集
```

---


# 9.4 地区 / Places 数据设计

旅行照片是 PhotoLibrary 的核心使用场景之一，因此地区信息属于长期核心数据，而不是附属字段。

建议逐步支持：

```text
country
region / province / state
city
district
place_name
latitude
longitude
location_source
```

其中：

```text
latitude / longitude
```

表示空间坐标；

```text
country / region / city / district / place_name
```

表示可编辑的语义地点；

二者不要混成一个不可拆分字段。

---

## 9.5 地点来源

建议使用：

```text
location_source
```

区分地点信息来源，例如：

```text
exif
manual
folder
trip
geocoding
```

含义：

- `exif`：照片自身包含 GPS；
- `manual`：用户手动设置；
- `folder`：根据文件夹或批量规则赋值；
- `trip`：根据旅行 / 行程关联得到；
- `geocoding`：由 GPS 逆地理编码得到。

系统不得把推测地点伪装成原始 GPS。

---

## 9.6 无 GPS 照片处理

大量相机照片可能没有 GPS，因此 PhotoLibrary 不能要求“有 GPS 才能进入地区系统”。

未来应支持以下补充方式：

```text
单张手动设置
批量设置
按文件夹设置
按 Trip 设置
按拍摄日期 / 行程辅助判断
```

例如：

```text
2026-10_日本关西旅行
```

可以批量赋予：

```text
country = Japan
```

再进一步按日期或地点细分为：

```text
Kyoto
Nara
Osaka
```

无 GPS 的照片仍然可以显示在 Places / Trip 中，只是不能伪装成精确拍摄坐标。

## 9.6.1 地点归属数据模型（Task 16 已实现）

Task 16 建立了以下两张表；Task 17 增加了 GPS 逆地理编码自动建议、受控写入与只读查询（仍无 UI）：

```text
places
  id, name, country, region, city, district,
  latitude, longitude, created_at, updated_at

logical_photo_locations
  id
  logical_photo_id   -- 唯一；一张 Logical Photo 只有一条有效地点归属
  place_id
  source             -- gps / reverse_geocode / time_context / trip / visual_ai / manual
  confidence         -- 0 ~ 1
  confirmed          -- 用户接受该地点
  manual_override    -- 用户手工修改或指定
  created_at, updated_at
```

原则：

```text
Raw Location   照片原始 EXIF GPS，继续只保存在 photos 表，不修改、不伪装
Auto Location  自动建议：source + confidence，未确认
User Location  用户确认或手工指定：confirmed / manual_override，优先级最高
```

- 地点赋给 `Logical Photo`，不分别赋给 JPG 和 RAW。
- `manual_override = true` 必须同时 `confirmed = true`（数据库 CHECK 约束）。
- 后续自动分析只能替换未确认、非手工的记录；已确认 / 手工记录不得被静默覆盖（Task 17 已由受控写入服务保证：自动流程只更新 `confirmed = false` 且 `manual_override = false` 的记录）。
- 两张表由 `init_db()` 增量创建，不修改已有表。

## 9.6.2 时间邻近地点建议（Task 18 已实现）

对无 GPS 的 Logical Photo，用拍摄时间邻近的已定位照片推断地点，生成未确认的自动建议：

```text
锚点 = 已有点位归属 + 有拍摄时间
       （未确认的 time_context 建议不能作锚点；用户确认后可作锚点）
候选 = 有拍摄时间 + 无地点归属 + 无原始 GPS
窗口 = 默认 30 分钟（含边界），比较严格早于 / 严格晚于的最近锚点
       （拍摄时间完全相同不作为依据）
同地点 = 建议（较高置信度，0.50 ~ 0.90）
单边   = 建议（较低置信度，0.35 ~ 0.70）
不同地点 = 歧义，跳过不猜
```

- 完全离线：不联网、不读取原图，只使用数据库中的时间与已有归属。
- 时间邻近建议不会成为新的锚点，避免一次运行级联扩散；重复运行幂等。
- 写入走 Task 17 的受控路径（`source=time_context`、未确认），不会覆盖用户确认或手工地点；写入前重新校验，若目标已获得更强的自动地点或原始 GPS 则跳过。
- 命令行：`scripts/suggest_time_context_locations.py`，默认 dry-run，`--apply` 才写入。

## 9.6.3 手动 / 批量地点写入 API（Task 19 已实现）

在只读地点查询之上提供人工整理入口（仅后端，无 UI）：

```text
POST /api/places                                    创建或复用语义地点
GET  /api/places                                    地点列表（photo_count、q 搜索、分页）
PUT  /api/logical-photos/{id}/location              手工指定 / 覆盖地点（source=manual）
POST /api/logical-photos/{id}/location/confirm      确认当前自动建议（只改 confirmed）
POST /api/logical-photos/location-batch             批量手工指定（1~200，先校验后单事务写入）
```

- 人工记录（confirmed / manual_override）继续受 Task 17 的自动写入保护，不会被后续逆地理编码或时间邻近分析覆盖。
- 地点身份与自动流程一致（name + 国家/省/市/区，NULL 安全），只补空坐标。
- 本任务不含“清除地点 / 删除归属”；该能力需要在后续任务中设计“人工清除标记”，避免自动分析重新填回。
- 写入接口只监听本机、无账号体系；CORS 允许开发前端使用 GET/POST/PUT/DELETE。

## 9.6.4 地点清除 / 取消确认与地点编辑（Task 20 已实现）

新增 `logical_photo_location_clears` 表（每张 Logical Photo 最多一条），表示用户明确“这张照片没有地点”。自动分析不得再把建议填回。

```text
DELETE /api/logical-photos/{id}/location           清除地点（幂等，保留原始 GPS）
DELETE /api/logical-photos/{id}/location/confirm   取消确认自动建议（手工地点 409）
GET    /api/places/{place_id}                      地点详情（含 photo_count）
PATCH  /api/places/{place_id}                      部分编辑地点（只改传入字段）
```

- 地点查询响应新增 `cleared` 字段；清除后 auto/user/effective 为空，raw 保留。
- 手工 PUT / 批量写入会移除清除标记。
- 自动流程尊重清除标记：`save_auto_location` 返回 `cleared`；逆地理编码跳过并计数；时间邻近分析排除候选、写入前跳过。
- 仍无地点删除/合并与批量清除；留待后续任务。

## 9.6.5 按地点浏览与批量操作（Task 21 已实现）

```text
GET  /api/places/{place_id}/logical-photos        按地点分页列出 Logical Photo（只读）
POST /api/logical-photos/location-batch-clear     批量清除地点（1~200，先整体校验）
POST /api/logical-photos/location-batch-unconfirm 批量取消确认自动建议（1~200）
```

- 按地点列出的条目与 `GET /api/logical-photos` 相同（含 representative / member_count），排序为拍摄时间倒序（空时间最后）、Logical Photo ID 倒序。
- 批量清除：任一 ID 不存在则 404 且不产生部分写入；返回 `cleared` / `unchanged`。
- 批量取消确认：手工地点与没有建议的照片只跳过并计数（`skipped_manual` / `skipped_no_assignment`），不整体失败；自动且已确认的建议改为未确认，place/source/confidence 保留。
- 单张 `DELETE` 语义不变：手工地点取消确认仍返回 409。

## 9.6.6 收藏/评分、相册、旅行与聚合（Task 24 已实现）

新增增量表：

```text
albums(id, name, description, cover_logical_photo_id, created_at, updated_at)
album_photos(id, album_id, logical_photo_id, added_at, UNIQUE(album_id, logical_photo_id))
trips(id, name, description, start_date, end_date, cover_logical_photo_id, created_at, updated_at)
trip_photos(id, trip_id, logical_photo_id, added_at, UNIQUE(trip_id, logical_photo_id))
```

- 收藏 / 评分赋给 Logical Photo（更新全部成员物理照片）；`GET /api/logical-photos?favorite=true|false` 只读过滤。
- 相册 / 旅行把 Logical Photo 作为成员；封面默认第一张成员、可显式设置；删除集合只删归属关系，不删照片；成员添加采用“先整体校验再写入”。
- 地图聚合只读：`GET /api/map/summary` 按地点 / 国家 / 城市统计照片数，前端用离线 SVG 绘制。
- 设置只读：`GET /api/settings` 返回路径、数据库大小、各表数量与逆地理编码配置。
- 所有新表由 `init_db()` 增量创建；已有数据库升级前需运行一次 `init_db()`。

## 9.6.7 地图聚合 / 时间线摘要 / 地点封面（Task 25 已实现）

无新增表，全部为只读聚合：

- GET /api/timeline/summary：按代表照片的 naive capture_time 字符串分组为 年 / 月 / 日，返回每天照片数与最多 3 个封面（logical_photo_id + thumbnail_url）；日期未知单独返回；倒序。
- GET /api/map/regions：按 (country, region)（无 region 时回退 city / country）聚合地点，返回地区照片数、地点数、平均坐标、地区封面与地点列表；每个地点含照片数、坐标与最多 3 个封面；无地区信息的地点进入 unlocated。
- GET /api/places 与 GET /api/places/{id} 新增 covers（最多 3 个 {logical_photo_id, thumbnail_url}）。
- GET /api/logical-photos?date=YYYY-MM-DD：按代表照片拍摄日期精确筛选，与 favorite 等条件 AND 组合；非法日期 422。

前端使用离线 SVG 中国示意图 + 地区照片堆叠/引出标签，以及 年→月→日 时间轴 + 每日照片堆叠，不引入在线地图依赖。

---

# 9.7 Trip 数据概念

Trip 表示一次具体旅行或行程事件。

例如：

```text
2026 日本关西旅行
```

它可以包含：

```text
Kyoto
Nara
Osaka
```

Trip 与 Album 不等价。

```text
Trip
= 一次旅行 / 行程事件
```

而：

```text
Album
= 用户自由组织的照片集合
```

例如：

```text
京都夜景精选
2026年度最佳
建筑摄影
```

因此长期设计中：

```text
Trip != Album
```

建议未来 Trip 至少包含：

```text
id
name
description
start_date
end_date
cover_photo_id
created_at
updated_at
```

照片与 Trip 可以通过外键或关联表建立关系。

当前 MVP 不要求立刻实现 Trip 数据表，但数据库设计时应避免阻碍后续加入。

---

# 9.8 Map / Places 页面设计

PhotoLibrary 后续应增加一级导航：

```text
Map
```

推荐主导航：

```text
Library
Timeline
Map
Trips
Albums
Favorites
Settings
```

Map 页面是旅行照片浏览的重要入口。

推荐桌面结构：

```text
┌──────────────────────────────────────────────────────────────┐
│ PhotoLibrary      Library  Timeline  Map  Trips  Albums       │
├──────────────────────────────────────────────────────────────┤
│                                                              │
│                        世界地图                               │
│                                                              │
│         ● Japan                         ● Europe              │
│                                                              │
│                   ● China                                    │
│                                                              │
├──────────────────────────────────────────────────────────────┤
│ 当前区域：Japan                                               │
│ 1284 张照片 · 3 次旅行 · 8 个城市                             │
│                                                              │
│ Kyoto 536   Tokyo 421   Osaka 210   Nara 87                   │
│                                                              │
│ □ □ □ □ □ □ □ □                                             │
│ □ □ □ □ □ □ □ □                                             │
└──────────────────────────────────────────────────────────────┘
```

地图与照片墙应双向联动。

例如：

```text
世界
 ↓
Japan
 ↓
Kansai
 ↓
Kyoto
```

地图缩放或选择区域后：

```text
照片列表自动筛选为该区域照片
```

反过来，打开某个 Trip：

```text
2026 日本关西旅行
```

地图应自动显示该旅行涉及的地点。

---

# 9.9 地图聚合原则

禁止默认把“一张照片一个点”直接铺满地图。

照片多时应使用聚合：

```text
远距离缩放：
Japan ● 1284

继续放大：
Kyoto ● 536
Osaka ● 210
Nara  ● 87

继续放大：
Kiyomizu-dera ● 83
Gion           ● 126
Fushimi Inari  ● 71
```

因此地图需要支持：

```text
国家级聚合
地区级聚合
城市级聚合
地点级聚合
具体 GPS 点
```

实际实现时应优先使用适合前端地图的 cluster / aggregation 方案，而不是一次性渲染所有点。

---

# 9.10 地图弹出预览

点击地图聚合点或地点后，可以显示：

```text
Kyoto
536 Photos

[代表照片]
[代表照片]
[代表照片]

查看全部
```

点击具体地点：

```text
Kiyomizu-dera
83 Photos
2026-10-05

[照片预览]
```

地图页面的核心不是单纯展示地图，而是：

> 从空间位置进入照片。

---

# 9.11 地理编码原则

MVP 不依赖在线地理编码。

后续如果实现：

```text
GPS -> 国家 / 城市 / 地点
```

可以评估：

- 在线逆地理编码；
- 本地离线地理数据库。

如果使用在线服务：

- 必须允许关闭；
- 不应上传照片本身；
- 只发送必要坐标；
- 不得让地图或地理编码成为本地浏览照片的硬依赖。

**已确认（Task 17）**：用户允许联网逆地理编码，实现遵守以上全部原则。

- 默认关闭（`PHOTOLIBRARY_GEOCODING_ENABLED=0`），不设置即完全不需要联网；
- 只有显式开启且运行 `scripts/geocode_locations.py --apply` 才会请求；
- 每次请求只发送一张照片的经纬度，不发送照片、路径或元数据；联网必须 https（本机地址例外）；
- 默认 provider 为 OpenStreetMap Nominatim，请求间隔 1 秒并发送明确的 User-Agent；
- 单张失败不影响其他照片，普通 GET API 不联网、不写入；
- 自动建议只能覆盖未确认、非手工记录，用户确认/手工结果不会被静默覆盖。

---

# 10. 缩略图设计

不要直接在照片墙加载原始 JPG 或 RAW。

扫描时生成缩略图：

```text
data/
└── thumbnails/
```

缩略图建议：

```text
最长边：512 px
格式：JPEG 或 WebP
```

文件名不要直接使用原始文件名。

建议根据照片路径生成 Hash，例如：

```text
SHA256(photo_absolute_path)
```

得到：

```text
data/thumbnails/a8f135....webp
```

这样可以避免不同目录中的同名文件冲突。

---

# 11. 扫描逻辑

扫描流程：

```text
用户指定照片目录
        ↓
递归遍历文件
        ↓
判断扩展名
        ↓
查询数据库是否存在
        ↓
不存在
 ┌──────┴──────┐
 ↓             ↓
读取 EXIF      生成缩略图
 ↓             ↓
 └──────┬──────┘
        ↓
写入数据库
```

已有文件：

```text
file_path 已存在
```

则比较：

```text
file_size
file_modified_time
```

如果没有变化：

```text
跳过
```

如果发生变化：

```text
重新读取元数据
重新生成缩略图
更新数据库
```

---

# 12. 文件删除检测

如果数据库存在：

```text
D:\Photos\A.jpg
```

但重新扫描时发现文件已经不存在：

MVP 不直接删除数据库记录。

建议设置：

```text
is_missing = true
```

以后用户可以执行：

```text
清理失效记录
```

这样可以避免外接硬盘暂时没有挂载时，被误判为照片已删除。

---

# 13. MVP 页面设计

## 13.1 Library 页面

主要展示照片墙。

结构：

```text
┌──────────────────────────────────────────┐
│ PhotoLibrary              搜索   设置     │
├─────────────┬────────────────────────────┤
│ Library     │                            │
│ Timeline    │  □ □ □ □ □                │
│ Albums      │  □ □ □ □ □                │
│ Tags        │  □ □ □ □ □                │
│ Favorites   │  □ □ □ □ □                │
│             │                            │
└─────────────┴────────────────────────────┘
```

MVP 左侧实际上只需要：

```text
Library
Settings
```

但长期导航建议预留：

```text
Library
Timeline
Map
Trips
Albums
Favorites
Settings
```

当前实际导航（均已实现）：

```text
Library
Timeline
Places
Map
Trips
Albums
Favorites
Settings
```

---

## 13.2 Photo Detail 页面

点击照片后显示：

```text
照片预览

文件名
拍摄时间
相机
镜头
焦距
光圈
快门
ISO
分辨率
文件位置
```

以后增加：

```text
评分
标签
相册
AI 描述
```

---

## 13.3 Settings 页面

第一版只需要：

```text
照片根目录
重新扫描
数据库位置
缩略图目录
```

---

## 13.4 Places 页面（Task 23 已实现）

前端 Places 页面使用只读地点 API 浏览地点与照片流：

```text
#/places              地点列表（名称/行政区/坐标/photo_count；搜索 + 分页）
#/places/{place_id}   地点照片流（复用 Logical Photo 卡片与详情 Dialog）
```

- 数据来自 `GET /api/places`、`GET /api/places/{id}`、`GET /api/places/{id}/logical-photos` 与 `GET /api/logical-photos/{id}/location`。
- 照片详情 Dialog 显示有效地点（用户/自动/已清除/无地点）与原始 GPS；地点不写入原图。
- 真实图库没有地点数据时显示空状态；地点由自动识别或手工分配产生。
- 导航仍保留 Map / Trips / Albums / Favorites / Settings 的未来位置，这些仍未实现。

## 13.5 其余预设页面（Task 24 已实现）

- **Favorites**：已收藏 Logical Photo 列表，取消收藏后立即从列表移除。
- **Albums / Trips**：集合列表 + 详情照片流 + 创建 / 删除；照片通过 Library 多选工具栏加入。
- **Map**：离线 SVG 聚合视图（国家 / 城市 / 地点统计 + 点选进入地点照片流），不依赖在线瓦片。
- **Settings**：数据库与预览路径、各表数量、逆地理编码配置与维护命令，全部只读。
- **Library 多选工具栏**：Assign place、Add to album / trip、Confirm suggestions、Clear location。

## 13.6 地图 / 时间线视觉（Task 25 已实现）

- **全站中文界面**：导航与所有按钮、标题、空状态、错误提示均为简体中文；RAW/JPEG 等媒体格式与文件名保留原样。
- **地图（与地点合并）**：离线中国省级地图（34 个省级行政区均可点击，本地打包简化 GeoJSON，不依赖瓦片服务）；点击省份进入省地图，展示该省地点照片堆叠与引出线标签，点击进入地点照片流；地图页同时提供地点搜索/列表与「未识别照片」整理区。
- **时间线**：年 → 月 → 日 时间轴，每日照片以堆叠封面 + 引线呈现，点击某天打开当天照片弹窗；不平铺全部照片。
- **地点**：不再单独占导航项，合并进地图页；地点详情仍使用同一照片流入口。
- **地点识别**：地图页展示 GPS/已定位/未识别统计；自动识别（GPS 逆地理编码 + 离线时间邻近建议）后，未识别照片单独列出并支持逐张/批量分配。

## 13.7 地点索引与界面升级（Task 27 已实现）

- 分配地点弹窗三标签：已有地点 / 地点索引 / 手动新建。
- 内置地点索引 648 条：中国 400 条（城市与特别区域）、日本 72 条（都道府县与旅游城市）、常见旅游国家 176 条城市；支持中英文关键词搜索，选中后自动填入城市中心经纬度。
- 数据来源：中国城市中心点来自 DataV.GeoAtlas 边界数据（离线打包）；日本与旅游城市为手工整理的近似坐标，仅用于本地快速定位。
- 界面第二轮升级：照片库 Hero 拼贴与统计标签、衬线标题、暖色纸张背景与光斑、毛玻璃顶栏、侧边栏状态卡、胶囊按钮、统计卡片与统一卡片悬浮效果；设计参考 Immich、PhotoPrism。

## 13.8 省地图视图升级（Task 28 已实现）

- 省地图显示周边省份底图、经纬网、省份水印、角标与指北针，当前省份渐变高亮。
- 城市筛选标签可将地图缩放到单个城市，仅显示该城市的照片堆叠。
- 照片堆叠标记自动左右交错扇出，避免密集地点标签重叠；点击仍进入地点照片流。
- 省份头部照片拼贴与统计；右侧地点卡片侧栏；空省份显示引导入口。

## 13.9 地点索引交互增强（Task 29 已实现）

- 地点索引按国家筛选并列出该国城市；最近使用（localStorage）与常用旅行城市置顶。
- 地点编辑表单接入地点索引搜索，点选城市自动填充国家/省份/城市/经纬度。

## 13.10 应用内导入与照片/地图展示（Task 30 已实现）

- 新增应用内导入：`GET /api/library/import/preview` 预览文件夹，`POST /api/library/import` 后台执行扫描 / 预览图 / 归组，`GET /api/library/import/jobs/{id}` 查询进度。
- 增量归组：已有 Logical Photo 保持不动，只对新增物理照片归组；源文件夹只读。
- 照片墙支持网格 / 瀑布流切换（本地保存偏好）。
- 中国地图用照片堆叠气泡展示有照片的地区；地点索引支持「直接分配」一步建地点并分配照片。

## 13.11 图库根目录与按日期整理（Task 31 已实现）

- 新增 app_settings 表保存 library_root；GET/PUT /api/library/settings 绑定/修改图库路径，可选把旧路径前缀迁移到新路径（保留照片 ID 与整理数据，清空旧缩略图路径）。
- POST /api/library/organize/preview 只读预览：按 EXIF DateTimeOriginal 统计目标日期、无日期、冲突、已在位数量。
- POST /api/library/organize 后台整理：移动到 <图库>/<YYYY>/<YYYY-MM-DD>/，无日期到 未识别日期/；不覆盖同名文件；复制/移动可选；写整理清单；随后增量同步、缩略图、归组。

## 13.12 数据持久化与备份（Task 32 已实现）

- 整理数据保存在 SQLite；新增备份服务：create/list/restore（sqlite3 online backup），保留最近 20 份；导入/整理前自动安全备份（60 秒节流）。
- 备份目录跟随数据库位置（真实库 data/backups，隔离演示库放在各自数据目录）。
- 设置页提供立即备份、备份列表与恢复；恢复前自动备份当前状态。
- 照片墙网格/瀑布流改为明显不同的展示：网格方形裁切、瀑布流自然比例多列。

## 13.13 三种布局 / 每日备份 / 打包规划（Task 33）

- 照片墙三种布局：瀑布流（3 列自然比例）、网格（5 列方形裁切）、大图（2 列沉浸），顶栏切换并本地保存。
- 每日首次启动自动备份数据库（保留最近 20 份），设置页可手动备份/列表/恢复；导入/整理前自动安全备份。
- 打包规划：PyInstaller onedir + 内置 frontend/dist + 首次启动绑定图库并自动扫描/整理；本轮未交付安装包。

## 13.14 视觉升级 v3 与剧院布局（Task 34）

- 动态极光/颗粒背景、玻璃顶栏与侧栏、卡片悬浮与淡入、按钮流光。
- 四种照片布局：瀑布流 / 网格 / 大图 / 剧院（暗色单列沉浸）。
- 导入新照片流程：导入 → 生成预览 → 归组；可按日期整理到日期文件夹；未识别照片在地图页批量分配。

## 13.15 大图库浏览优化（Task 35）

- 照片库按月分组、吸顶月份标题、单月折叠、月份快捷导航；新照片自动进入对应月份。
- 筛选：全部 / 收藏 / 已定位 / 未识别（复用 /api/logical-photos 的 favorite/location 参数）。
- 滚动自动加载下一页（IntersectionObserver）+ 加载更多兜底 + 回到顶部。
- 剧院布局保持扁平单列沉浸，不启用月份分组。

## 13.16 搜索与时间筛选（Task 36）

- `GET /api/logical-photos` 新增 q（文件名/相机/地点名/城市/省/国家，大小写不敏感）、year、month 过滤，与 favorite/location 可组合。
- `GET /api/logical-photos/calendar` 返回年/月照片计数，供前端时间导航。
- 前端照片库增加搜索框与年/月筛选 chips；请求竞态通过请求版本号保证最新筛选结果生效。

## 13.17 搜索扩展 / URL 状态 / 首次向导 / 便携打包（Task 39）

- 搜索扩展：相册名、旅行名通过 EXISTS 子查询加入 q 匹配；标签因尚无 Tag 模型暂不支持。
- 前端搜索/筛选/年月写入 hash query（`#/library?q=&filter=&year=&month=`），刷新与前进后退保持；文件名命中高亮。
- 首次启动向导 FirstRunDialog：未绑定图库时选择文件夹并自动扫描、预览图、归组。
- 便携打包：PyInstaller onedir + frontend/dist 内置；launcher 支持 PHOTOLIBRARY_PROJECT_ROOT/PHOTOLIBRARY_DATA_DIR，便携版数据在 exe 同目录 data/；产物 release/PhotoLibrary 与 zip。
- 长列表：照片卡片 content-visibility:auto + 懒加载。

## 13.18 暗色模式（Task 41）

- `<html data-theme>` 由 App 根据 localStorage / 系统偏好写入；顶栏 theme-toggle-button 切换。
- 新增 frontend/src/dark.css（最后加载）：覆盖背景极光、玻璃顶栏侧栏、卡片、筛选/月份、设置、地图省份与统计、时间线、详情与各类弹窗。
- 便携版打包自动包含最新前端构建。

## 13.19 标签系统（Task 42）

- 新增 tags / logical_photo_tags 表；/api/tags CRUD；/api/logical-photos/tags 批量添加/移除；logical-photos 支持 tag_id 过滤，q 搜索匹配标签名，详情返回 tags。
- 前端新增标签页、批量加标签弹窗、标签筛选 chips、详情标签编辑；标签状态写入 URL。
- 便携版已包含标签与暗色模式的最新构建。

## 13.20 安装版与首次整理（Task 44）

- installer/install.ps1 + uninstall.ps1：每用户安装、开始菜单/桌面快捷方式、卸载注册表项；installed.flag 让 launcher 把数据放到 %LOCALAPPDATA%\PhotoLibrary，datadir.txt 支持自定义数据目录。
- scripts/build_installer.ps1 组装 release/PhotoLibrary-Setup 与 zip。
- FirstRunDialog 支持导入后按拍摄日期整理（loose 范围、移动、不覆盖、写清单）。

## 13.21 本地智能标签（Task 45）

- 模型：CLIP ViT-B/32 量化 ONNX（vision/text/tokenizer/config/preprocessor_config）存 data/models；hf-mirror 默认源；PHOTOLIBRARY_MODEL_MIRROR 可覆盖。
- 服务：AutoTagger 懒加载 onnxruntime + tokenizers；缩略图 224 中心裁剪、CLIP 归一化；文本 19 个默认中文标签零样本分类；softmax 置信度。
- 数据：photo_tag_suggestions（待确认建议，唯一 logical_photo_id+name）、auto_tag_processed（已处理标记）。
- API：/api/auto-tagging/status、model/download + jobs、run + jobs、suggestions、suggestions/accept、suggestions/reject。
- 前端：设置页智能标签卡片（模型状态/下载/范围/阈值/识别进度）+ 标签页待确认建议审核（接受/忽略/全部）。

## 13.22 视频/Live Photo/HEIC 与向量检索（Task 47/48）

- MediaType 增加 VIDEO；scanner 支持视频；thumbnail 使用 imageio-ffmpeg 提取封面、pillow-heif 处理 HEIC；/api/photos/{id}/file 支持 Range 流式播放。
- logical_grouping 新增 live_photo_exact（同目录同 stem 图片+视频，成员角色 standard_image/live_video）；增量归组一致。
- PhotoEmbedding/PhotoChecksum 表；embedding 构建任务、语义搜索、相似照片、重复分组；版本指纹 + memmap 矩阵缓存；查重用 sha256 + 分块 kNN（小库）/时间+大小分桶（大库）。
- 前端：视频/Live 播放、语义搜索页、查重页、视觉索引按钮。

## 13.23 缺失照片维护与相机时间校正（Task 49）

- GET /api/library/missing 统计缺失；POST /api/library/missing/purge 清理缺失物理照片与相关逻辑照片（仅数据库，不删除文件），级联清理标签/地点/相册/旅行/embedding/checksum。
- scripts/shift_camera_dates.py：按 camera_model + --days + --from 预览/修正 capture_time，写入前自动备份；本次已修正 Sony ILCE-6000 2025 年后 1415 张（-119 天）。
- SQLite 启用 WAL、synchronous=NORMAL、busy_timeout=5000、cache_size；新增 is_missing/camera_model/representative/album/trip 索引。

## 13.24 地点批量修改与旅行自动收录（Task 51）

- PlacesPage 批量选择模式：多选照片 → 修改地点（AssignPlaceDialog）/ 清除地点（chunked location batch）。
- TripCreateRequest.place_ids；POST /api/trips 在同时提供 start_date/end_date + place_ids 时，自动把日期范围内属于这些地点的 Logical Photo 写入 trip_photos（同一事务）。
- 前端新建旅行弹窗加载地点列表（可搜索多选），显示自动收录提示；创建后跳转旅行详情。

## 13.25 RAW 元数据与同名 RAW/JPG 共享（Task 52）

- exif_reader 支持 TIFF RAW（.arw/.cr2/.dng/.raf/.nef）签名与 EXIF DateTimeOriginal/GPS 解析。
- logical_grouping 新增 raw_standard_name 回退配对（同目录同 stem，一 RAW 一标准图，confidence 0.8）；exact 优先；增量分析一致。
- metadata_sync.sync_logical_member_metadata 在组内补全缺失的拍摄时间/GPS/相机字段；apply 分组后自动调用。
- scripts/backfill_raw_metadata.py 回填现有 RAW 元数据、合并同名 singleton 对（保留地点/标签/相册/旅行），应用前备份；本次真实库已执行。

## 13.26 地图 v2 与时间线 ECG（Task 53）

- 地图：SVG 视图缩放；照片卡在地图外 + SVG 引线；省级城市标签/地点 pin；PlaceStoryPanel 显示当地主题、代表照片与可自定义纪念品（localStorage）。
- 时间线：TimelinePulse SVG ECG（sqrt 高度）、Top6 地点、月份地点 chips、4 档缩放/平移/滑块、DayPhotosDialog。
- 后端 timeline summary 增加 day.locations（place_id/name/photo_count，单条 GROUP BY 查询）。

## 13.27 时间长河与地图四向展示（Task 54）

- TimelineRiver：SVG 中心主线 + 对称河面（sqrt 日照片量）、引线照片卡（日期/地点/数量）、滚轮/按钮缩放、横向滑块。
- MapCalloutOrbit：按地点方位分配到上/右/下/左四条边，DOM 测量后绘制引线；滚轮缩放；邻省 SVG 可点击跳转。
- 地图 mosaic 背景使用地点 covers；PlaceStoryPanel 的 coverLogicalPhotoId 作为地图标志图；可勾选同时 setLogicalPhotoFavorite。

## 13.28 时间长河、地图城市边界与地点记忆（Task 55）

- TimelineRiver：真实日期间距、旅行章节括号、原生 non-passive wheel 缩放（不滚页）、水墨河面与引线卡片。
- MapCalloutOrbit：四向卡片 + 测量引线；MapPage 原生 wheel 缩放；邻省点击跳转。
- 省级城市边界：frontend/public/map-data/provinces/{adcode}.json（DataV 简化，仅访问过的省份），前端投影绘制并高亮有照片城市。
- PlaceMemory 后端模型/API：GET/PUT /api/places/{id}/memory、GET /api/place-memories；cover 必须属于该地点；favorite 过滤用于选收藏照片作为标志图。

## 13.29 地图双视图、全国城市边界、纪念品上传（Task 56）

- MapPage 支持 split/full 两种视图（localStorage 记忆）；全屏地图适配窗口高度，省级地图全屏。
- 城市边界：frontend/public/map-data/provinces/{adcode}.json，共 33 个省级地区（DataV 简化）。
- PlaceMemory 增加 image_filename；POST/GET/DELETE /api/places/{id}/memory/image；前端可上传/移除纪念品图片；真实库已执行 ALTER TABLE 添加 image_filename。
- TimelineRiver 去掉标题，支持横向/纵向、真实日期间距、章节重命名/合并（localStorage）、原生 wheel 缩放不滚页。
- PhotoDetailDialog 地点区可“设为地点标志图”，与收藏夹双向联动。

## 13.30 全屏地图 / 全屏纵向时间线（Task 57）

- MapPage full 模式固定覆盖 window（z-index 200），全宽全高；split/full 本地记忆。
- Timeline vertical 模式固定覆盖 window；横向比例滑块；卡片多图并排；宽屏取消 1500px 布局上限。
- 省级城市数据 33 个文件（台湾缺失）；地图卡与时间线卡 PhotoStack 改为并排多图。

---

# 14. API 初步设计

MVP 可以包含：

```text
GET /api/photos
```

获取照片列表。

支持：

```text
?page=1
&page_size=100
&sort=capture_time_desc
```

---

```text
GET /api/photos/{id}
```

查看单张照片信息。

---

```text
POST /api/library/scan
```

启动扫描。

请求：

```json
{
  "path": "D:\\Photos"
}
```

---

```text
GET /api/library/status
```

返回：

```json
{
  "total_photos": 12034,
  "scanned": 9500,
  "status": "running"
}
```

---

```text
GET /api/thumbnails/{photo_id}
```

读取缩略图。


后续进入 Places / Map 阶段后，可增加：

```text
GET /api/places
GET /api/places/countries
GET /api/places/cities
GET /api/places/{id}/photos
GET /api/map/clusters
```

其中地图 API 应优先返回聚合结果，而不是一次返回所有照片 GPS 点。

---

# 15. 后续功能路线

## Phase 1：本地照片索引

目标：

> 能够扫描照片，并建立 SQLite 数据库。

功能：

- 文件扫描；
- EXIF；
- GPS 原始坐标读取；
- SQLite；
- 去重；
- 增量扫描。

---

## Phase 2：照片浏览

目标：

> 浏览器中快速查看照片。

功能：

- 缩略图；
- 照片墙；
- 图片详情；
- 时间排序；
- 分页 / 懒加载。

---

## Phase 3：时间与地区基础

功能：

- 时间轴；
- 地区字段；
- Places 数据结构；
- 手动 / 批量补充地点；
- 地区统计页；
- 无 GPS 照片的地区归类。

---

## Phase 4：地图浏览

目标：

> 可以通过地图浏览旅行照片。

功能：

- Map 一级页面；
- 地图聚合；
- 国家 / 城市 / 地点分层；
- 地图与照片墙联动；
- 地点弹出照片预览；
- 有 GPS 与无 GPS 照片的区分展示。

---

## Phase 5：旅行 / Trip

功能：

- 创建 Trip；
- 起止日期；
- 旅行封面；
- 城市 / 地点关联；
- 照片关联；
- Map 与 Trip 联动；
- 按旅行浏览照片。

---

## Phase 6：人工整理

功能：

- 星级；
- 收藏；
- 标签；
- 相册；
- 筛选；
- 批量操作。

---

## Phase 7：智能整理

功能：

- CLIP 图片向量；
- 自动标签；
- 相似图片；
- 重复照片检测；
- 模糊 / 失焦检测；
- AI 语义搜索。

例如：

```text
海边落日

夜晚的城市

足球比赛

适合做壁纸的照片
```

---

## Phase 8：人物与地点增强

功能：

- 人脸聚类；
- 人物相册；
- 更精细的地点聚类；
- 逆地理编码；
- 地点名称补全。

注意：

人物识别属于隐私敏感功能，应默认仅在本地完成。

---

## Phase 9：远程访问

可能架构：

```text
本地照片
   ↓
PhotoLibrary Agent
   ↓
元数据 / 缩略图同步
   ↓
服务器
   ↓
网页 / 手机浏览器
```

原则：

原始 RAW 可以保持本地。

服务器只保存：

- 缩略图；
- 元数据；
- 标签；
- 相册；
- 评分；
- Trip；
- Places 信息。

---

# 16. 开发约束

Codex 开发时必须遵守以下规则。

## 16.1 不允许修改原照片

除非未来明确增加文件管理功能，否则：

```text
禁止删除
禁止移动
禁止重命名
禁止覆写
```

任何照片文件。

---

## 16.2 每个阶段必须可运行

不要一次实现所有功能。

例如第一阶段只做：

```text
扫描 + 数据库
```

确认运行正常后再开发缩略图。

---

## 16.3 优先简单实现

不要过早：

- Docker 化；
- 微服务化；
- Kubernetes；
- Redis；
- PostgreSQL；
- 消息队列；
- 分布式任务。

这是个人本地应用。

优先保证：

```text
简单
稳定
可维护
数据安全
```

---

## 16.4 Windows 优先

当前主要运行环境：

```text
Windows
```

代码必须正确处理：

```text
D:\Photos
```

这类 Windows 路径。

路径操作统一使用：

```python
pathlib.Path
```

不要手工拼接：

```python
"D:\\" + folder
```

---

# 17. Codex 协作规则

每次让 Codex 开发时，只给一个明确阶段。

例如：

```text
请阅读 PROJECT_SPEC.md。

当前只实现 Phase 1 的第一步：

建立 Python 后端项目骨架。

要求：

1. 创建 backend/app 目录；
2. 使用 FastAPI；
3. 添加 SQLite；
4. 创建 Photo 数据模型；
5. 创建 /health API；
6. 不实现照片扫描；
7. 不实现前端；
8. 不实现 AI；
9. 完成后说明新增文件；
10. 给出运行命令。
```

完成并测试后，再进入下一任务。

---

# 18. 推荐 Codex 开发顺序

建议严格按照以下顺序：

```text
Task 01
建立 Git 项目和 Python 后端骨架

Task 02
SQLite 数据库初始化

Task 03
Photo 数据模型

Task 04
本地照片目录扫描器

Task 05
EXIF 读取（包括 GPS）

Task 06
增量扫描与 missing 检测

Task 07
缩略图生成

Task 08
照片 REST API

Task 09
React 前端初始化

Task 10
照片墙

Task 11
照片详情页

Task 12
Settings 页面

Task 13
时间轴

Task 14
地区 / Places 基础数据与统计

Task 15
手动 / 批量地点补充

Task 16
Map 页面基础

Task 17
地图聚合与照片联动

Task 18
评分 / Favorite

Task 19
Tag

Task 20
Album

Task 21
Trip / 旅行管理

Task 22
Trip 与 Map 联动

Task 23
搜索与筛选
```

AI 功能放在上述基础功能稳定以后。

说明：

- 地图与 Trip 已提升为正式产品能力；
- 但仍然不应提前到 Task 01～08 之前开发；
- 前期优先保证扫描、EXIF、GPS、数据库和缩略图稳定；
- 地区数据结构需要为后续地图保留扩展能力，但不要过早复杂化。

---

# 19. 第一阶段验收标准

Phase 1 完成时，应做到：

用户配置：

```text
D:\Photos
```

执行：

```text
python scripts/scan_library.py
```

输出类似：

```text
PhotoLibrary Scanner

Library:
D:\Photos

Scanning...

Found files:       12,532
Supported photos:  10,842
New photos:        10,810
Updated photos:    32
Skipped:           0
Errors:            0

Database:
data/photolibrary.db

Done.
```

然后数据库中可以查询到：

```text
文件名
路径
拍摄日期
相机
镜头
ISO
快门
光圈
焦距
```

达到这一目标后，再进入网页照片墙开发。

---

# 20. 当前最近一步

当前不开发完整应用。

下一步只执行：

> **Task 01：建立 PhotoLibrary 项目骨架。**

Task 01 的目标：

```text
PhotoLibrary/
├── backend/
├── frontend/
├── data/
├── scripts/
├── README.md
├── PROJECT_SPEC.md
└── .gitignore
```

并让后端：

```text
FastAPI
```

成功运行。

访问：

```text
http://127.0.0.1:8000/health
```

返回：

```json
{
  "status": "ok"
}
```

确认 Task 01 正常以后，再进入数据库设计与照片扫描。

---

# 21. 项目长期目标

最终 PhotoLibrary 希望形成：

> 一个以本地原始照片为核心，能够通过“时间 + 空间 + 旅行”重新浏览个人摄影经历，并逐步具备照片索引、整理、地图浏览、搜索、AI 理解和可选远程访问能力的个人照片管理系统。

最终理想体验：

```text
打开 PhotoLibrary
    ↓
查看时间轴 / 世界地图 / Trips
    ↓
进入某个国家或城市
    ↓
进入某次旅行
    ↓
浏览全部照片
    ↓
筛选精选照片
```

最重要的不是一次实现所有功能，而是保证：

```text
原始照片安全
+
时间与地点索引可靠
+
照片管理方便
+
系统可以持续扩展
```