# PhotoLibrary

PhotoLibrary 是本地优先的个人照片库。原始照片保留在用户指定的目录中；后续的索引和浏览功能会以只读方式处理照片。

当前已完成全部预设页面（界面全中文）：**照片库 / 时间线 / 地点 / 地图 / 旅行 / 相册 / 收藏 / 设置**，以及收藏/评分、多选地点整理、相册、旅行、地图聚合与设置。单端口一键运行（Task 22），地点后端能力 Task 16–21，预设页面 Task 24，地图/时间线/地点堆叠视图 Task 25。数据库固定保存在 `data/photolibrary.db`，其余功能按 [项目说明](PROJECT_SPEC.md) 和 [开发规范](AGENTS.md) 分阶段实现。

## 日常使用：单入口启动（Task 22）

日常浏览只需要**一个进程、一个地址**。在项目根目录：

```powershell
# 方式一：双击 start.bat
# 方式二：命令行
.\.venv\Scripts\python.exe scripts\run_app.py
```

默认打开 <http://127.0.0.1:8000/>，同一个端口同时提供前端页面、缩略图和 `/api` 接口，不再需要单独启动 Vite。

- 启动时执行 `init_db()`（只增量创建缺失表，不删除数据），并自动打开浏览器。
- 首次运行或 `frontend/dist` 不存在时自动执行 `npm run build`；前端代码改动后用 `--build` 强制重建（或删除 `frontend/dist` 再启动）。
- 端口被占用时会给出提示，可用 `--port 8001` 换端口；`--no-browser` 不自动打开浏览器；`--host` 可改监听地址。
- 运行只需要 Python（首次构建需要 Node/npm）。`data/` 中的数据库和缩略图仍是运行时数据，不提交到 Git。
- **不要把 `--host` 改成 `0.0.0.0` 或通过隧道暴露到网络**：写 API 没有账号/认证，默认只适合本机使用。
- 可选：设置环境变量 `PHOTOLIBRARY_DATA_DIR` 可把数据库目录切换到别处（默认 `data/`；用于演示/测试库时不会影响真实图库）。

## 开发模式：前后端分离运行

需要前端热更新（HMR）时，才需要两个终端：
```powershell
# 终端 1：后端
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 终端 2：前端（Vite 会把 /api 代理到 127.0.0.1:8000）
cd frontend
npm run dev
```

打开 <http://127.0.0.1:5173/>。前端默认使用同源 `/api`（生产为 8000，开发由 Vite 代理）；只有后端不在同源地址时才需要复制 `.env.example` 为 `.env.local` 并设置 `VITE_API_BASE_URL`。`.env.local`、`node_modules/` 和 `dist/` 均不提交到 Git。

## 本地运行（仅后端 / API 调试）

推荐 Python 3.11 或更新版本。在项目根目录执行：

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

访问 <http://127.0.0.1:8000/health>，应返回：

```json
{"status":"ok"}
```

`frontend/` 已包含可运行的 React 前端。`data/` 中的数据库和缩略图属于运行时数据，不提交到 Git。

## 数据库初始化与验证

在 `backend/` 目录执行：

```powershell
..\.venv\Scripts\python.exe -c "from app.core.database import init_db; init_db()"
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

`init_db()` 会创建 `data/`、SQLite 文件及已注册的 `photos`、`logical_photos`、`logical_photo_members` 表；重复执行初始化是安全的。`file_mtime_ns` 保存文件修改时间的纳秒级 Unix 时间戳。`capture_time` 保留 EXIF 中可能无时区的拍摄时间；`created_at` 和 `updated_at` 按 UTC 保存。

## 只读目录扫描

在项目根目录执行：

```powershell
.\.venv\Scripts\python.exe scripts\scan_library.py "照片根目录"
```

扫描器递归统计文件扩展名和媒体类型，只读取目录项及文件系统元信息。Task 04 的 `supported_photos` 仍仅计 JPG/JPEG/PNG，`unsupported_files` 表示不在这份旧列表中；新 `media_assets` 列表则包含标准图像、RAW 和编辑媒体。扫描结果仅保存在内存中。真实测试照片目录 `picture/` 已加入 Git 忽略规则。

## 只读 EXIF 读取

`app.services.media_types.classify_media(path)` 根据大小写不敏感的扩展名返回 `STANDARD_IMAGE`、`RAW_IMAGE`、`SIDECAR`、`EDITED_MEDIA` 或 `OTHER`。`app.services.exif_reader.read_metadata(path)` 自动使用 ExifRead 读取 JPG/JPEG、PNG、NEF 的 EXIF，返回 `PhotoMetadata` 与 `success`、`skipped` 或 `error` 状态；其他 RAW、sidecar 和编辑媒体暂只分类并跳过。XMP/ACR 内容不会被打开。

在项目根目录可进行单文件只读检查：

```powershell
$env:PYTHONPATH = (Resolve-Path backend).Path
.\.venv\Scripts\python.exe -c "from pathlib import Path; from app.services.exif_reader import read_metadata; print(read_metadata(Path('照片文件路径')).metadata_status)"
```

相机 EXIF 拍摄时间保留无时区的本地时钟值，曝光参数返回数值，GPS 仅在存在有效成对坐标时返回。

## 数据库同步

以下命令会写入屏幕显示的 `data/photolibrary.db`；原始照片目录始终只读：

```powershell
.\.venv\Scripts\python.exe scripts\sync_library.py "照片根目录"
```

`photos` 表一行代表一个物理媒体文件。标准图像、RAW 与编辑媒体进入索引，XMP/ACR 和其他文件只计数、不入库。已有文件按路径、大小和 `mtime_ns` 比较；未变更文件只更新 `last_seen_at`，不重读 EXIF。只有整轮目录扫描无访问错误时，才会把当前根目录下未见到的记录标记为 `is_missing`，不会删除记录。EXIF 读取错误不会阻止文件字段入库。同步命令不生成缩略图，也不合并同名 RAW/JPG。

## Logical Photo 归组

从项目根目录执行默认的只读分析；只有显式加 `--apply` 才写入两张 Logical Photo 表：

```powershell
.\.venv\Scripts\python.exe scripts\group_logical_photos.py
.\.venv\Scripts\python.exe scripts\group_logical_photos.py --apply
```

每条 `photos` 记录仍代表独立的物理资产。自动 RAW/JPG 双成员组必须同目录、文件主干一致、候选唯一，拍摄时间一致到秒，并通过相机型号、ISO、焦距、光圈、快门的严格核对；不通过者各自保留为单例。双成员组默认用标准图像作代表。SQLite 连接启用外键检查，Member 的 `photo_id` 也有唯一约束。分析只查询数据库，不打开原始照片或 WebP；再次 `--apply` 在已有归组与分析结果完全一致时不写入。若现有归组与新计划不同，命令会停止，不会隐式重建或覆盖未来的手工归组。

## 地点 / Location 数据模型

Task 16 建立了地点归属的基础数据结构：新增 `places` 与 `logical_photo_locations` 两张表。Task 17 在其上增加 GPS 自动建议、受控写入与只读查询（见下一节）。

- `places` 保存可编辑的语义地点：`name`（必填）、`country`、`region`、`city`、`district`、`latitude`、`longitude` 与时间戳。国家 / 省 / 市 / 区保持为独立字段，不合并成不可拆分的字符串；坐标带范围约束（纬度 -90~90，经度 -180~180）。
- `logical_photo_locations` 表示“某个 Logical Photo 的地点归属”，因此 JPG+NEF 双成员组只需整理一次。每张 Logical Photo 最多一条记录（`logical_photo_id` 唯一），同一个 `place_id` 可以被多张照片共享。
- 记录包含 `source`（gps / reverse_geocode / time_context / trip / visual_ai / manual）、`confidence`（0~1）、`confirmed`、`manual_override`。`confirmed` 表示用户接受该地点，`manual_override` 表示用户手工修改或指定；数据库约束保证手工覆盖必须同时已确认，后续自动分析必须跳过这两类记录。
- 原始 GPS 继续只保存在 `photos.latitude/longitude` 等原始字段中；这两张表不修改、也不伪装原图 GPS。
- 两张表由 `init_db()` 以增量方式创建（`create_all`），不修改已有表。创建命令：

```powershell
cd backend
..\.venv\Scripts\python.exe -c "from app.core.database import init_db; init_db()"
```

## GPS 自动地点识别（Reverse Geocoding）

Task 17 在 `places` / `logical_photo_locations` 之上增加 GPS 自动建议，并保持 Local First：

- **默认关闭**：不设置环境变量时程序完全不需要联网，浏览、扫描、缩略图与 Timeline 均不受影响。
- **显式开启**后才可能发出请求；开启后每次只向配置的 provider 发送一张照片的经纬度，不上传照片文件、路径或元数据。
- **受控写入**：自动流程只能新增或更新 `confirmed = false` 且 `manual_override = false` 的建议；用户确认或手工指定的记录永远不会被自动分析覆盖。
- **失败隔离**：单张照片的 provider 错误、网络错误或写入错误会记录并继续处理其他照片，不会中断整批任务。
- 真实图库中 194 张逻辑照片的 GPS 目前全为空，因此在本机运行该命令不会产生联网请求。

环境变量（在运行脚本的终端中设置）：

| 变量 | 默认值 | 说明 |
| --- | --- | --- |
| `PHOTOLIBRARY_GEOCODING_ENABLED` | `0` | 设为 `1/true/yes/on` 才启用联网逆地理编码 |
| `PHOTOLIBRARY_GEOCODING_ENDPOINT` | `https://nominatim.openstreetmap.org/reverse` | 必须是 https（本机地址允许 http） |
| `PHOTOLIBRARY_GEOCODING_USER_AGENT` | `PhotoLibrary/0.1 ...` | 请求标识，遵守 provider 使用政策 |
| `PHOTOLIBRARY_GEOCODING_TIMEOUT_SECONDS` | `10` | 单次请求超时 |
| `PHOTOLIBRARY_GEOCODING_MIN_INTERVAL_SECONDS` | `1` | 请求间隔（Nominatim 要求不超过 1 次/秒） |

