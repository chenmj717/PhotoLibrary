import argparse
import sys
from pathlib import Path


for stream in (sys.stdout, sys.stderr):
    if hasattr(stream, "reconfigure"):
        stream.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "backend"))

from app.services.scanner import (  # noqa: E402
    OTHER_IMAGE_CANDIDATE_EXTENSIONS,
    RAW_CANDIDATE_EXTENSIONS,
    ScanRootError,
    scan_library,
)


def main() -> int:
    parser = argparse.ArgumentParser(description="只读扫描照片目录并输出文件统计")
    parser.add_argument("root", type=Path, help="要扫描的照片根目录")
    parser.add_argument("--samples", type=int, default=5, help="显示的照片示例数量，最多 10")
    args = parser.parse_args()

    try:
        result = scan_library(args.root)
    except ScanRootError as error:
        parser.exit(status=2, message=f"错误: {error}\n")

    print("PhotoLibrary Scanner")
    print(f"\nRoot:\n{result.root}\n")
    print(f"Total files:        {result.total_files}")
    print(f"Supported photos:   {result.supported_photos}")
    print(f"Unsupported files:  {result.unsupported_files}")
    print(f"Errors:             {result.errors}")

    print("\nExtensions:")
    for extension, count in sorted(result.extension_counts.items()):
        print(f"{extension or '(none)':<12} {count}")

    for label, candidates in (
        ("RAW candidates", RAW_CANDIDATE_EXTENSIONS),
        ("Other image candidates", OTHER_IMAGE_CANDIDATE_EXTENSIONS),
    ):
        counts = {ext: count for ext, count in result.extension_counts.items() if ext in candidates}
        if counts:
            print(f"\n{label}:")
            for extension, count in sorted(counts.items()):
                print(f"{extension:<12} {count}")

    sample_limit = min(max(args.samples, 0), 10)
    if sample_limit:
        print(f"\nSample photos (first {sample_limit}):")
        for photo in result.photos[:sample_limit]:
            print(photo.file_path)

    if result.error_details:
        print("\nScan errors (first 5):")
        for error in result.error_details[:5]:
            print(f"{error.path}: {error.message}")

    return 1 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
