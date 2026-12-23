"""Trình kiểm tra lược đồ JSON đề thi VSTEP 4 kỹ năng."""
import re
from typing import Any

SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]+$")
VALID_OPTIONS = {"A", "B", "C", "D"}


def _validate_questions(questions: Any, context: str, errors: list[str]) -> None:
    if not isinstance(questions, list) or len(questions) == 0:
        errors.append(f"{context}: phải là mảng câu hỏi không rỗng.")
        return
    seen_ids: set[str] = set()
    for idx, q in enumerate(questions, start=1):
        qctx = f"{context}.questions[{idx}]"
        if not isinstance(q, dict):
            errors.append(f"{qctx}: phải là đối tượng JSON.")
            continue
        qid = str(q.get("id", "")).strip()
        if not qid:
            errors.append(f"{qctx}: thiếu id.")
        elif qid in seen_ids:
            errors.append(f"{qctx}: trùng id '{qid}'.")
        seen_ids.add(qid)

        if not str(q.get("question", "")).strip():
            errors.append(f"{qctx} ({qid}): thiếu nội dung câu hỏi.")

        opts = q.get("options")
        if not isinstance(opts, dict) or not VALID_OPTIONS.issubset(set(opts.keys())):
            errors.append(f"{qctx} ({qid}): options phải có đủ 4 khóa A, B, C, D.")

        ans = str(q.get("answer", "")).strip().upper()
        if ans not in VALID_OPTIONS:
            errors.append(f"{qctx} ({qid}): answer phải là A, B, C hoặc D.")


def validate_exam_data(data: Any) -> list[str]:
    """Trả về danh sách thông báo lỗi (rỗng nếu đề thi hợp lệ)."""
    errors: list[str] = []
    if not isinstance(data, dict):
        return ["Nội dung đề thi phải là một đối tượng JSON."]

    # metadata
    meta = data.get("metadata")
    if not isinstance(meta, dict):
        errors.append("Thiếu trường metadata hợp lệ.")
    else:
        exam_id = str(meta.get("id", "")).strip()
        if not exam_id or not SAFE_ID_RE.match(exam_id):
            errors.append("metadata.id bắt buộc và chỉ chứa ký tự chữ/số/'-'/'_'.")
        if not str(meta.get("title", "")).strip():
            errors.append("metadata.title không được để trống.")

    # listening
    listening = data.get("listening")
    if not isinstance(listening, dict):
        errors.append("Thiếu phần listening.")
    else:
        parts = listening.get("parts")
        if not isinstance(parts, list) or len(parts) < 1:
            errors.append("listening.parts phải là mảng không rỗng (chuẩn 3 phần).")
        else:
            for idx, part in enumerate(parts, start=1):
                if not isinstance(part, dict):
                    errors.append(f"listening.parts[{idx}]: phải là đối tượng JSON.")
                    continue
                _validate_questions(part.get("questions"), f"listening.parts[{idx}]", errors)

    # reading
    reading = data.get("reading")
    if not isinstance(reading, dict):
        errors.append("Thiếu phần reading.")
    else:
        passages = reading.get("passages")
        if not isinstance(passages, list) or len(passages) < 1:
            errors.append("reading.passages phải là mảng không rỗng (chuẩn 4 bài đọc).")
        else:
            for idx, p in enumerate(passages, start=1):
                pctx = f"reading.passages[{idx}]"
                if not isinstance(p, dict):
                    errors.append(f"{pctx}: phải là đối tượng JSON.")
                    continue
                if not str(p.get("content", "")).strip():
                    errors.append(f"{pctx}: thiếu content.")
                _validate_questions(p.get("questions"), pctx, errors)

    # writing
    writing = data.get("writing")
    if not isinstance(writing, dict):
        errors.append("Thiếu phần writing.")
    else:
        for tk in ("task1", "task2"):
            task = writing.get(tk)
            if not isinstance(task, dict) or not str(task.get("prompt", "")).strip():
                errors.append(f"writing.{tk}: thiếu prompt.")

    # speaking
    speaking = data.get("speaking")
    if not isinstance(speaking, dict):
        errors.append("Thiếu phần speaking.")
    else:
        if not isinstance(speaking.get("part1"), dict):
            errors.append("speaking.part1: thiếu hoặc không hợp lệ.")
        if not isinstance(speaking.get("part2"), dict):
            errors.append("speaking.part2: thiếu hoặc không hợp lệ.")
        if not isinstance(speaking.get("part3"), dict):
            errors.append("speaking.part3: thiếu hoặc không hợp lệ.")

    return errors