使用流程（项目根目录）：

```powershell
# 1) 只分析：不联网、不写入
.\.venv\Scripts\python.exe scripts\geocode_locations.py

# 2) 显式启用后写入自动建议（--limit 限制本次数量，--refresh 重算已有自动建议）
$env:PHOTOLIBRARY_GEOCODING_ENABLED = "1"
.\.venv\Scripts\python.exe scripts\geocode_locations.py --apply --limit 20
```

只读 API（普通 GET，绝不联网、绝不写入）：

```text
GET /api/logical-photos/{logical_photo_id}/location
```

返回 `logical_photo_id`、原始 `raw` GPS、当前 `auto` 自动建议、`user` 用户确认或手工地点，以及综合后的 `effective`（user 优先于 auto）。没有 GPS 且没有地点归属时各字段为 `null`。

## 无 GPS 照片的时间邻近地点建议

Task 18 增加一个完全离线的保守推断：用“时间上邻近的已定位照片”为无 GPS 照片生成未确认的 `time_context` 建议。不联网、不读取原图。

规则：

- **锚点**：已有点位归属、有拍摄时间的 Logical Photo（用户确认/手工、GPS 逆地理编码等）。**未确认的时间邻近建议不会成为锚点**，因此一次运行不会级联扩散；用户确认后的地点则视为用户地点，可以作为锚点。
- **候选**：有拍摄时间、没有任何地点归属、且自身没有任何原始 GPS 的照片；有 GPS 的照片交给逆地理编码流程。
- **判定**：只比较时间上严格早于 / 严格晚于目标的最近锚点，默认窗口 30 分钟（含边界）；拍摄时间完全相同的锚点不作为依据。
  - 前后锚点指向同一地点 → 较高置信度建议；
  - 只有一侧有锚点 → 较低置信度建议；
  - 前后锚点指向不同地点 → 视为歧义，跳过（不猜测）。
- 建议以 `source=time_context`、`confirmed=false`、`manual_override=false` 写入，同样走 Task 17 的受控写入：不会覆盖用户确认或手工地点。
- 写入前会重新检查：若目标后来已经获得更强的自动地点（如逆地理编码）或出现了原始 GPS，则跳过这条过时建议。

使用方式（项目根目录，默认只分析、不写入）：

```powershell
# 1) 只分析：打印锚点、候选、建议与歧义数量，不写入、不联网
.\.venv\Scripts\python.exe scripts\suggest_time_context_locations.py

# 2) 写入未确认建议（可限制窗口与数量）
.\.venv\Scripts\python.exe scripts\suggest_time_context_locations.py --apply --window-minutes 30 --limit 50
```

当前真实图库没有任何已定位锚点（194 张逻辑照片 GPS 全为空、也没有地点归属），因此现在运行会得到 0 条建议；该功能需要先有已定位照片作为锚点。

## 地点写入 API（Task 19）

在只读地点查询之上增加手动/批量写入。所有写入只改 `data/photolibrary.db`，不触碰原始照片。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `POST` | `/api/places` | 创建或复用语义地点（身份 = name + country + region + city + district，NULL 安全；只补空坐标） |
| `GET` | `/api/places` | 只读地点列表，含 `photo_count`；支持 `q` 名称/城市/国家搜索、`page`、`page_size` |
| `PUT` | `/api/logical-photos/{id}/location` | 用户手工指定 / 覆盖地点：写入 `source=manual`、`confidence=1.0`、`confirmed=true`、`manual_override=true` |
| `POST` | `/api/logical-photos/{id}/location/confirm` | 确认当前自动建议：只把 `confirmed` 置为 true，保留原 place/source/confidence；没有建议时返回 409 |
| `POST` | `/api/logical-photos/location-batch` | 批量手工指定同一地点（1~200 个 Logical Photo，先整体校验再写入，任一缺失则 404 且不产生部分写入） |

