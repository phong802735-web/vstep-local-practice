import asyncio
from contextlib import asynccontextmanager
import json
import mimetypes
from pathlib import Path
import re
import time
from typing import Any, Literal

from fastapi import BackgroundTasks, FastAPI, File, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import config
from backend.ai_grader import grade_speaking_submission, grade_writing_submission
from backend.exam_validator import validate_exam_data
from backend.auth import (
    ADMIN_COOKIE_NAME,
    ActiveLimitError,
    IPRateLimiter,
    PendingLimitError,
    SESSION_COOKIE_NAME,
    SessionManager,
    SessionNotFoundError,
    get_client_ip,
    is_secure_request,
    verify_admin_password,
)
from backend.grader import atomic_write_json, build_submission_record
from backend.llm_client import LLMClientError, generate_json_response
from backend.resource_guard import (
    AIGradingQueue,
    QueueFullError,
    check_audio_file_size,
    check_storage_capacity,
    get_storage_usage_info,
)
from backend.stt_service import transcribe_audio


@asynccontextmanager
async def lifespan(_: FastAPI):
    config.validate_group_mode_config()
    yield


app = FastAPI(title="VSTEP Local Exam Simulator", version="0.5.0", lifespan=lifespan)

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]+$")
ALLOWED_SPEAKING_PARTS = {"part1", "part2", "part3"}
ALLOWED_AUDIO_EXTS = {".webm", ".wav", ".mp3", ".ogg"}

_SUBMISSION_LOCKS: dict[str, asyncio.Lock] = {}
session_manager = SessionManager(config.SESSIONS_FILE)
auth_rate_limiter = IPRateLimiter(max_requests=5, window_sec=10 * 60)
admin_rate_limiter = IPRateLimiter(max_requests=5, window_sec=10 * 60)
ai_queue = AIGradingQueue(max_concurrency=1)


def _get_submission_lock(submission_id: str) -> asyncio.Lock:
    lock = _SUBMISSION_LOCKS.get(submission_id)
    if lock is None:
        lock = asyncio.Lock()
        _SUBMISSION_LOCKS[submission_id] = lock
    return lock


class SettingsPayload(BaseModel):
    provider: Literal["ollama", "openai_compatible"] = "ollama"
    base_url: str = Field(default="http://localhost:11434", min_length=1)
    api_key: str = ""
    model_name: str = Field(default="qwen2.5:7b", min_length=1)
    whisper_model: Literal["base.en", "small.en"] = "base.en"
    num_thread: int = Field(default=8, ge=1, le=256)
    force_cpu: bool = True


class SubmissionPayload(BaseModel):
    exam_id: str = Field(..., min_length=1)
    mode: Literal["full", "listening", "reading", "writing", "speaking"] = "full"
    listening_answers: dict[str, str] = Field(default_factory=dict)
    reading_answers: dict[str, str] = Field(default_factory=dict)
    writing_answers: dict[str, str] = Field(default_factory=dict)


class AuthRequestPayload(BaseModel):
    full_name: str = Field(..., min_length=2, max_length=80)
    student_id: str = Field(..., min_length=2, max_length=30)


class AdminLoginPayload(BaseModel):
    password: str = Field(..., min_length=1)


def _is_valid_id(value: str) -> bool:
    return bool(SAFE_ID_RE.match(value))


def _is_valid_filename(value: str) -> bool:
    return bool(SAFE_FILENAME_RE.match(value)) and ".." not in value


