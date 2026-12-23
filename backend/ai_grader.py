"""Module chấm điểm AI cho kỹ năng Viết (Writing) và Nói (Speaking) chuẩn VSTEP."""
from decimal import Decimal
import json
import re
from typing import Any

from backend.grader import count_words, round_half_step
from backend.llm_client import generate_json_response

SPEAKING_MEASUREMENT_NOTE = (
    "Đánh giá dựa trên bản chép lời tự động (faster-whisper), khoảng lặng giữa các từ "
    "và xác suất nhận diện; chưa đo trực tiếp phát âm âm vị và ngữ điệu gốc."
)

WRITING_SYSTEM_PROMPT = (
    "Bạn là giám khảo VSTEP chấm kỹ năng Viết (thang 10, bước 0.5). "
    "Chấm đúng 4 tiêu chí: task_fulfilment, organization, vocabulary, grammar.\n"
    "Only report clear objective errors (spelling, subject-verb agreement, tense, articles, "
    "prepositions, word form, or broken sentence structure). If a sentence is grammatically "
    "acceptable, do not report it. Return [] if there are no objective errors.\n"
    "Chấm `grammar` nhất quán với mật độ và mức độ ảnh hưởng của các lỗi thật. "
    "`improvement_tips` phải bám sát bài làm thực tế (phát triển ý, liên kết đoạn, "
    "nâng cấp collocation/cấu trúc câu), tránh viết chung chung.\n"
    "Chỉ trả về đúng MỘT đối tượng JSON cô đọng theo mẫu sau (không thêm văn bản ngoài JSON):\n"
    "{\n"
    '  "criteria_scores": {\n'
    '    "task_fulfilment": 6.5,\n'
    '    "organization": 6.0,\n'
    '    "vocabulary": 6.0,\n'
    '    "grammar": 5.5\n'
    "  },\n"
    '  "overall_score": 6.0,\n'
    '  "errors": [\n'
    '    {"original": "...", "correction": "...", "reason_vi": "giải thích ngắn bằng tiếng Việt"}\n'
    "  ],\n"
    '  "improvement_tips": ["Gợi ý cụ thể 1 bằng tiếng Việt.", "Gợi ý cụ thể 2 bằng tiếng Việt."]\n'
    "}\n"
    "Giới hạn tối đa 5 lỗi trong `errors` và tối đa 2 câu ngắn trong `improvement_tips`."
)

SPEAKING_SYSTEM_PROMPT = (
    "Bạn là giám khảo VSTEP chấm kỹ năng Nói (thang 10, bước 0.5) dựa trên bản chép lời tự động "
    "và chỉ số độ trôi chảy định lượng. "
    "Chỉ chấm 3 tiêu chí đánh giá được qua văn bản: topic_development, vocabulary, grammar. "
    "Nhận xét độ trôi chảy dựa trên wpm, long_pause_count và pause_ratio. "
    "Lưu ý quan trọng: `low_confidence_words` chỉ là CHỈ BÁO GIÁN TIẾP (có thể do phát âm mờ hoặc do nhiễu micro), "
    "chỉ dùng để nhắc người học kiểm tra lại cách đọc, TUYỆT ĐỐI KHÔNG quy kết tuyệt đối thành điểm phát âm âm vị. "
    "Chỉ trả về đúng MỘT đối tượng JSON cô đọng theo mẫu sau:\n"
    "{\n"
    '  "criteria_scores": {\n'
    '    "topic_development": 6.5,\n'
    '    "vocabulary": 6.0,\n'
    '    "grammar": 5.5\n'
    "  },\n"
    '  "overall_score": 6.0,\n'
    '  "fluency_comment_vi": "Nhận xét ngắn gọn bằng tiếng Việt về tốc độ nói và khoảng lặng.",\n'
    '  "errors": [\n'
    '    {"original": "...", "correction": "...", "reason_vi": "giải thích ngắn bằng tiếng Việt"}\n'
    "  ],\n"
    '  "improvement_tips": ["Gợi ý ngắn 1 bằng tiếng Việt.", "Gợi ý ngắn 2 bằng tiếng Việt."]\n'
    "}\n"
    "Giới hạn tối đa 5 lỗi diễn đạt/ngữ pháp trong `errors` và tối đa 2 câu ngắn trong `improvement_tips`."
)


def _clamp_score(val: Any) -> float:
    try:
        num = float(val)
    except (TypeError, ValueError):
        return 0.0
    num = max(0.0, min(10.0, num))
    return round_half_step(num)


def _normalize_errors(raw_errors: Any, limit: int = 5) -> list[dict[str, str]]:
    if not isinstance(raw_errors, list):
        return []
    result: list[dict[str, str]] = []
    for item in raw_errors[:limit]:
        if not isinstance(item, dict):
            continue
        result.append(
            {
                "original": str(item.get("original", "")).strip(),
                "correction": str(item.get("correction", "")).strip(),
                "reason_vi": str(item.get("reason_vi", "")).strip(),
            }
        )
    return result