语义说明：

- 地点赋给 Logical Photo，不分别赋给 JPG 和 RAW；写入后即使之后运行逆地理编码或时间邻近分析，也不会覆盖已确认/手工记录。
- `PUT` 是显式用户动作，允许替换此前的自动建议或旧的手工地点；`confirm` 只接受现有建议、不换地点。
- 本任务暂不提供“清除地点 / 删除归属”接口（后续任务再加入，避免自动分析把清除结果重新填回）。
- 写入 API 仅监听本机、无账号体系，请只在可信的本地环境使用；CORS 已允许开发前端的 GET/POST/PUT/DELETE。

示例（PowerShell，服务已启动）：

```powershell
# 创建/复用地点
$place = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/places' -ContentType 'application/json' -Body '{"name":"伏见稻荷大社","country":"Japan","city":"Kyoto"}'
# 给某张 Logical Photo 手工指定地点
Invoke-RestMethod -Method Put -Uri 'http://127.0.0.1:8000/api/logical-photos/123/location' -ContentType 'application/json' -Body ('{"place_id":' + $place.place.id + '}')
# 批量指定
Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8000/api/logical-photos/location-batch' -ContentType 'application/json' -Body ('{"logical_photo_ids":[1,2,3],"place_id":' + $place.place.id + '}')
```

## 地点清除 / 取消确认与地点编辑（Task 20）

补齐人工整理闭环，核心是**“用户明确清除 = 以后自动分析不得再填回”**：新增 `logical_photo_location_clears` 表（每张 Logical Photo 最多一条），作为人工“无地点”决定；自动逆地理编码与时间邻近分析都会跳过这些照片。

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `DELETE` | `/api/logical-photos/{id}/location` | 清除地点：删除地点归属并写入清除标记；幂等；响应 `cleared=true`，原始 GPS 仍保留 |
| `DELETE` | `/api/logical-photos/{id}/location/confirm` | 取消确认自动建议：把 `confirmed` 置回 false，保留 place/source/confidence；手工地点返回 409（请用清除或重新指定） |
| `GET` | `/api/places/{place_id}` | 地点详情：地点字段 + `photo_count` |
| `PATCH` | `/api/places/{place_id}` | 部分编辑地点：name/country/region/city/district/latitude/longitude；只改传入字段，可置空可选字段；不影响照片归属 |

规则：

- 地点查询响应新增 `cleared` 布尔字段；清除后 `auto`/`user`/`effective` 为 null，但 `raw` 原始 GPS 不删除、不伪装。
- 手工指定（PUT）或批量指定会移除清除标记，即“用户重新指定地点”覆盖“无地点”决定。
- 取消确认只适用于自动建议（`source != "manual"` 且未手工覆盖）；取消后该照片可被后续自动分析更新。
- 自动流程对清除标记的处理：`save_auto_location` 返回 `cleared`；逆地理编码批处理跳过并计入 protected；时间邻近分析不再把该照片作为候选，写入前发现清除则跳过。
- 本任务仍不含地点删除/合并、批量清除；这些留待后续 UI/整理任务设计。

## 按地点浏览与批量地点操作（Task 21）

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/api/places/{place_id}/logical-photos` | 按地点分页列出 Logical Photo，条目与 `/api/logical-photos` 相同，按拍摄时间倒序（空时间最后）、ID 倒序；只读 |
| `POST` | `/api/logical-photos/location-batch-clear` | 批量清除地点（1~200 张）；先整体校验 ID，任一缺失则 404 且不写入；返回 `cleared` / `unchanged` |
| `POST` | `/api/logical-photos/location-batch-unconfirm` | 批量取消确认自动建议（1~200 张）；手工地点与无建议照片只跳过并计数，不报错；返回 `unconfirmed` / `unchanged` / `skipped_manual` / `skipped_no_assignment` |

单张路径 `DELETE .../location`、`DELETE .../location/confirm` 的语义不变（手工取消确认仍返回 409）。批量请求中的重复 ID 会去重后计数。

## 生成预览图

同步入库后，在项目根目录执行：

```powershell
.\.venv\Scripts\python.exe scripts\generate_thumbnails.py
```

命令直接使用 `photos` 表中的原始文件路径；已有有效预览会跳过。如需重新生成可加 `--force`。预览统一为最长边不超过 512 px、质量 83 的 WebP，保存在 `data/thumbnails/<指纹前两位>/<SHA256 指纹>.webp`。指纹由已入库的规范路径、文件大小和 `mtime_ns` 计算；数据库 `thumbnail_path` 保存相对于项目根目录的路径。原图始终只读，旧预览暂时保留。

## 只读照片 API

启动后访问 `http://127.0.0.1:8000/docs` 查看接口。`GET /api/photos` 返回 `items`、`page`、`page_size`、`total`、`pages`；默认每页 50 条，最多 200 条，按拍摄时间倒序，同一时间按 ID 倒序，缺失拍摄时间排在最后。可以用 `?extension=.jpg` 或 `?extension=.nef` 筛选物理媒体记录。

`GET /api/photos/{photo_id}` 返回单张照片详情。列表仅返回 `/api/photos/{photo_id}/thumbnail` 形式的 `thumbnail_url`，不会暴露原图或缓存的磁盘路径；详情在当前本地单用户模式下返回原图 `file_path`。`GET /api/photos/{photo_id}/thumbnail` 只读取 `data/thumbnails/` 内已有的 WebP；不存在或缓存路径越界时返回 404，不会在 HTTP 请求中生成预览或读取原图。开发 CORS 仅允许 `http://localhost:5173` 和 `http://127.0.0.1:5173`。

`GET /api/logical-photos` 返回用户视觉上的逻辑照片，每组 RAW/JPG 只出现一次；列表包含成员数和代表物理照片信息，代表版本的 `thumbnail_url` 沿用 `/api/photos/{photo_id}/thumbnail`。默认每页 50 条，最多 200 条，按代表版本拍摄时间倒序，同一时间按 Logical Photo ID 倒序，空时间排最后。`GET /api/logical-photos/{id}` 返回全部已归组的物理版本及其本地路径；代表版本先于其他标准图片、RAW 和编辑媒体。`GET /api/logical-photos/status` 只读返回物理照片数、已归组数、未归组数、逻辑照片数和归组是否完整。普通 GET 不运行归组，也不修复未归组照片；`/api/photos` 始终是物理资产 API。

