# PhotoLibrary 仓库概览

PhotoLibrary 是一个本地优先（Local First）的个人照片管理应用。索引、浏览和缩略图等常规流程默认只读原始照片；需要移动或整理图库时，由用户在界面中显式触发。索引、缩略图、地点、相册、旅行和设置等数据保存在本机 SQLite 中。项目面向 Windows 本地使用，当前没有账号体系，也不依赖云端服务。

详细功能说明见 [README.md](README.md)，产品与数据模型设计见 [PROJECT_SPEC.md](PROJECT_SPEC.md)，开发约束见 [AGENTS.md](AGENTS.md)。

## 技术栈

| 层 | 技术 |
| --- | --- |
| 前端 | React 19、TypeScript、Vite |
| 后端 | Python 3.11+、FastAPI、SQLAlchemy、Pydantic |
| 数据库 | SQLite（`data/photolibrary.db`，仅在本机生成） |
| 媒体处理 | Pillow、exifread、rawpy、pillow-heif、imageio-ffmpeg |
| 可选 AI | 本地 CLIP/ONNX Runtime，仅在启用自动标签时安装对应依赖 |
| 访问方式 | 浏览器访问单端口服务（默认 `http://127.0.0.1:8000/`） |

## 入口与运行

### 生产/日常模式（单进程）

- 一键启动：根目录的 `start.bat`
- 等价命令（在项目根目录执行）：

```powershell
.\.venv\Scripts\python.exe scripts\run_app.py
```

`scripts/run_app.py` 是总入口：它调用 `backend/app/main.py` 的 FastAPI 应用，由同一个端口提供 API、缩略图和构建后的前端。首次运行或 `frontend/dist` 不存在时，脚本会尝试执行 `npm run build`。默认绑定 `127.0.0.1`，不要暴露到公网；应用没有登录认证。

- 前端源码入口：`frontend/index.html` → `frontend/src/main.tsx` → `frontend/src/App.tsx`
- 后端应用入口：`backend/app/main.py`（ASGI 对象为 `app.main:app`）
- 健康检查：`GET /health` 返回 `{"status":"ok"}`
- API 文档：`http://127.0.0.1:8000/docs`

### 开发模式

```powershell
# 终端 1：后端热重载
cd backend
..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 终端 2：前端 HMR（Vite 将 /api 代理到 8000）
cd frontend
npm run dev
```

打开 `http://127.0.0.1:5173/`。前端构建命令为 `npm run build`，类型检查与构建一并执行。

### 重置本地依赖

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
cd frontend
npm install
npm run build
```

### 自动测试

```powershell
cd backend
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

## 核心目录结构（仅收集到 Git 的部分）

```text
.
├── backend/
│   ├── app/
│   │   ├── main.py          FastAPI 创建、路由注册、前端静态托管
│   │   ├── api/             REST API 路由
│   │   ├── core/            数据库与核心配置
│   │   ├── models/          SQLAlchemy 模型
│   │   ├── schemas/         Pydantic 请求/响应模型
│   │   └── services/        扫描、缩略图、EXIF、位置、备份等服务
│   ├── tests/               后端 unittest 测试
│   └── requirements.txt
├── frontend/
│   ├── index.html           前端 HTML 入口
│   ├── src/                 React 页面、组件、hooks、API 客户端和样式
│   ├── public/              favicon 与中国省级地图 JSON 数据
│   ├── package.json / package-lock.json
│   ├── vite.config.ts
│   ├── tsconfig.json
│   └── .env.example         可选的前端环境变量示例（不含密钥）
├── scripts/                 启动、扫描、同步、缩略图、整理和打包脚本
├── installer/               Windows 安装器脚本与说明
├── packaging/               PyInstaller 便携版打包配置
├── data/.gitkeep            运行时数据目录占位
├── README.md / PROJECT_SPEC.md / AGENTS.md / ROADMAP.md
└── start.bat                日常单入口启动脚本
```

## 被忽略的本地资源与大文件

Git 不支持按文件大小设置忽略规则，因此这里通过目录和文件类型规则保护本地资源。仓库当前跟踪 241 个文件，全部为源码、测试、文档、地图数据和配置示例；真实照片、数据库、依赖、构建产物和模型权重均不在 Git 中。

| 本地路径 | 约占用空间 | 用途与不提交原因 |
| --- | ---: | --- |
| `picture/` | 43,073.5 MiB | 用户原始照片图库（JPG、ARW、NEF、ACR 等，共 663 个大于 20 MB 的文件）。隐私数据且体积巨大，不进入仓库。 |
| `release/` | 622.5 MiB | 已打包的 Windows 便携版/安装版、FFmpeg 和运行时（含大于 20 MB 的 exe/zip）。可用打包脚本重新生成。 |
| `.venv/` | 366.6 MiB | 本机 Python 虚拟环境，按 `backend/requirements.txt` 重建即可。 |
| `data/` | 338.0 MiB | 运行期 SQLite 数据库、缩略图、备份、快照和本地 CLIP ONNX 模型；其中大于 20 MB 的模型权重不提交。只保留 `data/.gitkeep`。 |
| `frontend/`（含 `node_modules/`、`dist/`、`.npm-cache/`） | 247.6 MiB | Node 依赖、Vite 构建产物和 npm 缓存；`frontend/src`、`frontend/public` 和配置文件仍会提交。 |
| `build/` | 30.3 MiB | PyInstaller 中间构建产物。 |
| `.refs/` | 4.7 MiB | 本地参考资料，不参与运行。 |

当前工作区共有 **675 个大于 20 MiB 的文件（约 18.02 GiB）**，全部位于已忽略路径中：`picture/` 663 个、`release/` 6 个、`.venv/` 2 个、`data/` 2 个、`frontend/` 2 个。最大文件包括原始照片归档、本地视觉模型权重、Windows 安装包和 FFmpeg 运行时。Git 历史中没有已提交的大于 20 MiB 的文件。

另外，以下内容由 `.gitignore` 排除：

- 敏感文件：`.env`、`.env.*`（保留 `.env.example`）、`*.key`、`*.pem`、`*.p12`、`*.pfx`、`secrets.*`、`token.json`、`credentials.json`
- 数据库：`*.db`、`*.sqlite*` 以及 `data/` 下的全部运行期文件
- 缓存与测试产物：`__pycache__/`、`.pytest_cache/`、`.mypy_cache/`、`.ruff_cache/`、`.coverage`、`*.tsbuildinfo`、浏览器冒烟测试目录等
- 大型媒体与模型：常见 RAW 格式、压缩包、视频和 `*.onnx` / `*.pt` / `*.pth` / `*.safetensors` 等

> 协作者克隆仓库后没有真实照片、数据库和模型，首次运行需要在设置中选择自己的照片目录，并重新安装 Python/Node 依赖和构建前端。

## 安全与数据边界

- 索引、浏览和缩略图生成默认只读；涉及移动或写入图库的操作（如按日期整理）只在用户显式确认时触发，并应提前备份数据库。
- 原始照片和数据库均由用户在本机管理，仓库中不包含真实照片或运行数据。
- 当前 API 没有认证，服务默认只监听本机；不要将服务直接暴露到公网。
- 本地模型、缩略图、备份、数据库和相册数据均不进入 Git。
- 不提交用户真实照片用于测试；测试如需图片，应生成 fixture 或使用可再分发的小型测试资源。