def _normalize_tips(raw_tips: Any, limit: int = 2) -> list[str]:
    if not isinstance(raw_tips, list):
        return []
    return [str(t).strip() for t in raw_tips[:limit] if str(t).strip()]


def _empty_writing_task_feedback(word_count: int) -> dict[str, Any]:
    return {
        "criteria_scores": {
            "task_fulfilment": 0.0,
            "organization": 0.0,
            "vocabulary": 0.0,
            "grammar": 0.0,
        },
        "overall_score": 0.0,
        "errors": [],
        "improvement_tips": [
            f"Bài viết chỉ có {word_count} từ (chưa đủ 10 từ) nên được chấm 0.0 tự động."
        ],
        "skipped_llm": True,
    }


_FALSE_POSITIVE_REASON_PHRASES = (
    "không có lỗi",
    "đã chính xác",
    "lỗi này không tồn tại",
    "no error",
)

_EQUIVALENT_SYNONYM_PAIRS = (
    ("moreover", "additionally"),
    ("for instance", "for example"),
    ("risen", "increased"),
    ("particularly", "especially"),
    ("shift", "trend"),
    ("several", "multiple"),
    ("learn how to", "learn to"),
)


def _collapse_norm(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip().lower())


def _is_synonym_only_diff(original: str, suggestion: str) -> bool:
    orig_norm = _collapse_norm(original)
    sugg_norm = _collapse_norm(suggestion)
    for a, b in _EQUIVALENT_SYNONYM_PAIRS:
        if re.sub(rf"\b{re.escape(a)}\b", b, orig_norm, count=1) == sugg_norm:
            return True
        if re.sub(rf"\b{re.escape(b)}\b", a, orig_norm, count=1) == sugg_norm:
            return True
    return False


def _filter_false_positive_errors(errors: list[dict[str, str]]) -> list[dict[str, str]]:
    """Loại bỏ các mục bắt lỗi sai rõ ràng sau khi parse JSON kết quả Writing."""
    filtered: list[dict[str, str]] = []
    for item in errors or []:
        if not isinstance(item, dict):
            continue
        original = str(item.get("original", "") or "")
        suggestion = str(item.get("correction") or item.get("suggestion") or "")
        reason = str(item.get("reason_vi") or item.get("reason") or "")

        if original.strip().lower() == suggestion.strip().lower():
            continue
        reason_lower = reason.lower()
        if any(phrase in reason_lower for phrase in _FALSE_POSITIVE_REASON_PHRASES):
            continue
        if _is_synonym_only_diff(original, suggestion):
            continue
        filtered.append(item)
    return filtered


def _normalize_writing_task_result(raw: dict[str, Any]) -> dict[str, Any]:
    cs = raw.get("criteria_scores") if isinstance(raw.get("criteria_scores"), dict) else {}
    scores = {
        "task_fulfilment": _clamp_score(cs.get("task_fulfilment")),
        "organization": _clamp_score(cs.get("organization")),
        "vocabulary": _clamp_score(cs.get("vocabulary")),
        "grammar": _clamp_score(cs.get("grammar")),
    }
    avg = (
        Decimal(str(scores["task_fulfilment"]))
        + Decimal(str(scores["organization"]))
        + Decimal(str(scores["vocabulary"]))
        + Decimal(str(scores["grammar"]))
    ) / Decimal("4")
    overall = round_half_step(avg)
    cleaned_errors = _filter_false_positive_errors(_normalize_errors(raw.get("errors"), limit=5))
    return {
        "criteria_scores": scores,
        "overall_score": overall,
        "errors": cleaned_errors,
        "improvement_tips": _normalize_tips(raw.get("improvement_tips"), limit=2),
        "skipped_llm": False,
    }


async def grade_writing_task(
    settings: dict[str, Any],
    task_label: str,
    prompt_text: str,
    min_words: int,
    essay_text: str,
) -> dict[str, Any]:
    """Chấm riêng 1 bài viết (Task 1 hoặc Task 2); bỏ trống (< 10 từ) chấm thẳng 0.0."""
    wc = count_words(essay_text)
    if wc < 10:
        return _empty_writing_task_feedback(wc)

    user_prompt = (
        f"Bài thi: VSTEP Writing {task_label}\n"
        f"Yêu cầu số từ tối thiểu: {min_words}\n"
        f"Số từ thực tế: {wc}\n"
        f"Đề bài: {prompt_text}\n\n"
        f"Bài làm của thí sinh:\n{essay_text}"
    )
    raw = await generate_json_response(
        settings=settings,
        prompt=user_prompt,
        system_prompt=WRITING_SYSTEM_PROMPT,
        temperature=0.2,
        max_tokens=700,
    )
    return _normalize_writing_task_result(raw)