## Timeline 时间轴

Timeline 不新增后端接口，直接复用 `GET /api/logical-photos` 的只读分页数据。前端按代表版本的 `capture_time` 在浏览器内分为 Year → Month → Day 三层层级，每层显示照片数量，并使用与 Library 相同的 Logical Photo 卡片和只读详情 Dialog。

- `capture_time` 是无时区的 EXIF 拍摄时间，分组只做字符串切片（年、月、日），不创建 `Date`、不做 UTC 转换，也不会因浏览器时区把照片移动到相邻日期。
- 缺失或无法解析 `capture_time` 的逻辑照片统一进入 `Unknown date` 分组，不根据文件名、目录名或文件修改时间猜测日期。
- 分页仍为每页 50 条，底部 `Load more` 逐页追加；追加后重新分组，因此跨页的同一天会正确合并。
- 侧边栏 `Library` / `Timeline` 通过 URL hash（`#/library`、`#/timeline`）切换；已访问过的页面保留在内存中，返回时不会重新加载分页，并恢复之前的滚动位置。
- 该页面只读：不触发扫描、归组、地点或任何数据库写入。

## Places 页面（Task 23）

侧边栏新增 **Places**，使用地点 API 提供地点浏览：

- `#/places`：地点列表，显示名称、国家/省/市、坐标与 `photo_count`；支持按名称/城市/国家搜索、分页。
- `#/places/{id}`：某个地点的照片流（与 Library 相同的 Logical Photo 卡片、`2 versions` 标识和只读详情 Dialog），提供返回全部地点的链接与分页。
- 照片详情 Dialog 新增 **Location** 区域：显示有效地点（用户确认/手工 → Manual/Confirmed；自动建议 → Suggested），以及原始 GPS 坐标；没有地点时显示 `No location assigned`，被清除时显示 `Location cleared`。
- 数据来源：`GET /api/places`、`GET /api/places/{id}`、`GET /api/places/{id}/logical-photos`、`GET /api/logical-photos/{id}/location`。
- 当前真实图库没有任何地点（GPS 全空、未做手工分配），因此 Places 页面会显示空状态；地点需要由逆地理编码、时间邻近建议或手工分配产生（见前文地点章节）。

## 收藏 / 评分与多选整理（Task 24）

- 照片卡片右上角爱心可直接收藏/取消收藏；详情 Dialog 增加 **Favorite & rating**（1~5 星，可 Clear）。
- `Favorites` 页面只列出已收藏的逻辑照片；取消收藏后立即从列表移除。
- Library 的 **Select photos** 进入多选模式，底部工具栏支持：
  - **Assign place**：搜索已有地点或新建地点，把选中照片批量赋给该地点；
  - **Add to album / Add to trip**：加入已有相册/旅行，或直接新建；
  - **Confirm suggestions**：批量确认自动地点建议（手工地点会保留并计数）；
  - **Clear location**：批量清除地点（写入人工清除标记，后续自动分析不会再填回）。
- 相关 API：`PUT /api/logical-photos/{id}/favorite`、`PUT /api/logical-photos/{id}/rating`、`GET /api/logical-photos?favorite=true|false`、`POST /api/logical-photos/location-batch`、`.../location-batch-clear`、`.../location-batch-confirm`。

## Albums / Trips（Task 24）

新增增量表 `albums` / `album_photos` / `trips` / `trip_photos`（由 `init_db()` 创建；删除集合不会删除照片）。

- **Albums**：相册列表（封面、名称、照片数、描述）、`New album` 创建、相册照片流（复用 Logical Photo 卡片/详情/分页）、删除相册（只删归属关系）。
- **Trips**：旅行带开始/结束日期与描述；`New trip` 创建；详情显示日期范围、照片流、删除按钮；列表按开始日期倒序（空日期最后）。
- 相册/旅行成员是 **Logical Photo**（不是分别加 JPG/RAW）；照片通过 Library 多选工具栏加入。
- API：`GET/POST /api/albums`、`GET/PATCH/DELETE /api/albums/{id}`、`POST/DELETE /api/albums/{id}/photos[/{logical_photo_id}]`、`GET /api/albums/{id}/logical-photos`；Trips 同构路径 `/api/trips`。

## Map（离线聚合视图，Task 24）

- 不依赖在线地图瓦片：用等距圆柱投影把地点坐标画成 SVG 点，点大小反映照片数，点击点进入该地点照片流。
- 同时展示国家 / 城市 / 地点聚合统计（照片数、地点数），地点列表可直接跳转。
- 数据来自只读 `GET /api/map/summary`（基于 Logical Photo 地点归属聚合），不联网、不修改数据；没有坐标的地点不会绘图，但仍出现在地点列表。

## Settings（Task 24）

只读诊断页面：数据库路径/大小、预览目录、各表数量（物理照片、逻辑照片、Places、地点归属/清除、Albums、Trips）、逆地理编码配置状态，以及维护命令（同步、缩略图、归组、逆地理编码、时间邻近）。数据来自只读 `GET /api/settings`，不包含写操作或密钥。

## 地图 / 时间线 / 地点堆叠视图（Task 25）

界面已全部中文化，导航为：照片库 / 时间线 / 地图 / 旅行 / 相册 / 收藏 / 设置。地图与地点已合并为同一个界面（地点详情仍可通过地图中的地点进入）。

### 地图（离线中国省级地图 + 地点）

- 地图页进入即显示**中国省级地图**：34 个省级行政区都可点击；有照片的省份用深色填充，并标注省份名与照片数。
- 省份边界来自本地打包的简化 GeoJSON（DataV.GeoAtlas 公开边界数据，离线构建，运行时不需要联网）；没有在线瓦片依赖。
- 点击省份进入**省地图**：显示该省形状、该省照片数/地点数，以及按经纬度摆放的**照片堆叠**（最多 3 张封面）+ **引出线标签**（地点名、照片数）；点击堆叠进入地点照片流；没有照片的省份也会显示省地图和空提示。
- 地图页同时承载原「地点」界面：地点搜索、地点列表（照片堆叠封面）、地点详情（照片流）；新建地点或在地点详情点击「编辑地点」时可以填写国家、省份/地区、城市与经纬度。
- 没有坐标的地点仍会出现在地点列表里，但不会画到地图上。

### 地点自动识别与「未识别照片」

- 地图页顶部显示状态：照片总数 / 有 GPS 数量 / 已识别地点数量 / 未识别数量。
- **自动识别地点**按钮：
  - 有 GPS 的照片：调用逆地理编码（需在设置中开启，默认关闭，只发送坐标，不发送照片）；
  - 无 GPS 的照片：用已定位照片做**时间邻近建议**（完全离线），不会覆盖手工地点。