def _load_exam_data(exam_id: str) -> dict[str, Any]:
    if not _is_valid_id(exam_id):
        raise HTTPException(status_code=400, detail="Mã đề thi không hợp lệ.")

    exams_root = config.EXAMS_DIR.resolve()
    target_path = (config.EXAMS_DIR / f"{exam_id}.json").resolve()
    if target_path.parent != exams_root or not target_path.is_file():
        raise HTTPException(status_code=404, detail=f"Không tìm thấy đề thi '{exam_id}'.")

    try:
        return json.loads(target_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Lỗi đọc tệp đề thi: {exc}") from exc


def _resolve_submission_file(submission_id: str) -> Path:
    if not _is_valid_id(submission_id):
        raise HTTPException(status_code=404, detail="Không tìm thấy bài nộp.")

    root = config.SUBMISSIONS_DIR.resolve()
    target_dir = (config.SUBMISSIONS_DIR / submission_id).resolve()
    sub_file = target_dir / "submission.json"
    if target_dir.parent != root or not sub_file.is_file():
        raise HTTPException(status_code=404, detail=f"Không tìm thấy bài nộp '{submission_id}'.")
    return sub_file


def _read_submission_json(sub_file: Path) -> dict[str, Any]:
    return json.loads(sub_file.read_text(encoding="utf-8"))


def _save_submission_json(sub_file: Path, record: dict[str, Any]) -> None:
    atomic_write_json(sub_file, record)


def _guess_audio_media_type(path: Path) -> str:
    ext = path.suffix.lower()
    if ext == ".wav":
        return "audio/wav"
    if ext == ".mp3":
        return "audio/mpeg"
    if ext == ".ogg":
        return "audio/ogg"
    if ext == ".webm":
        return "audio/webm"
    guessed, _ = mimetypes.guess_type(str(path))
    return guessed or "application/octet-stream"


# ===== AUTH & RBAC HELPERS =====
async def _get_caller_context(request: Request) -> dict[str, Any]:
    is_admin = await session_manager.is_valid_admin_token(request.cookies.get(ADMIN_COOKIE_NAME))
    student = await session_manager.get_session_by_token(request.cookies.get(SESSION_COOKIE_NAME))
    return {"is_admin": is_admin, "student": student}


async def _require_admin(request: Request) -> dict[str, Any]:
    if not config.GROUP_MODE:
        return {"is_admin": True, "student": None}
    ctx = await _get_caller_context(request)
    if not ctx["is_admin"]:
        raise HTTPException(status_code=403, detail="Chức năng này chỉ dành cho quản trị viên (Admin).")
    return ctx


async def _require_approved_or_admin(request: Request) -> dict[str, Any]:
    if not config.GROUP_MODE:
        return {"is_admin": True, "student": None}

    ctx = await _get_caller_context(request)
    if ctx["is_admin"]:
        return ctx

    student = ctx["student"]
    if not student:
        raise HTTPException(status_code=401, detail="Vui lòng nhập Họ tên & MSSV để xin tham gia phòng thi.")

    status = student.get("status")
    if status == "pending":
        raise HTTPException(status_code=403, detail="Phiên của bạn đang chờ quản trị viên duyệt.")
    if status == "rejected":
        raise HTTPException(status_code=403, detail="Yêu cầu tham gia của bạn đã bị từ chối.")
    if status == "revoked":
        raise HTTPException(status_code=403, detail="Quyền truy cập của bạn đã bị quản trị viên thu hồi.")
    if status != "approved":
        raise HTTPException(status_code=403, detail="Phiên không hợp lệ.")

    # Kiểm tra trần số học viên hoạt động trong 20 phút gần nhất
    active_others = await session_manager.count_active_approved(exclude_session_id=student["session_id"])
    if active_others >= config.MAX_ACTIVE_USERS:
        raise HTTPException(
            status_code=503,
            detail=(
                f"Phòng thi đang đầy ({active_others}/{config.MAX_ACTIVE_USERS} người đang hoạt động). "
                "Vui lòng quay lại sau."
            ),
        )

    await session_manager.touch_active(student["session_id"])
    return ctx


def _assert_submission_ownership(record: dict[str, Any], ctx: dict[str, Any]) -> None:
    if not config.GROUP_MODE or ctx["is_admin"]:
        return
    student = ctx.get("student")
    owner_id = record.get("owner_session_id")
    if not student or not owner_id or owner_id != student.get("session_id"):
        raise HTTPException(status_code=403, detail="Bạn không có quyền truy cập bài nộp này.")


def _enrich_queue_positions(submission_id: str, record: dict[str, Any]) -> dict[str, Any]:
    for skill in ("writing", "speaking"):
        section = record.get(skill)
        if not isinstance(section, dict):
            continue
        job_key = f"{submission_id}:{skill}"
        if section.get("status") in ("queued", "grading"):
            pos = ai_queue.get_position(job_key)
            section["queue_position"] = pos if pos >= 0 else None
            section["estimated_wait_sec"] = (
                ai_queue.get_estimated_wait_sec(job_key) if section.get("status") == "queued" else 0
            )
        else:
            section["queue_position"] = None
            section["estimated_wait_sec"] = None
    return record


# ===== AUTH & ADMIN ENDPOINTS =====
@app.get("/api/auth/me")
async def auth_me(request: Request) -> dict[str, Any]:
    ctx = await _get_caller_context(request)
    active_count = await session_manager.count_active_approved() if config.GROUP_MODE else 0
    daily_limits = {
        "writing": config.DAILY_WRITING_QUOTA,
        "speaking": config.DAILY_SPEAKING_QUOTA,
    }
    quota_reset_at = "00:00 (giờ máy lab)"

    if not config.GROUP_MODE:
        return {
            "group_mode": False,
            "is_admin": False,
            "status": "approved",
            "full_name": "",
            "student_id": "",
            "verification_code": None,
            "daily_limits": daily_limits,
            "remaining_quota": dict(daily_limits),
            "quota_reset_at": quota_reset_at,
            "active_users_count": active_count,
            "max_active_users": config.MAX_ACTIVE_USERS,
        }

    is_admin = ctx["is_admin"]
    student = ctx["student"]

    if is_admin and not student:
        return {
            "group_mode": True,
            "is_admin": True,
            "status": "approved",
            "full_name": "Quản trị viên",
            "student_id": "ADMIN",
            "verification_code": None,
            "daily_limits": daily_limits,
            "remaining_quota": {"writing": 999, "speaking": 999},
            "quota_reset_at": quota_reset_at,
            "active_users_count": active_count,
            "max_active_users": config.MAX_ACTIVE_USERS,
        }

    if not student:
        return {
            "group_mode": True,
            "is_admin": is_admin,
            "status": "none",
            "full_name": "",
            "student_id": "",
            "verification_code": None,
            "daily_limits": daily_limits,
            "remaining_quota": {"writing": 0, "speaking": 0},
            "quota_reset_at": quota_reset_at,
            "active_users_count": active_count,
            "max_active_users": config.MAX_ACTIVE_USERS,
        }

    status = student.get("status", "none")
    remaining = (
        await session_manager.get_remaining_quota(
            student["session_id"],
            config.DAILY_WRITING_QUOTA,
            config.DAILY_SPEAKING_QUOTA,
        )
        if status == "approved"
        else {"writing": 0, "speaking": 0}
    )

    return {
        "group_mode": True,
        "is_admin": is_admin,
        "status": status,
        "full_name": student.get("full_name", ""),
        "student_id": student.get("student_id", ""),
        "verification_code": student.get("verification_code") if status == "pending" else None,
        "daily_limits": daily_limits,
        "remaining_quota": remaining,
        "quota_reset_at": quota_reset_at,
        "active_users_count": active_count,
        "max_active_users": config.MAX_ACTIVE_USERS,
    }


@app.post("/api/auth/request")
async def auth_request(
    payload: AuthRequestPayload,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    if not config.GROUP_MODE:
        return {"group_mode": False, "status": "approved"}

    client_ip = get_client_ip(request)
    allowed, retry_after = auth_rate_limiter.check_and_record(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Bạn đã gửi quá nhiều yêu cầu từ IP này. Vui lòng thử lại sau {retry_after} giây.",
        )

    full_name = payload.full_name.strip()
    student_id = payload.student_id.strip()
    if len(full_name) < 2 or len(student_id) < 2:
        raise HTTPException(status_code=400, detail="Họ tên và MSSV không hợp lệ.")

    try:
        sess_public, raw_token = await session_manager.create_student_request(
            full_name=full_name,
            student_id=student_id,
            max_pending=config.MAX_PENDING_REQUESTS,
        )
    except PendingLimitError as exc:
        raise HTTPException(status_code=429, detail=str(exc)) from exc

    response.set_cookie(
        key=SESSION_COOKIE_NAME,
        value=raw_token,
        httponly=True,
        samesite="lax",
        secure=is_secure_request(request),
        path="/",
    )

    return {
        "status": "pending",
        "session_id": sess_public["session_id"],
        "full_name": sess_public["full_name"],
        "student_id": sess_public["student_id"],
        "verification_code": sess_public["verification_code"],
        "message": "Đã gửi yêu cầu. Vui lòng gửi mã đối chiếu 4 số này cho quản trị viên để duyệt.",
    }


@app.post("/api/auth/logout")
async def auth_logout(response: Response) -> dict[str, Any]:
    response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")
    return {"ok": True}


@app.post("/api/admin/login")
async def admin_login(
    payload: AdminLoginPayload,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    if not config.GROUP_MODE:
        raise HTTPException(
            status_code=400,
            detail="Máy chủ đang chạy chế độ cá nhân (VSTEP_GROUP_MODE=false), không cần đăng nhập Admin.",
        )

    client_ip = get_client_ip(request)
    allowed, retry_after = admin_rate_limiter.check_and_record(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=429,
            detail=f"Đăng nhập sai quá nhiều lần. Vui lòng thử lại sau {retry_after} giây.",
        )

    if not verify_admin_password(payload.password, config.ADMIN_PASSWORD):
        raise HTTPException(status_code=401, detail="Mật khẩu quản trị không đúng.")

    raw_admin_token = await session_manager.create_admin_session()
    response.set_cookie(
        key=ADMIN_COOKIE_NAME,
        value=raw_admin_token,
        httponly=True,
        samesite="lax",
        secure=is_secure_request(request),
        path="/",
        max_age=12 * 3600,
    )
    return {"ok": True, "is_admin": True}


@app.post("/api/admin/logout")
async def admin_logout(request: Request, response: Response) -> dict[str, Any]:
    raw_token = request.cookies.get(ADMIN_COOKIE_NAME)
    await session_manager.revoke_admin_token(raw_token)
    response.delete_cookie(key=ADMIN_COOKIE_NAME, path="/")
    return {"ok": True}


@app.get("/api/admin/sessions")
async def admin_list_sessions(request: Request) -> dict[str, Any]:
    await _require_admin(request)
    grouped = await session_manager.list_sessions_grouped()
    return {
        **grouped,
        "max_active_users": config.MAX_ACTIVE_USERS,
        "max_pending_requests": config.MAX_PENDING_REQUESTS,
        "max_ai_queue": config.MAX_AI_QUEUE,
        "daily_limits": {
            "writing": config.DAILY_WRITING_QUOTA,
            "speaking": config.DAILY_SPEAKING_QUOTA,
        },
        "daily_writing_quota": config.DAILY_WRITING_QUOTA,
        "daily_speaking_quota": config.DAILY_SPEAKING_QUOTA,
        "ai_queue": {
            **ai_queue.get_queue_status(),
            "max_queue": config.MAX_AI_QUEUE,
        },
        "storage": get_storage_usage_info(config.SUBMISSIONS_DIR, config.MAX_STORAGE_GB),
    }


@app.post("/api/admin/sessions/{session_id}/approve")
async def admin_approve_session(session_id: str, request: Request) -> dict[str, Any]:
    await _require_admin(request)
    try:
        updated = await session_manager.approve_session(session_id, config.MAX_ACTIVE_USERS)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy phiên '{session_id}'.") from exc
    except ActiveLimitError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"ok": True, "session": updated}


@app.post("/api/admin/sessions/{session_id}/reject")
async def admin_reject_session(session_id: str, request: Request) -> dict[str, Any]:
    await _require_admin(request)
    try:
        updated = await session_manager.reject_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy phiên '{session_id}'.") from exc
    return {"ok": True, "session": updated}


@app.post("/api/admin/sessions/{session_id}/revoke")
async def admin_revoke_session(session_id: str, request: Request) -> dict[str, Any]:
    await _require_admin(request)
    try:
        updated = await session_manager.revoke_session(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy phiên '{session_id}'.") from exc
    return {"ok": True, "session": updated}


@app.post("/api/admin/sessions/{session_id}/reset-quota")
async def admin_reset_quota(session_id: str, request: Request) -> dict[str, Any]:
    """Đặt lại lượt chấm AI hôm nay của một phiên về 0 (chỉ Admin)."""
    await _require_admin(request)
    try:
        updated = await session_manager.reset_daily_quota(session_id)
    except SessionNotFoundError as exc:
        raise HTTPException(status_code=404, detail=f"Không tìm thấy phiên '{session_id}'.") from exc
    return {
        "ok": True,
        "session": updated,
        "daily_limits": {
            "writing": config.DAILY_WRITING_QUOTA,
            "speaking": config.DAILY_SPEAKING_QUOTA,
        },
    }


# ===== BACKGROUND AI GRADING JOBS =====
async def _run_writing_grading_job(
    submission_id: str,
    quota_session_id: str | None = None,
) -> None:
    job_key = f"{submission_id}:writing"
    sub_file = _resolve_submission_file(submission_id)
    lock = _get_submission_lock(submission_id)
    settings = config.load_settings()
    acquired = False

    try:
        await ai_queue.acquire(job_key)
        acquired = True
        start = time.perf_counter()

        async with lock:
            record = _read_submission_json(sub_file)
            writing = record.setdefault("writing", {})
            writing["status"] = "grading"
            writing["queue_position"] = 0
            exam_id = record.get("exam_id", "")
            writing_snapshot = dict(writing)
            _save_submission_json(sub_file, record)

        exam_data = _load_exam_data(exam_id)
        feedback = await grade_writing_submission(
            settings=settings,
            exam_data=exam_data,
            writing_record=writing_snapshot,
        )
        elapsed = round(time.perf_counter() - start, 2)
        ai_queue.record_duration("writing", elapsed)

        async with lock:
            record = _read_submission_json(sub_file)
            writing = record.setdefault("writing", {})
            writing["ai_feedback"] = feedback
            writing["status"] = "completed"
            writing["error_message"] = None
            writing["grading_duration_sec"] = elapsed
            writing["queue_position"] = None
            _save_submission_json(sub_file, record)

    except LLMClientError as exc:
        if quota_session_id:
            await session_manager.refund_daily_quota(quota_session_id, "writing")
        async with lock:
            record = _read_submission_json(sub_file)
            writing = record.setdefault("writing", {})
            writing["status"] = "error"
            writing["error_message"] = str(exc)
            writing["queue_position"] = None
            _save_submission_json(sub_file, record)
    except Exception as exc:  # pragma: no cover - defensive guard
        if quota_session_id:
            await session_manager.refund_daily_quota(quota_session_id, "writing")
        async with lock:
            record = _read_submission_json(sub_file)
            writing = record.setdefault("writing", {})
            writing["status"] = "error"
            writing["error_message"] = f"Lỗi không mong muốn khi chấm bài Viết: {exc}"
            writing["queue_position"] = None
            _save_submission_json(sub_file, record)
    finally:
        if acquired:
            ai_queue.release(job_key)
        else:
            ai_queue.release_reservation(job_key)


async def _run_speaking_grading_job(
    submission_id: str,
    quota_session_id: str | None = None,
) -> None:
    job_key = f"{submission_id}:speaking"
    sub_file = _resolve_submission_file(submission_id)
    lock = _get_submission_lock(submission_id)
    settings = config.load_settings()
    whisper_model = str(settings.get("whisper_model", "base.en")).strip() or "base.en"
    num_thread = int(settings.get("num_thread", 8))
    acquired = False

    try:
        await ai_queue.acquire(job_key)
        acquired = True
        start = time.perf_counter()

        async with lock:
            record = _read_submission_json(sub_file)
            speaking = record.setdefault("speaking", {})
            speaking["status"] = "grading"
            speaking["queue_position"] = 0
            exam_id = record.get("exam_id", "")
            audio_files = dict(speaking.get("audio_files") or {})
            _save_submission_json(sub_file, record)

        exam_data = _load_exam_data(exam_id)
        transcripts: dict[str, str] = {}
        speech_metrics: dict[str, dict[str, Any]] = {}
        audio_dir = sub_file.parent / "audio"

        for part_name in ("part1", "part2", "part3"):
            fname = audio_files.get(part_name)
            if not fname:
                continue
            target_audio = (audio_dir / fname).resolve()
            if target_audio.parent != audio_dir.resolve() or not target_audio.is_file():
                continue

            stt_result = await asyncio.to_thread(
                transcribe_audio,
                target_audio,
                whisper_model,
                num_thread,
            )
            transcripts[part_name] = stt_result.get("transcript", "")
            speech_metrics[part_name] = stt_result.get("metrics", {})

            async with lock:
                record = _read_submission_json(sub_file)
                speaking = record.setdefault("speaking", {})
                speaking.setdefault("transcripts", {})[part_name] = transcripts[part_name]
                speaking.setdefault("speech_metrics", {})[part_name] = speech_metrics[part_name]
                _save_submission_json(sub_file, record)

        feedback = await grade_speaking_submission(
            settings=settings,
            exam_data=exam_data,
            transcripts=transcripts,
            speech_metrics=speech_metrics,
        )
        elapsed = round(time.perf_counter() - start, 2)
        ai_queue.record_duration("speaking", elapsed)

        async with lock:
            record = _read_submission_json(sub_file)
            speaking = record.setdefault("speaking", {})
            speaking["transcripts"] = transcripts
            speaking["speech_metrics"] = speech_metrics
            speaking["ai_feedback"] = feedback
            speaking["status"] = "completed"
            speaking["error_message"] = None
            speaking["grading_duration_sec"] = elapsed
            speaking["queue_position"] = None
            _save_submission_json(sub_file, record)

    except LLMClientError as exc:
        if quota_session_id:
            await session_manager.refund_daily_quota(quota_session_id, "speaking")
        async with lock:
            record = _read_submission_json(sub_file)
            speaking = record.setdefault("speaking", {})
            speaking["status"] = "error"
            speaking["error_message"] = str(exc)
            speaking["queue_position"] = None
            _save_submission_json(sub_file, record)
    except Exception as exc:  # pragma: no cover - defensive guard
        if quota_session_id:
            await session_manager.refund_daily_quota(quota_session_id, "speaking")
        async with lock:
            record = _read_submission_json(sub_file)
            speaking = record.setdefault("speaking", {})
            speaking["status"] = "error"
            speaking["error_message"] = f"Lỗi không mong muốn khi chấm bài Nói: {exc}"
            speaking["queue_position"] = None
            _save_submission_json(sub_file, record)
    finally:
        if acquired:
            ai_queue.release(job_key)
        else:
            ai_queue.release_reservation(job_key)


# ===== EXAMS & AUDIO =====
@app.get("/api/exams")
async def list_exams(request: Request) -> list[dict[str, Any]]:
    """Quét exams/*.json và trả danh sách metadata hợp lệ."""
    await _require_approved_or_admin(request)
    if not config.EXAMS_DIR.exists():
        return []

    exams: list[dict[str, Any]] = []
    for path in sorted(config.EXAMS_DIR.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue
        metadata = data.get("metadata")
        if not isinstance(metadata, dict):
            continue
        exam_id = str(metadata.get("id", "")).strip()
        title = str(metadata.get("title", "")).strip()
        if not exam_id or not title or not _is_valid_id(exam_id):
            continue
        exams.append(
            {
                "id": exam_id,
                "title": title,
                "description": str(metadata.get("description", "")).strip(),
            }
        )
    return exams


@app.get("/api/exams/{exam_id}")
async def get_exam(exam_id: str, request: Request) -> dict[str, Any]:
    """Trả toàn bộ nội dung JSON của đề thi; chống path traversal."""
    await _require_approved_or_admin(request)
    return _load_exam_data(exam_id)


@app.post("/api/exams/import")
async def import_exam(request: Request, exam_data: dict[str, Any]) -> dict[str, Any]:
    """Nhập đề thi JSON mới vào thư mục exams/ (chỉ Admin khi bật chế độ nhóm)."""
    await _require_admin(request)
    errors = validate_exam_data(exam_data)
    if errors:
        raise HTTPException(
            status_code=400,
            detail={"message": "Đề thi JSON không hợp lệ.", "errors": errors},
        )
    metadata = exam_data["metadata"]
    exam_id = str(metadata["id"]).strip()
    title = str(metadata["title"]).strip()

    config.EXAMS_DIR.mkdir(parents=True, exist_ok=True)
    target = (config.EXAMS_DIR / f"{exam_id}.json").resolve()
    if target.parent != config.EXAMS_DIR.resolve():
        raise HTTPException(status_code=400, detail="Đường dẫn đề thi không hợp lệ.")

    atomic_write_json(target, exam_data)
    return {"ok": True, "exam_id": exam_id, "title": title}


@app.get("/api/audio/{filename}")
async def get_exam_audio(filename: str, request: Request) -> FileResponse:
    """Phục vụ tệp âm thanh đề thi trong exams/audio/ (chống path traversal)."""
    await _require_approved_or_admin(request)
    if not _is_valid_filename(filename):
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp âm thanh.")

    audio_root = config.AUDIO_DIR.resolve()
    target_path = (config.AUDIO_DIR / filename).resolve()
    if target_path.parent != audio_root or not target_path.is_file():
        raise HTTPException(status_code=404, detail=f"Không tìm thấy tệp âm thanh '{filename}'.")

    return FileResponse(path=target_path, media_type=_guess_audio_media_type(target_path))


@app.post("/api/audio/upload")
async def upload_exam_audio(request: Request, file: UploadFile = File(...)) -> dict[str, Any]:
    """Tải lên tệp âm thanh đề thi vào exams/audio/ (chỉ Admin khi bật chế độ nhóm)."""
    await _require_admin(request)
    original_name = Path(file.filename or "").name
    if not _is_valid_filename(original_name):
        raise HTTPException(status_code=400, detail="Tên tệp âm thanh không hợp lệ.")
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise HTTPException(status_code=400, detail="Định dạng không hỗ trợ. Chỉ chấp nhận .webm, .wav, .mp3, .ogg.")

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Tệp âm thanh rỗng.")
    check_audio_file_size(len(content), config.MAX_AUDIO_MB)

    config.AUDIO_DIR.mkdir(parents=True, exist_ok=True)
    target_path = (config.AUDIO_DIR / original_name).resolve()
    if target_path.parent != config.AUDIO_DIR.resolve():
        raise HTTPException(status_code=400, detail="Đường dẫn không hợp lệ.")
    target_path.write_bytes(content)
    return {"ok": True, "filename": original_name, "size_bytes": len(content)}


# ===== SUBMISSIONS & MISTAKES =====
@app.post("/api/submissions")
async def create_submission(payload: SubmissionPayload, request: Request) -> dict[str, Any]:
    """Nhận bài làm, chấm tự động Nghe & Đọc và lưu vào data/submissions/{id}/submission.json."""
    ctx = await _require_approved_or_admin(request)
    exam_data = _load_exam_data(payload.exam_id)

    owner_session_id: str | None = None
    owner_name: str | None = None
    if config.GROUP_MODE:
        if ctx["is_admin"] and not ctx["student"]:
            owner_session_id = "admin"
            owner_name = "Quản trị viên"
        elif ctx["student"]:
            owner_session_id = ctx["student"]["session_id"]
            owner_name = ctx["student"]["full_name"]

    record = build_submission_record(
        exam_data=exam_data,
        exam_id=payload.exam_id,
        mode=payload.mode,
        listening_answers=payload.listening_answers,
        reading_answers=payload.reading_answers,
        writing_answers=payload.writing_answers,
        owner_session_id=owner_session_id,
        owner_name=owner_name,
    )

    sub_file = config.SUBMISSIONS_DIR / record["submission_id"] / "submission.json"
    _save_submission_json(sub_file, record)
    return record


@app.get("/api/submissions")
async def list_submissions(request: Request) -> list[dict[str, Any]]:
    """Lấy danh sách bài đã nộp (cách ly theo owner_session_id trong chế độ nhóm)."""
    ctx = await _require_approved_or_admin(request)
    if not config.SUBMISSIONS_DIR.exists():
        return []

    restrict_owner = config.GROUP_MODE and not ctx["is_admin"]
    caller_sid = (ctx["student"] or {}).get("session_id") if restrict_owner else None

    summaries: list[dict[str, Any]] = []
    for sub_dir in sorted(config.SUBMISSIONS_DIR.iterdir(), reverse=True):
        if not sub_dir.is_dir():
            continue
        sub_file = sub_dir / "submission.json"
        if not sub_file.is_file():
            continue
        try:
            data = _read_submission_json(sub_file)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue

        if restrict_owner:
            owner_id = data.get("owner_session_id")
            if not owner_id or owner_id != caller_sid:
                continue

        listening = data.get("listening") or {}
        reading = data.get("reading") or {}
        writing = data.get("writing") or {}
        speaking = data.get("speaking") or {}
        audio_files = speaking.get("audio_files") or {}
        uploaded_parts = [k for k, v in audio_files.items() if v]

        summaries.append(
            {
                "submission_id": data.get("submission_id", sub_dir.name),
                "exam_id": data.get("exam_id", ""),
                "exam_title": data.get("exam_title", ""),
                "owner_name": data.get("owner_name"),
                "mode": data.get("mode", "full"),
                "submitted_at": data.get("submitted_at", ""),
                "listening_score_10": listening.get("score_10"),
                "listening_correct": listening.get("correct", 0),
                "listening_total": listening.get("total", 0),
                "listening_included": listening.get("included", False),
                "reading_score_10": reading.get("score_10"),
                "reading_correct": reading.get("correct", 0),
                "reading_total": reading.get("total", 0),
                "reading_included": reading.get("included", False),
                "writing_status": writing.get("status", "not_attempted"),
                "writing_score_10": (writing.get("ai_feedback") or {}).get("overall_score"),
                "writing_task1_words": (writing.get("task1") or {}).get("word_count", 0),
                "writing_task2_words": (writing.get("task2") or {}).get("word_count", 0),
                "speaking_status": speaking.get("status", "not_attempted"),
                "speaking_score_10": (speaking.get("ai_feedback") or {}).get("overall_score"),
                "speaking_parts_uploaded": uploaded_parts,
            }
        )
    return summaries


@app.get("/api/mistakes")
async def list_mistakes(request: Request) -> list[dict[str, Any]]:
    """Tổng hợp sổ lỗi câu sai/bỏ trống Nghe & Đọc (cách ly theo owner_session_id trong chế độ nhóm)."""
    ctx = await _require_approved_or_admin(request)
    if not config.SUBMISSIONS_DIR.exists():
        return []

    restrict_owner = config.GROUP_MODE and not ctx["is_admin"]
    caller_sid = (ctx["student"] or {}).get("session_id") if restrict_owner else None

    mistakes: list[dict[str, Any]] = []
    for sub_dir in sorted(config.SUBMISSIONS_DIR.iterdir(), reverse=True):
        if not sub_dir.is_dir():
            continue
        sub_file = sub_dir / "submission.json"
        if not sub_file.is_file():
            continue
        try:
            data = _read_submission_json(sub_file)
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(data, dict):
            continue

        if restrict_owner:
            owner_id = data.get("owner_session_id")
            if not owner_id or owner_id != caller_sid:
                continue

        sub_id = data.get("submission_id", sub_dir.name)
        exam_id = data.get("exam_id", "")
        exam_title = data.get("exam_title", exam_id)
        submitted_at = data.get("submitted_at", "")

        for skill in ("listening", "reading"):
            sec = data.get(skill) or {}
            if not sec.get("included"):
                continue
            for item in sec.get("details") or []:
                if not item.get("is_correct"):
                    mistakes.append(
                        {
                            "submission_id": sub_id,
                            "exam_id": exam_id,
                            "exam_title": exam_title,
                            "submitted_at": submitted_at,
                            "skill": skill,
                            "question_id": item.get("id", ""),
                            "question": item.get("question", ""),
                            "selected_answer": item.get("selected_answer"),
                            "correct_answer": item.get("correct_answer"),
                            "explanation": item.get("explanation", ""),
                        }
                    )
    return mistakes


@app.get("/api/submissions/{submission_id}")
async def get_submission(submission_id: str, request: Request) -> dict[str, Any]:
    """Lấy chi tiết đầy đủ một bài đã nộp (có kiểm tra quyền sở hữu)."""
    ctx = await _require_approved_or_admin(request)
    sub_file = _resolve_submission_file(submission_id)
    try:
        record = _read_submission_json(sub_file)
    except (OSError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=500, detail=f"Lỗi đọc bài nộp: {exc}") from exc

    _assert_submission_ownership(record, ctx)
    return _enrich_queue_positions(submission_id, record)


@app.post("/api/submissions/{submission_id}/grade-writing", status_code=202)
async def trigger_grade_writing(
    submission_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """Kích hoạt tác vụ chấm AI Writing qua hàng đợi tuần tự (HTTP 202)."""
    ctx = await _require_approved_or_admin(request)
    sub_file = _resolve_submission_file(submission_id)
    lock = _get_submission_lock(submission_id)
    job_key = f"{submission_id}:writing"

    quota_session_id: str | None = None
    async with lock:
        record = _read_submission_json(sub_file)
        _assert_submission_ownership(record, ctx)

        writing = record.setdefault("writing", {})
        if writing.get("status") in ("queued", "grading"):
            raise HTTPException(
                status_code=409,
                detail="Bài Viết hiện đang xếp hàng hoặc đang được chấm. Vui lòng chờ hoàn tất.",
            )

        if config.GROUP_MODE and not ctx["is_admin"] and ctx["student"]:
            quota_session_id = ctx["student"]["session_id"]
            allowed, _ = await session_manager.consume_daily_quota(
                quota_session_id, "writing", config.DAILY_WRITING_QUOTA
            )
            if not allowed:
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"Bạn đã sử dụng hết hạn mức chấm AI Writing hôm nay "
                        f"({config.DAILY_WRITING_QUOTA}/{config.DAILY_WRITING_QUOTA} lượt). "
                        "Hạn mức sẽ tự động đặt lại vào 00:00 ngày mai (giờ máy lab). "
                        "Bạn vẫn có thể luyện Nghe/Đọc và lưu bài mới bình thường. "
                        "Vui lòng liên hệ quản trị viên nếu cần thêm lượt."
                    ),
                )

        try:
            pos = ai_queue.reserve(job_key, max_waiting=config.MAX_AI_QUEUE)
        except QueueFullError as exc:
            if quota_session_id:
                await session_manager.refund_daily_quota(quota_session_id, "writing")
            raise HTTPException(status_code=429, detail=str(exc)) from exc

        writing["status"] = "queued"
        writing["queue_position"] = pos
        writing["error_message"] = None
        _save_submission_json(sub_file, record)

    background_tasks.add_task(_run_writing_grading_job, submission_id, quota_session_id)
    return {
        "accepted": True,
        "submission_id": submission_id,
        "status": "queued",
        "queue_position": pos,
        "estimated_wait_sec": ai_queue.get_estimated_wait_sec(job_key),
        "message": f"Đã đưa bài Viết vào hàng đợi chấm AI (vị trí số {pos}).",
    }


@app.post("/api/submissions/{submission_id}/grade-speaking", status_code=202)
async def trigger_grade_speaking(
    submission_id: str,
    request: Request,
    background_tasks: BackgroundTasks,
) -> dict[str, Any]:
    """Kích hoạt tác vụ STT + chấm AI Speaking qua hàng đợi tuần tự (HTTP 202)."""
    ctx = await _require_approved_or_admin(request)
    sub_file = _resolve_submission_file(submission_id)
    lock = _get_submission_lock(submission_id)
    job_key = f"{submission_id}:speaking"

    quota_session_id: str | None = None
    async with lock:
        record = _read_submission_json(sub_file)
        _assert_submission_ownership(record, ctx)

        speaking = record.setdefault("speaking", {})
        audio_files = speaking.get("audio_files") or {}
        if not any(audio_files.values()):
            raise HTTPException(
                status_code=400,
                detail="Chưa có tệp ghi âm Speaking nào để chấm (part1/part2/part3 đều trống).",
            )
        if speaking.get("status") in ("queued", "grading"):
            raise HTTPException(
                status_code=409,
                detail="Bài Nói hiện đang xếp hàng hoặc đang được xử lý. Vui lòng chờ hoàn tất.",
            )

        if config.GROUP_MODE and not ctx["is_admin"] and ctx["student"]:
            quota_session_id = ctx["student"]["session_id"]
            allowed, _ = await session_manager.consume_daily_quota(
                quota_session_id, "speaking", config.DAILY_SPEAKING_QUOTA
            )
            if not allowed:
                raise HTTPException(
                    status_code=429,
                    detail=(
                        f"Bạn đã sử dụng hết hạn mức chấm AI Speaking hôm nay "
                        f"({config.DAILY_SPEAKING_QUOTA}/{config.DAILY_SPEAKING_QUOTA} lượt). "
                        "Hạn mức sẽ tự động đặt lại vào 00:00 ngày mai (giờ máy lab). "
                        "Bạn vẫn có thể luyện Nghe/Đọc và lưu bài mới bình thường. "
                        "Vui lòng liên hệ quản trị viên nếu cần thêm lượt."
                    ),
                )

        try:
            pos = ai_queue.reserve(job_key, max_waiting=config.MAX_AI_QUEUE)
        except QueueFullError as exc:
            if quota_session_id:
                await session_manager.refund_daily_quota(quota_session_id, "speaking")
            raise HTTPException(status_code=429, detail=str(exc)) from exc

        speaking["status"] = "queued"
        speaking["queue_position"] = pos
        speaking["error_message"] = None
        _save_submission_json(sub_file, record)

    background_tasks.add_task(_run_speaking_grading_job, submission_id, quota_session_id)
    return {
        "accepted": True,
        "submission_id": submission_id,
        "status": "queued",
        "queue_position": pos,
        "estimated_wait_sec": ai_queue.get_estimated_wait_sec(job_key),
        "message": f"Đã đưa bài Nói vào hàng đợi chấm AI (vị trí số {pos}).",
    }


@app.post("/api/submissions/{submission_id}/speaking/{part_name}")
async def upload_speaking_audio(
    submission_id: str,
    part_name: str,
    request: Request,
    file: UploadFile = File(...),
) -> dict[str, Any]:
    """Nhận tệp âm thanh Speaking cho part1/part2/part3 có kiểm tra sở hữu & hạn mức dung lượng."""
    ctx = await _require_approved_or_admin(request)
    if part_name not in ALLOWED_SPEAKING_PARTS:
        raise HTTPException(
            status_code=400,
            detail="part_name không hợp lệ. Chỉ chấp nhận: part1, part2, part3.",
        )

    sub_file = _resolve_submission_file(submission_id)
    lock = _get_submission_lock(submission_id)
    async with lock:
        record_check = _read_submission_json(sub_file)
        _assert_submission_ownership(record_check, ctx)

    original_name = file.filename or ""
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_AUDIO_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Định dạng âm thanh '{ext or 'không rõ'}' không được hỗ trợ. Chỉ chấp nhận: .webm, .wav, .mp3, .ogg.",
        )

    # Đọc theo từng khối 1 MB và dừng ngay khi vượt trần VSTEP_MAX_AUDIO_MB
    chunk_size = 1024 * 1024
    limit_bytes = int(config.MAX_AUDIO_MB * 1024 * 1024)
    chunks: list[bytes] = []
    total_bytes = 0
    while True:
        chunk = await file.read(chunk_size)
        if not chunk:
            break
        total_bytes += len(chunk)
        if total_bytes > limit_bytes:
            check_audio_file_size(total_bytes, config.MAX_AUDIO_MB)
        chunks.append(chunk)

    if total_bytes == 0:
        raise HTTPException(status_code=400, detail="Tệp âm thanh tải lên bị rỗng.")
    check_storage_capacity(config.SUBMISSIONS_DIR, total_bytes, config.MAX_STORAGE_GB)

    audio_dir = sub_file.parent / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    for old_ext in ALLOWED_AUDIO_EXTS:
        old_path = audio_dir / f"{part_name}{old_ext}"
        if old_path.is_file() and old_ext != ext:
            old_path.unlink()

    saved_filename = f"{part_name}{ext}"
    saved_path = audio_dir / saved_filename
    with saved_path.open("wb") as out_f:
        for chunk in chunks:
            out_f.write(chunk)

    async with lock:
        record = _read_submission_json(sub_file)
        speaking = record.setdefault("speaking", {})
        speaking["included"] = True
        if speaking.get("status") not in ("queued", "grading"):
            speaking["status"] = "pending_ai_grading"
        audio_files = speaking.setdefault("audio_files", {"part1": None, "part2": None, "part3": None})
        audio_files[part_name] = saved_filename
        _save_submission_json(sub_file, record)

    return {
        "ok": True,
        "submission_id": submission_id,
        "part_name": part_name,
        "filename": saved_filename,
        "size_bytes": total_bytes,
        "audio_url": f"/api/submissions/{submission_id}/audio/{saved_filename}",
        "speaking_status": speaking["status"],
    }


@app.get("/api/submissions/{submission_id}/audio/{filename}")
async def get_submission_audio(submission_id: str, filename: str, request: Request) -> FileResponse:
    """Phát lại tệp ghi âm Speaking đã nộp (chống path traversal & kiểm tra sở hữu)."""
    ctx = await _require_approved_or_admin(request)
    sub_file = _resolve_submission_file(submission_id)
    record = _read_submission_json(sub_file)
    _assert_submission_ownership(record, ctx)

    if not _is_valid_filename(filename):
        raise HTTPException(status_code=404, detail="Không tìm thấy tệp ghi âm.")

    audio_root = (sub_file.parent / "audio").resolve()
    target_path = (audio_root / filename).resolve()
    if target_path.parent != audio_root or not target_path.is_file():
        raise HTTPException(status_code=404, detail=f"Không tìm thấy tệp ghi âm '{filename}'.")

    return FileResponse(path=target_path, media_type=_guess_audio_media_type(target_path))


# ===== ADMIN-ONLY AI SETTINGS =====
@app.get("/api/settings")
async def get_settings(request: Request) -> dict[str, Any]:
    """Đọc cấu hình AI hiện tại (chỉ Admin khi bật chế độ nhóm)."""
    await _require_admin(request)
    return config.load_settings()


@app.post("/api/settings")
async def update_settings(payload: SettingsPayload, request: Request) -> dict[str, Any]:
    """Lưu cấu hình AI vào data/settings.json (chỉ Admin khi bật chế độ nhóm)."""
    await _require_admin(request)
    return config.save_settings(payload.model_dump())


@app.post("/api/test-llm")
async def test_llm(request: Request, payload: SettingsPayload | None = None) -> dict[str, Any]:
    """Gửi prompt ngắn để kiểm tra kết nối AI (chỉ Admin khi bật chế độ nhóm)."""
    await _require_admin(request)
    settings = payload.model_dump() if payload is not None else config.load_settings()
    prompt = (
        'Hãy trả về đúng một đối tượng JSON sau, không thêm văn bản nào khác: '
        '{"status": "ok", "message": "Ket noi thanh cong"}'
    )
    start = time.perf_counter()
    try:
        result = await generate_json_response(settings=settings, prompt=prompt)
    except LLMClientError as exc:
        elapsed = round(time.perf_counter() - start, 2)
        return {
            "ok": False,
            "elapsed_sec": elapsed,
            "provider": settings.get("provider"),
            "model_name": settings.get("model_name"),
            "error": str(exc),
        }

    elapsed = round(time.perf_counter() - start, 2)
    return {
        "ok": True,
        "elapsed_sec": elapsed,
        "provider": settings.get("provider"),
        "model_name": settings.get("model_name"),
        "response": result,
    }


# Mount frontend tĩnh SAU toàn bộ route /api/... để không chặn API
app.mount("/", StaticFiles(directory=config.FRONTEND_DIR, html=True), name="frontend")
