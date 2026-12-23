"""Công cụ CLI kiểm tra tính hợp lệ của tệp JSON đề thi VSTEP."""
import json
from pathlib import Path
import sys

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.exam_validator import validate_exam_data


def main() -> int:
    if len(sys.argv) < 2:
        print("Cách dùng: python scripts/validate_exam.py <duong_dan_tep_exam.json>")
        return 2

    target = Path(sys.argv[1])
    if not target.is_file():
        print(f"LỖI: Không tìm thấy tệp '{target}'.")
        return 1

    try:
        data = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"LỖI: Không đọc được JSON hợp lệ: {exc}")
        return 1

    errors = validate_exam_data(data)
    if errors:
        print(f"KHÔNG HỢP LỆ ({len(errors)} lỗi):")
        for err in errors:
            print(f"  - {err}")
        return 1

    meta = data.get("metadata", {})
    print(f"HỢP LỆ: {target} (id={meta.get('id')}, title={meta.get('title')})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
