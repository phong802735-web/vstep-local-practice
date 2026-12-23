"""Bảo vệ tài nguyên máy lab: hàng đợi AI tuần tự (Semaphore=1), ETA và giới hạn lưu trữ."""
import asyncio
from collections import deque
from pathlib import Path
from typing import Any

from fastapi import HTTPException

DEFAULT_JOB_DURATION_SEC = 75.0


class QueueFullError(Exception):
    """Hàng đợi chấm AI đã đạt số bài chờ tối đa."""


def _extract_skill(job_key: str) -> str:
    if ":" in job_key:
        return job_key.rsplit(":", 1)[1].strip().lower()
    return "writing"


class AIGradingQueue:
    """Đảm bảo tại một thời điểm chỉ có đúng 1 tác vụ faster-whisper hoặc LLM chạy trên CPU."""

    def __init__(self, max_concurrency: int = 1, default_duration_sec: float = DEFAULT_JOB_DURATION_SEC) -> None:
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._running_job: str | None = None
        self._waiting_jobs: list[str] = []
        self._default_duration_sec = float(default_duration_sec)
        self._duration_history: dict[str, deque[float]] = {
            "writing": deque(maxlen=5),
            "speaking": deque(maxlen=5),
        }

    def record_duration(self, skill: str, elapsed_sec: float) -> None:
        """Ghi nhận thời gian xử lý thực tế (trung bình trượt 5 lần gần nhất)."""
        if elapsed_sec <= 0:
            return
        key = skill.strip().lower()
        if key not in self._duration_history:
            self._duration_history[key] = deque(maxlen=5)
        self._duration_history[key].append(float(elapsed_sec))

    def get_average_duration(self, skill: str) -> float:
        key = skill.strip().lower()
        hist = self._duration_history.get(key)
        if not hist:
            return self._default_duration_sec
        return sum(hist) / len(hist)

    def get_estimated_wait_sec(self, job_key: str) -> int | None:
        """Ước tính số giây chờ cho tác vụ đang nằm trong hàng đợi (`queued`)."""
        if job_key == self._running_job:
            return 0
        if job_key not in self._waiting_jobs:
            return None
        idx = self._waiting_jobs.index(job_key)
        total = 0.0
        if self._running_job:
            total += self.get_average_duration(_extract_skill(self._running_job))
        for ahead_key in self._waiting_jobs[:idx]:
            total += self.get_average_duration(_extract_skill(ahead_key))
        return max(1, int(round(total)))

    def reserve(self, job_key: str, max_waiting: int) -> int:
        """Đăng ký trước vị trí chờ trong hàng đợi trước khi trả HTTP 202."""
        if job_key == self._running_job:
            return 0
        if job_key in self._waiting_jobs:
            return self._waiting_jobs.index(job_key) + 1
        if len(self._waiting_jobs) >= max_waiting:
            raise QueueFullError(
                f"Hàng đợi chấm AI đang đầy ({len(self._waiting_jobs)}/{max_waiting} bài đang chờ). "
                "Vui lòng thử lại sau ít phút."
            )
        self._waiting_jobs.append(job_key)
        return len(self._waiting_jobs)

    def release_reservation(self, job_key: str) -> None:
        if job_key in self._waiting_jobs:
            self._waiting_jobs.remove(job_key)
        if self._running_job == job_key:
            self._running_job = None

    async def acquire(self, job_key: str) -> None:
        """Chờ tới lượt Semaphore(1) để chạy tác vụ AI."""
        await self._semaphore.acquire()
        if job_key in self._waiting_jobs:
            self._waiting_jobs.remove(job_key)
        self._running_job = job_key

    def release(self, job_key: str) -> None:
        """Giải phóng Semaphore(1) sau khi hoàn tất tác vụ."""
        if self._running_job == job_key:
            self._running_job = None
        self._semaphore.release()

    def get_position(self, job_key: str) -> int:
        """Trả về 0 nếu đang chạy, >=1 nếu đang chờ, -1 nếu không có trong hàng đợi."""
        if self._running_job == job_key:
            return 0
        if job_key in self._waiting_jobs:
            return self._waiting_jobs.index(job_key) + 1
        return -1

    def get_queue_status(self) -> dict[str, Any]:
        return {
            "running": self._running_job,
            "running_count": 1 if self._running_job else 0,
            "waiting_count": len(self._waiting_jobs),
            "waiting": list(self._waiting_jobs),
            "avg_duration_sec": {
                "writing": round(self.get_average_duration("writing"), 1),
                "speaking": round(self.get_average_duration("speaking"), 1),
            },
        }


def get_directory_size_bytes(directory: Path) -> int:
    if not directory.exists():
        return 0
    total = 0
    for path in directory.rglob("*"):
        if path.is_file():
            try:
                total += path.stat().st_size
            except OSError:
                continue
    return total


def check_audio_file_size(size_bytes: int, max_mb: float) -> None:
    """Từ chối tệp ghi âm vượt quá VSTEP_MAX_AUDIO_MB với HTTP 413."""
    limit_bytes = int(max_mb * 1024 * 1024)
    if size_bytes > limit_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"Tệp âm thanh vượt quá giới hạn cho phép ({max_mb:g} MB).",
        )


def check_storage_capacity(submissions_dir: Path, incoming_bytes: int, max_gb: float) -> None:
    """Từ chối lưu thêm nếu tổng dung lượng data/submissions/ vượt quá VSTEP_MAX_STORAGE_GB (HTTP 507)."""
    current_bytes = get_directory_size_bytes(submissions_dir)
    limit_bytes = int(max_gb * 1024 * 1024 * 1024)
    if current_bytes + incoming_bytes > limit_bytes:
        raise HTTPException(
            status_code=507,
            detail=(
                f"Dung lượng lưu trữ bài nộp đã đạt giới hạn ({max_gb:g} GB). "
                "Vui lòng liên hệ quản trị viên để dọn bớt dữ liệu cũ."
            ),
        )


def get_storage_usage_info(submissions_dir: Path, max_gb: float) -> dict[str, Any]:
    used_bytes = get_directory_size_bytes(submissions_dir)
    used_mb = round(used_bytes / (1024 * 1024), 2)
    used_gb = round(used_bytes / (1024 * 1024 * 1024), 4)
    limit_bytes = max(1, int(max_gb * 1024 * 1024 * 1024))
    return {
        "used_bytes": used_bytes,
        "used_mb": used_mb,
        "used_gb": used_gb,
        "max_gb": max_gb,
        "percent_used": round(min(100.0, (used_bytes / limit_bytes) * 100.0), 2),
    }
