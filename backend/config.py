import json
import os
from pathlib import Path
from typing import Any

BASE_DIR = Path(__file__).resolve().parent.parent
EXAMS_DIR = BASE_DIR / "exams"
AUDIO_DIR = EXAMS_DIR / "audio"
DATA_DIR = BASE_DIR / "data"
SUBMISSIONS_DIR = DATA_DIR / "submissions"
FRONTEND_DIR = BASE_DIR / "frontend"
SETTINGS_FILE = DATA_DIR / "settings.json"
SESSIONS_FILE = DATA_DIR / "sessions.json"

DEFAULT_SETTINGS: dict[str, Any] = {
    "provider": "ollama",
    "base_url": "http://localhost:11434",
    "api_key": "",
    "model_name": "qwen2.5:7b",
    "whisper_model": "base.en",
    "num_thread": 4,
    "force_cpu": True,
}


def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on")


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


GROUP_MODE: bool = _env_bool("VSTEP_GROUP_MODE", False)
TRUST_PROXY: bool = _env_bool("VSTEP_TRUST_PROXY", False)
ADMIN_PASSWORD: str = os.getenv("VSTEP_ADMIN_PASSWORD", "")
MAX_ACTIVE_USERS: int = max(1, _env_int("VSTEP_MAX_ACTIVE_USERS", 10))
MAX_PENDING_REQUESTS: int = max(1, _env_int("VSTEP_MAX_PENDING_REQUESTS", 20))
MAX_AI_QUEUE: int = max(1, _env_int("VSTEP_MAX_AI_QUEUE", 8))
DAILY_WRITING_QUOTA: int = max(0, _env_int("VSTEP_DAILY_WRITING_QUOTA", 8))
DAILY_SPEAKING_QUOTA: int = max(0, _env_int("VSTEP_DAILY_SPEAKING_QUOTA", 10))
MAX_AUDIO_MB: float = max(0.1, _env_float("VSTEP_MAX_AUDIO_MB", 15.0))
MAX_STORAGE_GB: float = max(0.01, _env_float("VSTEP_MAX_STORAGE_GB", 5.0))


def validate_group_mode_config() -> None:
    """Từ chối khởi động nếu bật chế độ nhóm mà chưa đặt mật khẩu quản trị đủ mạnh."""
    if GROUP_MODE and len(ADMIN_PASSWORD) < 8:
        raise RuntimeError(
            "VSTEP_GROUP_MODE=true yêu cầu biến môi trường VSTEP_ADMIN_PASSWORD dài tối thiểu 8 ký tự.\n"
            "Ví dụ khởi động đúng:\n"
            "  VSTEP_GROUP_MODE=true VSTEP_ADMIN_PASSWORD='mat_khau_manh_it_nhat_8_ky_tu' ./start.sh"
        )


def load_settings() -> dict[str, Any]:
    """Đọc cấu hình từ data/settings.json; trả về mặc định nếu chưa tồn tại hoặc lỗi."""
    if not SETTINGS_FILE.exists():
        return dict(DEFAULT_SETTINGS)
    try:
        raw = json.loads(SETTINGS_FILE.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            return dict(DEFAULT_SETTINGS)
        merged = dict(DEFAULT_SETTINGS)
        merged.update(raw)
        return merged
    except (OSError, json.JSONDecodeError):
        return dict(DEFAULT_SETTINGS)


def save_settings(settings: dict[str, Any]) -> dict[str, Any]:
    """Lưu cấu hình vào data/settings.json và trả về bản đã chuẩn hóa."""
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    merged = dict(DEFAULT_SETTINGS)
    merged.update(settings)
    SETTINGS_FILE.write_text(
        json.dumps(merged, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return merged