- 未识别地点的照片会**单独列在「未识别地点的照片」区域**：支持逐张「分配地点」、全选本页后批量分配，分配成功后会自动从列表移除并刷新地图统计。

### 时间线（时间轴 + 堆叠）

- 不再平铺所有照片：按 年 → 月 → 日 渲染时间轴节点，每天显示**照片堆叠封面**和数量，并用引线与时间轴连接。
- 点击某一天打开当天照片弹窗：按日期筛选、分页、可继续打开收藏/评分/地点详情；日期未知的照片单独成组，不猜测日期。
- 数据来自 GET /api/timeline/summary（按代表照片的 EXIF 时间字符串分组，不做时区转换）。

### 地点页与其他

- 地点列表同样使用照片堆叠封面；地点详情仍是照片流，地图里的地点入口与地点页打开的是同一个照片流。
- 新增只读接口：GET /api/timeline/summary、GET /api/map/regions；GET /api/places 与 GET /api/places/{id} 新增 covers 字段（最多 3 张堆叠封面）；GET /api/logical-photos?date=YYYY-MM-DD 支持按天筛选。

## 界面与导航（Task 26）

- **统一视觉**：暖色纸张质感渐变背景、毛玻璃吸顶 Header、悬浮圆角侧边栏、导航图标；照片卡片圆角与悬浮阴影、加载骨架屏、弹窗淡入、响应式布局。
- **前进 / 后退**：顶部提供「后退 / 前进」按钮；品牌 Logo 点击回到照片库；浏览器后退/前进可用。
- **地图导航**：进入省份会把地址写为 `#/map/{省份 adcode}`（例如 `#/map/330000`），浏览器后退即回到中国地图；省份页内也有「← 返回中国地图」。
- **地点详情**：返回链接为「← 返回地图」，与合并后的地图页一致；旧 `#/places` 自动重定向到 `#/map`。

## 地点索引（Task 27）

分配地点弹窗现在有三个标签：**已有地点 / 地点索引 / 手动新建**。

- 内置 **648 条**地点数据：中国 400 个城市与特别区域（含直辖市、台湾、香港、澳门）、日本 72 个都道府县与旅游城市、45 个常见旅游国家 176 个城市。
- 支持中文与英文关键词搜索（京都 / Kyoto、巴黎 / Paris、纽约 / New York）；结果按城市、省份、国家排序，并显示经纬度。
- 选中城市后自动填入城市中心坐标并切到「手动新建」，可直接改名后创建地点并分配；地图立刻可以定位，不再需要手填坐标。
- 中国城市中心点来自 DataV.GeoAtlas 公开边界数据（构建时抓取、离线打包）；日本与旅游城市为手工整理的近似城市中心坐标，仅用于快速定位，不是测绘精度。
- 数据文件：frontend/src/data/placeIndex.ts，运行时完全离线。

## 界面设计（Task 27）

参考同类照片管理项目（Immich、PhotoPrism）的设计方向，做了第二轮视觉升级：

- 照片库 Hero：照片拼贴背景 + 统计标签（总照片 / 已定位 / 待整理）+ 选择照片、查看地图入口；
- 衬线标题 + 暖色纸张质感背景 + 背景光斑与细微纹理；
- 毛玻璃顶栏、图标侧边栏、底部「本地图库 · Local First」状态卡；
- 圆角胶囊按钮、统计卡片、更明显的卡片悬浮阴影；
- 地图 / 时间线 / 集合页面统一同一套视觉语言。

