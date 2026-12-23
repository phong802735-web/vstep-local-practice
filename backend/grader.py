"""Chấm điểm tự động khách quan (Listening & Reading) và đóng gói bài nộp VSTEP."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
import json
import os
from pathlib import Path
from typing import Any
from uuid import uuid4

SCORE_CONVERSION_NOTE = (
    "Quy đổi tuyến tính tham khảo sang thang 10, làm tròn đến 0.5 bằng ROUND_HALF_UP."
)


def atomic_write_json(target_path: Path, data: dict[str, Any]) -> None:
    """Ghi JSON nguyên tử (ghi ra tệp .tmp cùng thư mục rồi os.replace) để tránh hỏng dữ liệu."""
    target_path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = target_path.with_name(f".{target_path.name}.{uuid4().hex[:8]}.tmp")
    content = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        tmp_path.write_text(content, encoding="utf-8")
        os.replace(tmp_path, target_path)
    finally:
        if tmp_path.exists():
            try:
                tmp_path.unlink()
            except OSError:
                pass


def generate_submission_id() -> str:
    """Sinh mã bài nộp dạng YYYYMMDD_HHMMSS_<short_id>."""
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    short_id = uuid4().hex[:6]
    return f"{timestamp}_{short_id}"


def round_half_step(value: float | Decimal) -> float:
    """Làm tròn số thực về bội số 0.5 gần nhất bằng Decimal ROUND_HALF_UP (tránh banker's rounding)."""
    dec = Decimal(str(value))
    doubled = (dec * Decimal("2")).quantize(Decimal("1"), rounding=ROUND_HALF_UP)
    return float(doubled / Decimal("2"))


def convert_to_scale_10(correct: int, total: int) -> float:
    """Quy đổi tuyến tính tham khảo từ số câu đúng sang thang 10, làm tròn 0.5 bằng ROUND_HALF_UP."""
    if total <= 0:
        return 0.0
    raw = (Decimal(correct) / Decimal(total)) * Decimal("10")
    return round_half_step(raw)


def count_words(text: str) -> int:
    """Đếm số từ đơn giản theo khoảng trắng."""
    if not text or not text.strip():
        return 0
    return len(text.split())


def _normalize_choice(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip().upper()


def grade_listening(
    exam_data: dict[str, Any],
    answers: dict[str, str],
) -> dict[str, Any]:
    """Chấm điểm tự động kỹ năng Nghe dựa trên đáp án gốc trong đề thi."""
    listening_section = exam_data.get("listening") or {}
    parts = listening_section.get("parts") or []

    details: list[dict[str, Any]] = []
    correct_count = 0
    total_count = 0

    for part in parts:
        part_label = part.get("title") or f"Part {part.get('part_number', '')}".strip()
        for q in part.get("questions") or []:
            qid = str(q.get("id", "")).strip()
            if not qid:
                continue
            total_count += 1
            correct_answer = _normalize_choice(q.get("answer"))
            selected_answer = _normalize_choice(answers.get(qid))
            is_correct = bool(selected_answer) and selected_answer == correct_answer
            if is_correct:
                correct_count += 1

            details.append(
                {
                    "id": qid,
                    "section": part_label,
                    "question": q.get("question", ""),
                    "options": q.get("options", {}),
                    "selected_answer": selected_answer or None,
                    "correct_answer": correct_answer,
                    "is_correct": is_correct,
                    "explanation": q.get("explanation", ""),
                }
            )

    return {
        "correct": correct_count,
        "total": total_count,
        "score_10": convert_to_scale_10(correct_count, total_count),
        "score_note": SCORE_CONVERSION_NOTE,
        "answers": {str(k): _normalize_choice(v) for k, v in (answers or {}).items()},
        "details": details,
    }


def grade_reading(
    exam_data: dict[str, Any],
    answers: dict[str, str],
) -> dict[str, Any]:
    """Chấm điểm tự động kỹ năng Đọc dựa trên đáp án gốc trong đề thi."""
    reading_section = exam_data.get("reading") or {}
    passages = reading_section.get("passages") or []

    details: list[dict[str, Any]] = []
    correct_count = 0
    total_count = 0

    for passage in passages:
        passage_label = passage.get("title") or passage.get("id") or "Passage"
        for q in passage.get("questions") or []:
            qid = str(q.get("id", "")).strip()
            if not qid:
                continue
            total_count += 1
            correct_answer = _normalize_choice(q.get("answer"))
            selected_answer = _normalize_choice(answers.get(qid))
            is_correct = bool(selected_answer) and selected_answer == correct_answer
            if is_correct:
                correct_count += 1

            details.append(
                {
                    "id": qid,
                    "section": passage_label,
                    "question": q.get("question", ""),
                    "options": q.get("options", {}),
                    "selected_answer": selected_answer or None,
                    "correct_answer": correct_answer,
                    "is_correct": is_correct,
                    "explanation": q.get("explanation", ""),
                }
            )

    return {
        "correct": correct_count,
        "total": total_count,
        "score_10": convert_to_scale_10(correct_count, total_count),
        "score_note": SCORE_CONVERSION_NOTE,
        "answers": {str(k): _normalize_choice(v) for k, v in (answers or {}).items()},
        "details": details,
    }


def build_submission_record(
    exam_data: dict[str, Any],
    exam_id: str,
    mode: str,
    listening_answers: dict[str, str],
    reading_answers: dict[str, str],
    writing_answers: dict[str, str],
    owner_session_id: str | None = None,
    owner_name: str | None = None,
) -> dict[str, Any]:
    """Tạo đối tượng submission.json đầy đủ, hỗ trợ chấm AI bất đồng bộ và cách ly theo phiên."""
    submission_id = generate_submission_id()
    metadata = exam_data.get("metadata") or {}
    writing_spec = exam_data.get("writing") or {}
    task1_spec = writing_spec.get("task1") or {}
    task2_spec = writing_spec.get("task2") or {}

    listening_included = mode in ("full", "listening")
    reading_included = mode in ("full", "reading")
    writing_included = mode in ("full", "writing")
    speaking_included = mode in ("full", "speaking")

    listening_result = grade_listening(exam_data, listening_answers)
    listening_result["included"] = listening_included

    reading_result = grade_reading(exam_data, reading_answers)
    reading_result["included"] = reading_included

    task1_text = str((writing_answers or {}).get("task1", "") or "")
    task2_text = str((writing_answers or {}).get("task2", "") or "")
    has_writing_content = bool(task1_text.strip() or task2_text.strip())

    writing_record = {
        "included": writing_included or has_writing_content,
        "status": "pending_ai_grading" if (writing_included or has_writing_content) else "not_attempted",
        "task1": {
            "text": task1_text,
            "word_count": count_words(task1_text),
            "min_words": int(task1_spec.get("min_words", 120)),
            "weight": float(task1_spec.get("weight", 0.333)),
        },
        "task2": {
            "text": task2_text,
            "word_count": count_words(task2_text),
            "min_words": int(task2_spec.get("min_words", 250)),
            "weight": float(task2_spec.get("weight", 0.667)),
        },
        "ai_feedback": None,
        "error_message": None,
        "grading_duration_sec": None,
        "queue_position": None,
    }

    speaking_record = {
        "included": speaking_included,
        "status": "pending_ai_grading" if speaking_included else "not_attempted",
        "audio_files": {
            "part1": None,
            "part2": None,
            "part3": None,
        },
        "transcripts": {},
        "speech_metrics": {},
        "ai_feedback": None,
        "error_message": None,
        "grading_duration_sec": None,
        "queue_position": None,
    }

    record: dict[str, Any] = {
        "submission_id": submission_id,
        "exam_id": exam_id,
        "exam_title": metadata.get("title", exam_id),
        "mode": mode,
        "submitted_at": datetime.now().isoformat(timespec="seconds"),
        "listening": listening_result,
        "reading": reading_result,
        "writing": writing_record,
        "speaking": speaking_record,
    }
    if owner_session_id is not None:
        record["owner_session_id"] = owner_session_id
    if owner_name is not None:
        record["owner_name"] = owner_name
    return record
