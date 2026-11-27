"""Start PhotoLibrary as one local process (API + built frontend) and open it.

For frontend development with hot reload, keep using two processes instead:
  backend:  cd backend && ..\.venv\Scripts\python.exe -m uvicorn app.main:app --reload
  frontend: cd frontend && npm run dev
"""

import argparse
import os
import shutil
import socket
import subprocess
import sys
import threading
import webbrowser
from pathlib import Path


for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
FRONTEND_DIR = PROJECT_ROOT / "frontend"
FRONTEND_DIST = FRONTEND_DIR / "dist"
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8000
BUILD_HINT = "请先运行 cd frontend && npm install && npm run build"


def frontend_is_built() -> bool:
    return (FRONTEND_DIST / "index.html").is_file()


def find_npm() -> str:
    for name in ("npm.cmd", "npm"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def build_frontend() -> bool:
    npm = find_npm()
    if not npm:
        print(f"未找到 npm。{BUILD_HINT}", file=sys.stderr)
        return False
    print(f"构建前端: {FRONTEND_DIR} (npm run build)")
    shell = os.environ.get("COMSPEC", "cmd.exe")
    result = subprocess.run([shell, "/c", npm, "run", "build"], cwd=str(FRONTEND_DIR))
    if result.returncode != 0:
        print(f"前端构建失败（退出码 {result.returncode}）。{BUILD_HINT}", file=sys.stderr)
        return False
    return True


def port_is_available(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind((host, port))
        except OSError:
            return False
    return True


def maybe_daily_backup() -> None:
    """Create one lightweight local backup per day (best effort, never fatal)."""
    try:
        from datetime import datetime, timezone

        from app.core.database import DATABASE_PATH

        if not Path(DATABASE_PATH).is_file():
            return
        from app.services.backups import create_backup, list_backups

        backups = list_backups(limit=1)
        if backups:
            created = datetime.fromisoformat(backups[0]["created_at"])
            age = (datetime.now(timezone.utc) - created).total_seconds()
            if age < 24 * 60 * 60:
                return
        metadata = create_backup("daily")
        print(f"每日备份: {metadata['name']} ({metadata['size_bytes']} bytes)")
    except Exception as error:  # noqa: BLE001 - startup must not fail because of backup
        print(f"备份跳过: {error}", file=sys.stderr)


def open_browser(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="单端口启动 PhotoLibrary（FastAPI 同时提供 API 与构建后的前端）"
    )
    parser.add_argument("--host", default=DEFAULT_HOST, help=f"监听地址，默认 {DEFAULT_HOST}")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help=f"端口，默认 {DEFAULT_PORT}")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--skip-build", action="store_true", help="缺少前端构建时不自动构建")
    parser.add_argument("--build", action="store_true", help="启动前强制重新构建前端")
    args = parser.parse_args(argv)

    if not 1 <= args.port <= 65535:
        parser.exit(status=2, message="端口必须在 1 到 65535 之间\n")

    needs_build = args.build or not frontend_is_built()
    if needs_build:
        if args.skip_build and not args.build:
            print(
                "前端尚未构建（frontend/dist/index.html 不存在）。"
                + BUILD_HINT
                + "，或去掉 --skip-build 让脚本自动构建。",
                file=sys.stderr,
            )
            return 2
        if not build_frontend():
            return 2

    if not port_is_available(args.host, args.port):
        print(
            f"端口已被占用: {args.host}:{args.port}；请关闭占用进程或使用 --port 指定其他端口。",
            file=sys.stderr,
        )
        return 2

    import uvicorn

    from app.core.database import DATABASE_PATH, init_db
    from app.main import create_app

    init_db()  # Creates only registered, missing tables; never deletes data.
    maybe_daily_backup()
    url = f"http://{args.host}:{args.port}/"
    print("PhotoLibrary")
    print(f"Database: {DATABASE_PATH}")
    print(f"URL:      {url}")
    print("按 Ctrl+C 停止。")
    if not args.no_browser:
        threading.Timer(1.5, open_browser, args=(url,)).start()

    try:
        uvicorn.run(create_app(), host=args.host, port=args.port, log_level="info")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())