设计参考：[Immich](https://github.com/immich-app/immich) · [PhotoPrism](https://www.photoprism.app/) · 中国边界数据 [DataV.GeoAtlas](https://geo.datav.aliyun.com/)。

## 省地图视图（Task 28 优化）

点进省份后的地图不再是单一色块，而是一张完整的「省份地图页」：

- **地图底图**：显示周边省份轮廓作为地理上下文，当前省份用渐变高亮 + 阴影；叠加经纬网格、省份水印、地图角标与指北针。
- **城市缩放**：省内有多个城市时显示城市筛选标签（全部 / 杭州 / 嘉兴…），点击城市会把地图自动缩放到该城市并只显示其照片堆叠；再点「全部」恢复。
- **照片堆叠与引出**：每个地点仍以照片堆叠 + 引出线标签展示；标记会自动左右交错扇出，避免密集地点（如杭州西湖与灵隐寺）标签重叠。
- **头部与侧栏**：省份头部有照片拼贴、照片数/地点数/城市数统计；右侧栏列出本省地点卡片（封面堆叠、城市、照片数），点击直接进入地点照片流。
- **空状态**：没有照片的省份显示省地图轮廓与「去照片库分配照片」入口。

### 地点索引增强（Task 29）

- 地点索引支持**按国家筛选**（全部 / 中国 / 日本 / 美国 / 澳大利亚 / 德国 / 法国 / 泰国…），选中一个国家会直接列出该国城市。
- 弹窗默认显示**最近使用**（localStorage 记录，最多 6 个）和**常用旅行城市**快捷入口；选中城市时自动记住。
- 地点详情「编辑地点」新增**从地点索引填充坐标**：搜索城市（如杭州、京都、巴黎）后点选，即可自动填入国家/省份/城市/经纬度，再保存。

## 应用内导入照片（Task 30）

照片库 Hero 新增 **导入照片** 按钮，不再需要到终端执行扫描/预览/归组脚本：

- 填入本机照片文件夹路径 → 「检查文件夹」预览支持的媒体数量（标准图片 / RAW / 编辑媒体 / 侧车）；
- 一键导入：后台依次执行扫描入库 → 生成预览图 → RAW/JPG 归组，界面显示步骤与实时计数；
- 增量导入：已存在的照片不会重复写入；已有 Logical Photo 保持不动，只对新增照片归组；
- 原始照片只读：不会移动、复制或修改源文件；
- 导入完成后可一键刷新照片库。

## 照片墙与地图展示（Task 30）

- 照片墙支持 **网格 / 瀑布流** 两种布局：顶栏右侧切换，默认瀑布流；布局偏好保存在本地。
- 中国地图上的省份不再只有数字：有照片的地区显示**照片堆叠气泡 + 地区/数量标签**，点击直接进入省地图。
- 地点分配弹窗默认打开「地点索引」标签；索引结果提供「直接分配」按钮，选城市即可一步完成建地点 + 分配。

## 图库文件夹与按拍摄日期整理（Task 31）

- 设置页新增「图库文件夹」：绑定一个文件夹作为照片图库；导入、按日期整理、重新扫描都默认使用它，可随时修改路径。
- 修改路径时可勾选「迁移现有照片索引」：把旧路径前缀映射到新路径，照片 ID 与收藏/地点/相册等保持不变（缩略图会在重新扫描时重建）。
- 「按拍摄日期整理」：读取照片 EXIF 拍摄时间（不是文件修改时间/文件夹名），移动到图库内 `<年>/<年-月-日>/`；没有拍摄时间的放入 `未识别日期/`。
- 整理前可预览（按日期统计、无日期数量、冲突数量）；支持复制/移动两种方式；绝不覆盖同名文件；每次操作生成 `data/organize-manifests/` 整理清单。
- 整理完成后自动增量索引、生成预览图并归组 RAW/JPG，照片库/时间线/地图立即更新。
- 已有手动命名的文件夹（如 `0829/`）不会被改动；时间线仍按 EXIF 时间展示，与文件夹名无关。

## 数据持久化与备份（Task 32）

- 所有整理数据（地点、收藏、评分、相册、旅行、图库设置）都保存在本地 SQLite 数据库中，关闭/重启应用不会丢失。
- 设置 →「数据与备份」：可手动立即备份；导入 / 按日期整理前会自动做一次安全备份；备份默认保留最近 20 份。
- 备份列表显示时间与大小，可一键恢复；恢复前会自动再备份当前数据库，避免误操作。
- 备份保存在数据库同目录的 `backups/`（真实库为 `data/backups/`；隔离演示库不会污染真实库）。
- 照片墙布局修复：网格为紧凑方形裁切、瀑布流为自然比例大图，切换后差异明显。

## 三种照片布局（Task 33）

- 顶栏右侧提供四种布局：**瀑布流**（默认，3 列自然比例大图）、**网格**（5 列紧凑方形裁切）、**大图**（2 列沉浸式大图）、**剧院**（暗色沉浸单列大图）。
- 选择保存在本地，下次打开保持。

## 轻量本地备份（Task 33）

- 每天首次启动应用时自动做一次 SQLite 轻量备份（约 300KB），最多保留最近 20 份，位于数据库同目录的 `backups/`。
- 设置 →「数据与备份」可立即备份、查看备份列表并一键恢复；恢复前会自动备份当前数据库。
- 导入 / 按日期整理前也会自动做一次安全备份。

## 打包与首次使用（规划）

目标使用方式：下载安装包 → 首次启动选择照片文件夹 → 自动建立索引并按拍摄日期整理。

- 计划采用 PyInstaller onedir 打包后端 + 复用已构建的 `frontend/dist`，保留 `start.bat` 作为便携启动；数据目录与图库路径均可配置，便于打包后迁移。
- 首次启动向导：检测到未绑定图库文件夹时，引导选择文件夹并自动执行「扫描 → 预览图 → 按拍摄日期整理（可选）」。
- 打包脚本与安装包尚未在本轮交付，列为下一步。

## 目录与路径（当前实际配置）

```text
B:\codex\photos\                     项目根目录
├── picture\                         图库文件夹（可在设置里修改，当前绑定）
│   ├── 0829\                        现有照片（按你之前的手动分类保留）
│   └── 0905\
├── data\
│   ├── photolibrary.db              主数据库（照片索引、地点、收藏、相册、旅行、设置）
│   ├── thumbnails\<两位数>\*.webp    预览缩略图（按指纹分目录，与照片分开存放）
│   ├── backups\*.db                 本地备份（手动 / 每日 / 整理前自动）
│   └── organize-manifests\*.json    按日期整理的操作清单
├── backend\                          FastAPI 后端（app/、tests/）
├── frontend\dist\                    前端构建产物（由 FastAPI 同端口托管）
├── scripts\                         扫描 / 预览图 / 归类 / 启动脚本
├── .venv\                           Python 虚拟环境
└── start.bat                        一键启动（打开 http://127.0.0.1:8000/）
```

- 运行时访问：`http://127.0.0.1:8000/`（前端）、`/api`（接口）、`/docs`（API 文档）。
- 图库文件夹保存在数据库设置里，可以在「设置 → 图库文件夹」修改；路径变动时可勾选迁移索引。
- 数据库、缩略图、备份、整理清单都在项目自己的 `data/` 下，不在你的照片文件夹里。
- 环境变量 `PHOTOLIBRARY_DATA_DIR` 可以切换数据库目录（默认未设置）；注意它只影响数据库文件，缩略图仍在项目 `data/thumbnails`。
- 数据库里的照片路径是绝对路径；移动图库文件夹后请用设置里的路径修改 + 迁移索引，再重新扫描生成缩略图。

## 视觉升级 v3（Task 34）

- 动态极光背景 + 细颗粒纹理；玻璃质感顶栏/侧栏；渐变高亮与微光动画。
- 照片卡片：悬浮抬升、图片缓慢放大、渐晕与按钮流光；进入页面时错落淡入。
- 新增「剧院」布局：暗色电影感背景、单列超大图，适合逐张沉浸浏览。
- 布局切换为带文字的胶囊切换器，选择保存在本地。

## 载入新照片测试（流程）

1. 把新照片放进任意文件夹（或直接放进绑定的图库 `B:\codex\photos\picture`）。
2. 照片库 →「导入照片」→ 默认已填图库路径，可改成新照片文件夹 → 检查文件夹 → 开始导入。
3. 等待扫描 / 预览图 / 归组完成，点「完成，刷新照片库」即可在照片库、时间线看到新照片。
4. 如果想让新照片按拍摄日期归到日期文件夹：点「按日期整理」→ 预览 → 开始整理（移动）；没有拍摄时间的会放进 `未识别日期`。
5. 新照片默认是未识别地点；在地图页的「未识别照片」里可以批量分配地点（选城市后「直接分配」最快）。

## 大图库浏览优化（Task 35）

- 照片库按月分组：月份标题吸顶显示，单月可一键折叠/展开，月份多时不再一整面照片墙。
- 顶部显示月份快捷导航（如 2026年9月 · 115），点击直接跳到对应月份并自动展开。
- 快速筛选：全部 / 收藏 / 已定位 / 未识别，秒切想看的内容。
- 滚动到接近底部自动加载下一页（保留「加载更多」兜底），不用反复点按钮。
- 增加「回到顶部」浮标；剧院模式仍为扁平沉浸浏览，不按月分组。
- 新导入的照片会按拍摄月份自动进入对应分组。

## 搜索与时间筛选（Task 36）

- 照片库新增搜索框：支持**文件名片段、地点名、城市/省/国家、相机型号**，中英文均可。
- 年份 / 月份筛选：显示各年、各月照片数量，点击即可只看某年某月；和收藏、已定位/未识别筛选可组合使用。
- 搜索与筛选会保留图库总数展示，不会误以为图库变空。
- 后端接口：`GET /api/logical-photos?q=&year=&month=`，以及 `GET /api/logical-photos/calendar`（年/月计数）。

## 搜索、URL 状态与打包（Task 39）

### 搜索与 URL 状态
- 搜索范围：**文件名、地点、相机、相册名、旅行名**（标签功能尚未实现，暂不参与搜索）。
- 搜索结果中的文件名会高亮匹配片段；聚焦搜索框会显示搜索范围提示。
- 搜索词、筛选（收藏/已定位/未识别）、年份/月份会写入地址栏（如 `#/library?q=DSC&year=2026&month=9`），刷新页面后保持，浏览器前进/后退可切换筛选状态。

### 首次启动向导
- 当图库文件夹未绑定时，照片库会弹出欢迎向导：选择照片文件夹 → 自动扫描、生成预览图、归组 RAW/JPG。
- 向导基于本地数据，原始照片只读；完成后进入照片库。

### 便携版打包
- 已生成 Windows 便携版：`release\PhotoLibrary\`（双击 `PhotoLibrary.exe` 即可运行），压缩包 `release\PhotoLibrary-portable.zip`。
- 数据保存在 exe 同目录的 `data\`；升级时替换程序文件、保留 `data\` 即可；详见 `release\PhotoLibrary\README-portable.txt`。
- 重新打包：`powershell -ExecutionPolicy Bypass -File scripts\build_portable.ps1`（需要 PyInstaller 与已构建前端）。

### 长列表性能
- 照片卡片使用 `content-visibility: auto` 做浏览器原生按需渲染，图片懒加载；按月折叠进一步减少同时渲染量。

## 暗色模式（Task 41）

- 顶栏右上角新增主题按钮：浅色 / 深色一键切换，选择保存在本地，下次打开保持。
- 默认跟随系统（`prefers-color-scheme`）；首次访问系统是深色就直接使用深色。
- 深色主题覆盖照片库、时间线、地图（含省份地图与统计卡）、相册/旅行/地点、设置、照片详情、导入/整理/分配弹窗等全部界面。
- 便携版已包含暗色模式：重新打包后的 `release\PhotoLibrary-portable.zip` 可直接使用。

## 标签（Tag）功能（Task 42）

- 侧栏新增「标签」页：创建、重命名、删除标签，显示每个标签的照片数量；点击标签进入照片库并按标签筛选。
- 照片库选中照片后点「加标签」：可输入新标签名（自动创建）或选择已有标签；也支持批量移除标签。
- 照片详情弹窗显示标签 chips，可直接添加/移除单个标签。
- 标签名已接入搜索：搜索框输入标签名（如「旅行精选」）即可找到对应照片。
- 标签筛选可与收藏、已定位/未识别、年份/月份组合使用，并写入 URL（`#/library?tag=1`）刷新保持。
- 删除标签只解除关联，不会删除照片。

## 安装版（Task 44）

- 安装包：`release\PhotoLibrary-Setup.zip`，解压后双击 `PhotoLibrary-Setup.cmd` 即可安装（无需管理员）。
- 安装内容：程序复制到 `%LOCALAPPDATA%\Programs\PhotoLibrary`，创建开始菜单与桌面快捷方式，并注册到 Windows「应用和功能」以便卸载。
- 数据分离：照片库数据（数据库、缩略图、备份）保存在 `%LOCALAPPDATA%\PhotoLibrary\data`，升级程序不会覆盖数据；卸载默认保留数据。
- 自定义目录：`powershell -ExecutionPolicy Bypass -File install.ps1 -InstallDir D:\Apps\PhotoLibrary -DataDir E:\PhotoLibraryData`。
- 重新打包：`powershell -ExecutionPolicy Bypass -File scripts\build_installer.ps1`。

## 首次向导新增「按拍摄日期整理」

- 欢迎向导新增选项：导入完成后，把所选文件夹**根目录**里的照片按 EXIF 拍摄日期移动到 `<年>\<年-月-日>\`；子文件夹不动，同名文件不覆盖，操作写入整理清单。

## 本地智能标签（Task 45）

- 设置 →「智能标签（本地模型）」：显示推理依赖、模型状态、标签集、待确认建议与已识别照片数量。
- 模型：CLIP ViT-B/32 量化 ONNX（约 150MB），放在 `data/models/clip-vit-base-patch32/`；默认从 `hf-mirror.com` 下载，可用 `PHOTOLIBRARY_MODEL_MIRROR` 覆盖；全程本地推理，不上传照片。
- 识别范围可选「只处理未识别过的照片 / 全部照片」，阈值默认 0.25；后台任务可看到进度。
- 识别结果只写入**待确认建议**：标签页顶部显示「待确认的自动标签」，可按标签「接受 / 忽略」或「全部接受 / 全部忽略」；接受后才写入正式标签。
- 标签集可在 `data/models/clip-vit-base-patch32/labels.json` 编辑（名称 + 英文提示词），保存后下次识别生效。
- 依赖（可选）：`onnxruntime`、`tokenizers`；未安装时智能标签卡片会提示推理依赖不可用。
- 实测：194 张照片全部识别完成，产生 184 条建议、11 个标签；识别只读缩略图，不修改原图。

## 视频 / Live Photo / HEIC（Task 47）

- 支持视频 `.mp4 .mov .m4v .webm .avi .mkv`：扫描入库、ffmpeg 封面帧、详情页播放。
- Live Photo：同目录同名的图片 + 视频（如 `IMG_2000.HEIC` + `IMG_2000.MOV`）自动合并为一个逻辑照片，详情页可播放动态。
- HEIC/HEIF 通过 pillow-heif 生成缩略图；原始文件通过 `/api/photos/{id}/file` 流式读取（支持 HTTP Range）。

## 语义搜索 / 相似照片 / 查重（Task 48）

- 设置 → 智能标签卡片 →「建立视觉索引」：为照片生成 CLIP 向量，供语义搜索、相似照片、查重共用。
- 侧栏「语义搜索」：用自然语言描述画面（如“雪山下的小湖”），本地 CLIP 文本编码 + 向量余弦检索。
- 侧栏「查重」：按文件内容（sha256）与画面相似度分组展示重复/相似照片；只读审查，程序不会删除原图。
- 索引与查重均有后台任务与进度，5,000 张级可增量运行，不重复计算已处理照片。

## 缺失照片清理与相机时间校正（Task 49）

- 在系统里删除照片后，重新扫描会把记录标记为「缺失」；设置 →「缺失照片」可一键清理缺失记录（只删数据库记录，不动文件）。
- 也可用脚本预览/清理：`scripts\purge_missing.py`（如已提供）或设置页按钮；清理前会自动生成数据库备份。
- 相机时钟错误时，用 `scripts\shift_camera_dates.py` 按相机型号和天数整体修正拍摄时间（先预览，`--apply` 才写入，自动备份）。
- 示例（本次已执行）：Sony ILCE-6000 在 2025 年后整体快 119 天，已回拨；`DSC04959.JPG` 从 2026-08-22 18:34:42 修正为 2026-04-25 18:34:42。
- 数据库已启用 WAL、busy_timeout 和常用索引，5000+ 张时列表接口约 30–100ms。

## 同一天批量分配地点 / 地图内修改（Task 50）

- 在「分配地点」弹窗中，若选中照片有拍摄日期，会出现「同时选中这些日期拍摄的全部照片」选项；勾选后自动把同一天（可多天）的照片加入本次分配，并显示总数。
- 该选项包含当天已定位照片，会覆盖原地点；只想去重时请手动选择。
- 地图页「未识别照片」列表新增「查看/修改」：打开照片详情后，地点区域提供「分配地点 / 修改地点 / 清除地点」，保存后地图统计与未识别列表自动刷新。
- 已定位照片可从地图进入省份 → 地点 → 照片详情，同样能修改地点。
- 批量地点操作超过 200 张会自动分批提交（后端单批上限 200）。

## 地点批量修改 / 旅行自动收照片（Task 51）

- 地点详情页新增「批量选择」：勾选多张照片后可直接「修改地点」或「清除地点」，不用逐张打开。
- 新建旅行时可选择日期范围 + 一个或多个地点；创建时自动把该日期范围内、属于这些地点的照片加入旅行。
- 不选地点或缺少日期则不会自动收照片；仍可在照片库手动「加入旅行」。

## RAW 拍摄信息与同名 RAW/JPG 合并（Task 52）

- EXIF 读取支持 `.arw / .cr2 / .dng / .raf / .nef` 等 TIFF RAW；ARW 的 DateTimeOriginal 等字段会被解析。
- 同目录同名 RAW + JPG 即使元数据缺失也会按名称回退合并（`raw_standard_name`）；组内时间/GPS/相机字段互补共享，人工地点在逻辑照片级别天然共享。
- 一次性回填/合并脚本：`scripts\backfill_raw_metadata.py`（默认预览，`--apply` 写入并自动备份）。
- 本次真实库执行结果：766 个 RAW 全部有拍摄时间；554 组同名 RAW/JPG 合并；逻辑照片 4725 → 4171；地点 17 / 分配 4066 均保留。

## 全屏地图 / 全屏纵向时间线 / 地点记忆（Task 57）

- 地图：「信息 + 地图」与「全屏地图」双视图；全屏地图是固定覆盖整个窗口，信息面板/侧边栏隐藏，省级地图同样全屏。
- 地图照片卡展示多张封面并排（不再是紧贴堆叠），四向分布；照片拼图背景、滚轮缩放、邻省点击仍在。
- 时间线：横向比例滑块；纵向自动全屏；纵向普通滚轮上下浏览、Ctrl/⌘+滚轮缩放；照片卡保留堆叠但另有 2-3 张完整可见；章节可重命名/合并/重置。
- 地图/时间线页面取消 1500px 内容上限，宽屏使用完整窗口；全屏地图底部保留留白。
- 城市边界：已打包 33 个省级地区（台湾数据源缺失）；地点记忆/纪念品图片/收藏联动同前。

## 往年今日、月历视图、条件智能相册与世界足迹（v4 增强）

- **时间线三视图（时间长河 / 月历视图 / 往年今日）**：
  - 保留原有横向/纵向时间长河基线；新增真实 7 列周历网格的**月历视图**（展示每日代表图背景、拍摄张数与地点，支持一键跳至上/下一拍摄月）；
  - 新增**往年今日 / 岁月回眸**（`GET /api/timeline/memories`）：优先展示历年同月同日照片，若当日无拍摄记录则自动呈现相近时节（±20 天）或年度高光拍摄日；照片库亦提供可收起的快捷回忆入口。
- **条件智能相册（Smart Albums）**：
  - 相册页新增「条件智能相册」（`smart_albums` 增量表 + `/api/smart-albums` 接口），支持按最低星级（1~5★）、仅收藏、媒体类型（RAW 原片 / Live 实况 / 视频 / 标准图像）、地点/省州/城市、标签、年份/月份/起止日期、相机型号与关键词实时动态聚合，内置一键快捷模板与实时匹配预览（不含人物/人脸识别）。
- **世界地图足迹与多级下钻**：
  - 地图页新增「中国地图 / 世界足迹」切换：离线矢量世界底图支持拖拽、滚轮缩放及「全球 → 国家/地区 → 省州/城市 → 地点」逐级下钻，并可一键切入中国 34 省级精细地图。
- **展示细节与 1080p / 2K 多分辨率适配**：
  - 针对 1280–1599px（如 1080p 125% 缩放）、1600–2199px（标准 1080p）与 ≥2200px（原生 2K）划分独立响应式布局档位，修复原 1900px 阈值在 1080p 全屏下的拥挤与底部裁切问题；
  - 照片详情升级为桌面左右分栏画廊工作台，支持键盘 `←` / `→` 翻看前后照片；照片库支持可收起顶部横幅、`★ 4+ / RAW / Live / 视频` 快捷筛选与 `12 / 24 / 48` 张均衡每页规格。

## 前端开发

从项目根目录开两个 PowerShell 终端。第一个终端启动后端：

```powershell
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

第二个终端启动前端：

```powershell
cd frontend
npm install
npm run dev
```

前端默认使用同源 `/api`（开发时由 Vite 代理到 `127.0.0.1:8000`，生产由 FastAPI 同端口托管）；只有后端不在同源地址时才需要复制 `frontend/.env.example` 为 `frontend/.env.local` 并设置 `VITE_API_BASE_URL`。`.env.local`、`node_modules/` 和构建输出均不提交到 Git。执行 `npm run build` 可检查 TypeScript 并生成生产构建（单入口运行需要构建产物）。

Library 现在使用 Logical Photo 列表，以响应式 Grid 浏览已有 WebP Preview：第一页加载 50 张逻辑照片，底部 `Load more` 逐页追加。物理资产仍完整保存在数据库和 `/api/photos` 中，但 RAW/JPG 双成员组在照片墙只显示代表版本的一张卡片，并以轻量 `2 versions` 标识多个版本；单例不显示版本标识。点击卡片可打开只读详情 Dialog，按需请求该组的全部物理 Member；Versions 按后端顺序列出版本，选择版本会切换该 Member 已有的 WebP Preview 和精选元数据。缺少 Preview 或图片请求失败时显示占位，不回退读取原图，也不提供原图打开或下载。详情不改变照片墙分页。Timeline 使用同一套逻辑照片分页、卡片与详情组件，只按拍摄日期分层展示，详见上文。前端路由均为 hash：`#/library`、`#/timeline`、`#/places`、`#/places/{id}`、`#/map`、`#/trips`、`#/trips/{id}`、`#/albums`、`#/albums/{id}`、`#/favorites`、`#/settings`。