async def grade_writing_submission(
    settings: dict[str, Any],
    exam_data: dict[str, Any],
    writing_record: dict[str, Any],
) -> dict[str, Any]:
    """Chấm cả Task 1 và Task 2 rồi tính điểm tổng theo trọng số 1/3 và 2/3 (làm tròn 0.5)."""
    writing_spec = exam_data.get("writing") or {}
    t1_spec = writing_spec.get("task1") or {}
    t2_spec = writing_spec.get("task2") or {}

    t1_rec = writing_record.get("task1") or {}
    t2_rec = writing_record.get("task2") or {}

    t1_fb = await grade_writing_task(
        settings=settings,
        task_label="Task 1",
        prompt_text=str(t1_spec.get("prompt", "")),
        min_words=int(t1_spec.get("min_words", 120)),
        essay_text=str(t1_rec.get("text", "")),
    )
    t2_fb = await grade_writing_task(
        settings=settings,
        task_label="Task 2",
        prompt_text=str(t2_spec.get("prompt", "")),
        min_words=int(t2_spec.get("min_words", 250)),
        essay_text=str(t2_rec.get("text", "")),
    )

    overall_weighted = round_half_step(
        (Decimal(str(t1_fb["overall_score"])) + Decimal("2") * Decimal(str(t2_fb["overall_score"])))
        / Decimal("3")
    )

    return {
        "overall_score": overall_weighted,
        "formula_note": "Điểm tổng Writing = Task 1 * (1/3) + Task 2 * (2/3), làm tròn 0.5 bằng ROUND_HALF_UP.",
        "task1": t1_fb,
        "task2": t2_fb,
    }


async def grade_speaking_submission(
    settings: dict[str, Any],
    exam_data: dict[str, Any],
    transcripts: dict[str, str],
    speech_metrics: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Chấm tổng hợp kỹ năng Nói từ bản chép lời STT và các chỉ số độ trôi chảy."""
    has_any_text = any((t or "").strip() for t in (transcripts or {}).values())
    if not has_any_text:
        return {
            "criteria_scores": {
                "topic_development": 0.0,
                "vocabulary": 0.0,
                "grammar": 0.0,
            },
            "overall_score": 0.0,
            "fluency_comment_vi": (
                "Không phát hiện lời nói tiếng Anh rõ ràng trong các tệp ghi âm đã nộp "
                "(bản chép lời rỗng). Vui lòng kiểm tra micro hoặc tệp âm thanh."
            ),
            "errors": [],
            "improvement_tips": [
                "Kiểm tra lại chất lượng micro hoặc đảm bảo tệp ghi âm có giọng nói rõ ràng."
            ],
            "measurement_note": SPEAKING_MEASUREMENT_NOTE,
            "skipped_llm": True,
        }

    speaking_spec = exam_data.get("speaking") or {}
    payload_sections: list[dict[str, Any]] = []
    for part_name in ("part1", "part2", "part3"):
        text = (transcripts or {}).get(part_name, "")
        metrics = (speech_metrics or {}).get(part_name)
        if not text and not metrics:
            continue
        payload_sections.append(
            {
                "part": part_name,
                "prompt": speaking_spec.get(part_name, {}),
                "transcript": text,
                "metrics": metrics or {},
            }
        )

    user_prompt = (
        "Hãy chấm tổng hợp bài thi VSTEP Speaking dựa trên dữ liệu JSON sau:\n"
        + json.dumps(payload_sections, ensure_ascii=False, indent=2)
    )

    raw = await generate_json_response(
        settings=settings,
        prompt=user_prompt,
        system_prompt=SPEAKING_SYSTEM_PROMPT,
        temperature=0.2,
        max_tokens=700,
    )

    cs = raw.get("criteria_scores") if isinstance(raw.get("criteria_scores"), dict) else {}
    scores = {
        "topic_development": _clamp_score(cs.get("topic_development")),
        "vocabulary": _clamp_score(cs.get("vocabulary")),
        "grammar": _clamp_score(cs.get("grammar")),
    }
    avg = (
        Decimal(str(scores["topic_development"]))
        + Decimal(str(scores["vocabulary"]))
        + Decimal(str(scores["grammar"]))
    ) / Decimal("3")
    overall = round_half_step(avg)

    return {
        "criteria_scores": scores,
        "overall_score": overall,
        "fluency_comment_vi": str(raw.get("fluency_comment_vi", "")).strip(),
        "errors": _normalize_errors(raw.get("errors"), limit=5),
        "improvement_tips": _normalize_tips(raw.get("improvement_tips"), limit=2),
        "measurement_note": SPEAKING_MEASUREMENT_NOTE,
        "skipped_llm": False,
    }
