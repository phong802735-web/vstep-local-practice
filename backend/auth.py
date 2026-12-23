"""Quản lý phiên học viên (chờ duyệt tay), phiên Admin, cookie bảo mật và giới hạn tần suất IP."""
import asyncio
from collections import defaultdict, deque
from datetime import datetime
import hashlib
import hmac
import json
from pathlib import Path
import re
import secrets
import time
from typing import Any

from fastapi import Request

from backend import config
from backend.config import SESSIONS_FILE
from backend.grader import atomic_write_json

SESSION_COOKIE_NAME = "vstep_session"
ADMIN_COOKIE_NAME = "vstep_admin"
ACTIVE_WINDOW_SEC = 20 * 60       # 20 phút
ADMIN_SESSION_TTL_SEC = 12 * 3600  # 12 giờ
RATE_LIMIT_MAX_REQUESTS = 5
RATE_LIMIT_WINDOW_SEC = 10 * 60   # 10 phút

_WHITESPACE_RE = re.compile(r"\s+")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _today_str() -> str:
    return datetime.now().strftime("%Y-%m-%d")


def _parse_iso(ts: str | None) -> float:
    if not ts:
        return 0.0
    try:
        dt = datetime.fromisoformat(ts)
        return dt.timestamp()
    except ValueError:
        return 0.0


def normalize_full_name(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", (value or "").strip())


def normalize_student_id(value: str) -> str:
    return _WHITESPACE_RE.sub(" ", (value or "").strip()).upper()


def hash_token(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def verify_admin_password(candidate: str, expected: str) -> bool:
    if not candidate or not expected:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), expected.encode("utf-8"))


def is_secure_request(request: Request) -> bool:
    if request.url.scheme == "https":
        return True
    forwarded_proto = request.headers.get("x-forwarded-proto", "")
    first_proto = forwarded_proto.split(",")[0].strip().lower()
    return first_proto == "https"


def get_client_ip(request: Request) -> str:
    if config.TRUST_PROXY:
        cf_ip = request.headers.get("cf-connecting-ip", "").strip()
        if cf_ip:
            return cf_ip
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            first_ip = forwarded.split(",")[0].strip()
            if first_ip:
                return first_ip
    if request.client and request.client.host:
        return request.client.host
    return "unknown"


class IPRateLimiter:
    """Giới hạn tần suất theo IP dạng cửa sổ trượt (sliding window) trong bộ nhớ."""

    def __init__(self, max_requests: int = RATE_LIMIT_MAX_REQUESTS, window_sec: int = RATE_LIMIT_WINDOW_SEC) -> None:
        self.max_requests = max_requests
        self.window_sec = window_sec
        self._hits: dict[str, deque[float]] = defaultdict(deque)

    def _prune_stale_keys(self, cutoff: float) -> None:
        stale_ips = []
        for key, dq in self._hits.items():
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if not dq:
                stale_ips.append(key)
        for key in stale_ips:
            self._hits.pop(key, None)

    def check_and_record(self, ip: str) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - self.window_sec
        self._prune_stale_keys(cutoff)
        bucket = self._hits[ip]
        if len(bucket) >= self.max_requests:
            retry_after = max(1, int(self.window_sec - (now - bucket[0])))
            return False, retry_after
        bucket.append(now)
        return True, 0


class PendingLimitError(Exception):
    """Vượt quá trần yêu cầu đang chờ duyệt."""


class ActiveLimitError(Exception):
    """Phòng thi đã đạt số người hoạt động đồng thời tối đa."""


class SessionNotFoundError(Exception):
    """Không tìm thấy mã phiên."""


def _sanitize_session_for_admin(sess: dict[str, Any], is_duplicate: bool | None = None) -> dict[str, Any]:
    """Loại bỏ tuyệt đối token_hash trước khi trả về cho Admin."""
    return {
        "session_id": sess.get("session_id", ""),
        "full_name": sess.get("full_name", ""),
        "student_id": sess.get("student_id", ""),
        "verification_code": sess.get("verification_code", ""),
        "duplicate_student_id": bool(sess.get("duplicate_student_id", False) if is_duplicate is None else is_duplicate),
        "status": sess.get("status", "pending"),
        "created_at": sess.get("created_at", ""),
        "last_active_at": sess.get("last_active_at", ""),
        "daily_usage": dict(sess.get("daily_usage") or {"date": _today_str(), "writing": 0, "speaking": 0}),
    }


def _normalize_daily_usage(sess: dict[str, Any]) -> dict[str, Any]:
    today = _today_str()
    usage = sess.get("daily_usage")
    if not isinstance(usage, dict) or usage.get("date") != today:
        usage = {"date": today, "writing": 0, "speaking": 0}
        sess["daily_usage"] = usage
    return usage


