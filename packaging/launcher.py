"""PhotoLibrary portable/exe launcher.

Starts the local FastAPI server (which serves the bundled frontend) and opens
the browser. Data lives next to the executable, so the folder can be copied
between machines without an installer.
"""

from __future__ import annotations

import argparse
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path


def configure_console() -> None:
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        except Exception:
            pass
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_root() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[1]


def bundled_frontend() -> Path:
    if is_frozen():
        base = Path(getattr(sys, "_MEIPASS", app_root()))
        return base / "frontend_dist"
    return app_root() / "frontend" / "dist"


def configure_environment() -> Path:
    """Resolve app/data paths.

    Portable mode (default): data lives next to the executable.
    Installed mode (installed.flag present): the program files stay in the
    install folder while user data lives in %LOCALAPPDATA%\PhotoLibrary, so
    upgrades and uninstall never touch the library.
    An explicit datadir.txt (written by the installer for custom locations)
    wins over both.
    """
    root = app_root()
    explicit_data = os.environ.get("PHOTOLIBRARY_DATA_DIR")
    marker = root / "datadir.txt"
    if explicit_data:
        data_dir = Path(explicit_data)
        project_root = Path(os.environ.get("PHOTOLIBRARY_PROJECT_ROOT") or data_dir.parent)
    elif marker.is_file():
        data_dir = Path(marker.read_text(encoding="utf-8-sig").strip())
        project_root = data_dir.parent
    elif (root / "installed.flag").is_file():
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "PhotoLibrary"
        project_root = base
        data_dir = base / "data"
    else:
        project_root = root
        data_dir = root / "data"
    os.environ.setdefault("PHOTOLIBRARY_PROJECT_ROOT", str(project_root))
    os.environ.setdefault("PHOTOLIBRARY_DATA_DIR", str(data_dir))
    data_dir.mkdir(parents=True, exist_ok=True)
    return root


def find_port(host: str, preferred: int) -> int:
    for port in range(preferred, preferred + 11):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                probe.bind((host, port))
            except OSError:
                continue
        return port
    return preferred


def maybe_daily_backup() -> None:
    try:
        from datetime import datetime, timezone

        from app.services.backups import create_backup, list_backups

        backups = list_backups(limit=1)
        if backups:
            created = datetime.fromisoformat(backups[0]["created_at"])
            if (datetime.now(timezone.utc) - created).total_seconds() < 24 * 60 * 60:
                return
        metadata = create_backup("daily")
        print(f"每日备份: {metadata['name']}", flush=True)
    except Exception as error:  # noqa: BLE001 - startup must not fail on backup
        print(f"备份跳过: {error}", file=sys.stderr, flush=True)


def open_browser(url: str) -> None:
    try:
        webbrowser.open(url)
    except Exception:
        pass


def main(argv=None) -> int:
    configure_console()
    parser = argparse.ArgumentParser(description="PhotoLibrary 便携启动器")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args(argv)

    root = configure_environment()
    dist = bundled_frontend()
    if not (dist / "index.html").is_file():
        print(f"找不到前端构建: {dist}", file=sys.stderr)
        return 2

    sys.path.insert(0, str(root / "backend"))

    import uvicorn

    from app.core.database import DATABASE_PATH, init_db
    from app.main import create_app

    init_db()
    maybe_daily_backup()

    port = find_port(args.host, args.port)
    url = f"http://{args.host}:{port}/"
    print("PhotoLibrary", flush=True)
    print(f"数据目录: {DATABASE_PATH.parent}", flush=True)
    print(f"图库数据: {DATABASE_PATH}", flush=True)
    print(f"打开地址: {url}", flush=True)
    if not args.no_browser:
        threading.Timer(1.2, open_browser, args=(url,)).start()

    try:
        uvicorn.run(create_app(frontend_dist=dist), host=args.host, port=port, log_level="info")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())