class SessionManager:
    """Lưu trữ phiên học viên và hash phiên Admin an toàn trong data/sessions.json."""

    def __init__(self, sessions_file: Path = SESSIONS_FILE) -> None:
        self.sessions_file = sessions_file
        self._lock = asyncio.Lock()

    def _load_unlocked(self) -> dict[str, Any]:
        if not self.sessions_file.exists():
            return {"sessions": {}, "admin_tokens": {}}
        try:
            raw = json.loads(self.sessions_file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                return {"sessions": {}, "admin_tokens": {}}
            raw.setdefault("sessions", {})
            raw.setdefault("admin_tokens", {})
            return raw
        except (OSError, json.JSONDecodeError):
            return {"sessions": {}, "admin_tokens": {}}

    def _save_unlocked(self, data: dict[str, Any]) -> None:
        atomic_write_json(self.sessions_file, data)

    def _prune_expired_admins_unlocked(self, data: dict[str, Any]) -> bool:
        now = time.time()
        admin_tokens = data.get("admin_tokens") or {}
        expired = [k for k, v in admin_tokens.items() if float((v or {}).get("expires_at", 0.0)) <= now]
        for k in expired:
            admin_tokens.pop(k, None)
        return bool(expired)

    def _count_active_approved_unlocked(
        self,
        data: dict[str, Any],
        exclude_session_id: str | None = None,
    ) -> int:
        cutoff = time.time() - ACTIVE_WINDOW_SEC
        count = 0
        for sid, sess in (data.get("sessions") or {}).items():
            if exclude_session_id and sid == exclude_session_id:
                continue
            if sess.get("status") != "approved":
                continue
            if _parse_iso(sess.get("last_active_at")) >= cutoff:
                count += 1
        return count

    async def create_student_request(
        self,
        full_name: str,
        student_id: str,
        max_pending: int,
    ) -> tuple[dict[str, Any], str]:
        clean_name = normalize_full_name(full_name)
        clean_sid = normalize_student_id(student_id)

        async with self._lock:
            data = self._load_unlocked()
            sessions = data["sessions"]

            pending_count = sum(1 for s in sessions.values() if s.get("status") == "pending")
            if pending_count >= max_pending:
                raise PendingLimitError(
                    f"Hiện đã có {pending_count}/{max_pending} yêu cầu chờ duyệt. Vui lòng thử lại sau."
                )

            duplicate_found = any(
                s.get("status") in ("pending", "approved") and s.get("student_id") == clean_sid
                for s in sessions.values()
            )

            session_id = secrets.token_hex(4)
            while session_id in sessions:
                session_id = secrets.token_hex(4)

            verification_code = str(secrets.randbelow(9000) + 1000)
            raw_token = secrets.token_urlsafe(32)
            now_str = _now_iso()

            sess_record: dict[str, Any] = {
                "session_id": session_id,
                "full_name": clean_name,
                "student_id": clean_sid,
                "verification_code": verification_code,
                "token_hash": hash_token(raw_token),
                "duplicate_student_id": duplicate_found,
                "status": "pending",
                "created_at": now_str,
                "last_active_at": now_str,
                "daily_usage": {"date": _today_str(), "writing": 0, "speaking": 0},
            }
            sessions[session_id] = sess_record
            self._save_unlocked(data)
            return _sanitize_session_for_admin(sess_record), raw_token

    async def get_session_by_token(self, raw_token: str | None) -> dict[str, Any] | None:
        if not raw_token:
            return None
        token_digest = hash_token(raw_token)
        async with self._lock:
            data = self._load_unlocked()
            for sess in (data.get("sessions") or {}).values():
                stored_hash = str(sess.get("token_hash", ""))
                if stored_hash and hmac.compare_digest(stored_hash, token_digest):
                    return _sanitize_session_for_admin(sess)
            return None

    async def touch_active(self, session_id: str) -> None:
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess or sess.get("status") != "approved":
                return
            sess["last_active_at"] = _now_iso()
            self._save_unlocked(data)

    async def count_active_approved(self, exclude_session_id: str | None = None) -> int:
        async with self._lock:
            data = self._load_unlocked()
            return self._count_active_approved_unlocked(data, exclude_session_id=exclude_session_id)

    async def approve_session(self, session_id: str, max_active_users: int) -> dict[str, Any]:
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess:
                raise SessionNotFoundError(session_id)

            active_other = self._count_active_approved_unlocked(data, exclude_session_id=session_id)
            if sess.get("status") != "approved" and active_other >= max_active_users:
                raise ActiveLimitError(
                    f"Phòng thi đã đạt tối đa {max_active_users} học viên hoạt động đồng thời."
                )

            sess["status"] = "approved"
            sess["last_active_at"] = _now_iso()
            self._save_unlocked(data)
            return _sanitize_session_for_admin(sess)

    async def reject_session(self, session_id: str) -> dict[str, Any]:
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess:
                raise SessionNotFoundError(session_id)
            sess["status"] = "rejected"
            self._save_unlocked(data)
            return _sanitize_session_for_admin(sess)

    async def revoke_session(self, session_id: str) -> dict[str, Any]:
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess:
                raise SessionNotFoundError(session_id)
            sess["status"] = "revoked"
            self._save_unlocked(data)
            return _sanitize_session_for_admin(sess)

    async def consume_daily_quota(self, session_id: str, skill: str, daily_limit: int) -> tuple[bool, int]:
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess:
                return False, 0
            usage = _normalize_daily_usage(sess)
            used = int(usage.get(skill, 0))
            if used >= daily_limit:
                return False, 0
            usage[skill] = used + 1
            self._save_unlocked(data)
            return True, max(0, daily_limit - usage[skill])

    async def refund_daily_quota(self, session_id: str, skill: str) -> None:
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess:
                return
            usage = _normalize_daily_usage(sess)
            used = int(usage.get(skill, 0))
            if used > 0:
                usage[skill] = used - 1
                self._save_unlocked(data)

    async def reset_daily_quota(self, session_id: str) -> dict[str, Any]:
        """Đặt lại toàn bộ lượt chấm AI hôm nay của một phiên về 0 và ghi nguyên tử."""
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess:
                raise SessionNotFoundError(session_id)
            sess["daily_usage"] = {"date": _today_str(), "writing": 0, "speaking": 0}
            self._save_unlocked(data)
            return _sanitize_session_for_admin(sess)

    async def get_remaining_quota(self, session_id: str, writing_limit: int, speaking_limit: int) -> dict[str, int]:
        async with self._lock:
            data = self._load_unlocked()
            sess = (data.get("sessions") or {}).get(session_id)
            if not sess:
                return {"writing": 0, "speaking": 0}
            today = _today_str()
            usage = sess.get("daily_usage") if isinstance(sess.get("daily_usage"), dict) else {}
            if usage.get("date") != today:
                return {"writing": writing_limit, "speaking": speaking_limit}
            return {
                "writing": max(0, writing_limit - int(usage.get("writing", 0))),
                "speaking": max(0, speaking_limit - int(usage.get("speaking", 0))),
            }

    async def list_sessions_grouped(self) -> dict[str, Any]:
        async with self._lock:
            data = self._load_unlocked()
            sessions = list((data.get("sessions") or {}).values())
            cutoff = time.time() - ACTIVE_WINDOW_SEC

            # Đếm số phiên pending/approved theo student_id để luôn cảnh báo trùng chính xác
            sid_counts: dict[str, int] = defaultdict(int)
            for s in sessions:
                if s.get("status") in ("pending", "approved"):
                    sid_counts[s.get("student_id", "")] += 1

            pending: list[dict[str, Any]] = []
            approved: list[dict[str, Any]] = []
            inactive: list[dict[str, Any]] = []

            for s in sorted(sessions, key=lambda x: x.get("created_at", ""), reverse=True):
                st = s.get("status")
                is_dup = bool(s.get("duplicate_student_id")) or (
                    st in ("pending", "approved") and sid_counts.get(s.get("student_id", ""), 0) > 1
                )
                clean = _sanitize_session_for_admin(s, is_duplicate=is_dup)
                if st == "pending":
                    pending.append(clean)
                elif st == "approved":
                    clean["is_active_recently"] = _parse_iso(s.get("last_active_at")) >= cutoff
                    approved.append(clean)
                else:
                    inactive.append(clean)

            active_count = self._count_active_approved_unlocked(data)
            return {
                "active_users_count": active_count,
                "pending": pending,
                "approved": approved,
                "inactive": inactive,
            }

    async def create_admin_session(self) -> str:
        raw_token = secrets.token_urlsafe(32)
        now = time.time()
        async with self._lock:
            data = self._load_unlocked()
            self._prune_expired_admins_unlocked(data)
            data["admin_tokens"][hash_token(raw_token)] = {
                "created_at": now,
                "expires_at": now + ADMIN_SESSION_TTL_SEC,
            }
            self._save_unlocked(data)
        return raw_token

    async def is_valid_admin_token(self, raw_token: str | None) -> bool:
        if not raw_token:
            return False
        digest = hash_token(raw_token)
        async with self._lock:
            data = self._load_unlocked()
            changed = self._prune_expired_admins_unlocked(data)
            entry = (data.get("admin_tokens") or {}).get(digest)
            valid = bool(entry and float(entry.get("expires_at", 0.0)) > time.time())
            if changed:
                self._save_unlocked(data)
            return valid

    async def revoke_admin_token(self, raw_token: str | None) -> None:
        if not raw_token:
            return
        digest = hash_token(raw_token)
        async with self._lock:
            data = self._load_unlocked()
            if digest in (data.get("admin_tokens") or {}):
                data["admin_tokens"].pop(digest, None)
                self._save_unlocked(data)
