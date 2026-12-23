"""Dịch vụ chép lời chạy thuần CPU bằng faster-whisper và đo chỉ số độ trôi chảy."""
from pathlib import Path
import threading
from typing import Any

DEFAULT_WHISPER_MODEL = "base.en"
_MODEL_LOCK = threading.Lock()
_LOADED_MODELS: dict[tuple[str, int], Any] = {}


def _get_whisper_model(model_size: str, num_thread: int) -> Any:
    """Tải lười (lazy-load singleton) WhisperModel chạy 100% trên CPU với int8."""
    normalized_size = (model_size or DEFAULT_WHISPER_MODEL).strip()
    threads = max(1, int(num_thread or 8))
    cache_key = (normalized_size, threads)

    with _MODEL_LOCK:
        if cache_key not in _LOADED_MODELS:
            from faster_whisper import WhisperModel

            _LOADED_MODELS.clear()
            _LOADED_MODELS[cache_key] = WhisperModel(
                normalized_size,
                device="cpu",
                compute_type="int8",
                cpu_threads=threads,
            )
        return _LOADED_MODELS[cache_key]


def compute_speech_metrics(
    words: list[dict[str, Any]],
    duration_sec: float,
    pause_threshold_sec: float = 0.8,
    low_conf_threshold: float = 0.55,
) -> dict[str, Any]:
    """Tính các chỉ số định lượng độ trôi chảy và danh sách từ có xác suất nhận diện thấp.

    Mỗi phần tử trong `words` gồm: `word`, `start`, `end`, `probability`.
    """
    safe_duration = float(duration_sec) if duration_sec and duration_sec > 0 else 0.0
    clean_words = [w for w in (words or []) if str(w.get("word", "")).strip()]
    word_count = len(clean_words)

    if safe_duration <= 0 or word_count == 0:
        return {
            "duration_sec": round(safe_duration, 2),
            "word_count": word_count,
            "wpm": 0.0,
            "long_pause_count": 0,
            "total_long_pause_sec": 0.0,
            "max_pause_sec": 0.0,
            "pause_ratio": 0.0,
            "low_confidence_words": [],
        }

    wpm = round((word_count / safe_duration) * 60.0, 1)

    long_pause_count = 0
    total_long_pause = 0.0
    max_pause = 0.0

    for prev_word, next_word in zip(clean_words, clean_words[1:]):
        prev_end = float(prev_word.get("end", 0.0))
        next_start = float(next_word.get("start", 0.0))
        gap = next_start - prev_end
        if gap > max_pause:
            max_pause = gap
        if gap > pause_threshold_sec:
            long_pause_count += 1
            total_long_pause += gap

    total_long_pause_sec = round(total_long_pause, 2)
    max_pause_sec = round(max(0.0, max_pause), 2)
    pause_ratio = min(1.0, round(total_long_pause / safe_duration, 3))

    low_conf_candidates: list[dict[str, Any]] = []
    for item in clean_words:
        prob = float(item.get("probability", 1.0))
        if prob < low_conf_threshold:
            low_conf_candidates.append(
                {
                    "word": str(item.get("word", "")).strip(),
                    "prob": round(prob, 2),
                    "time_sec": round(float(item.get("start", 0.0)), 1),
                }
            )

    low_conf_candidates.sort(key=lambda x: x["prob"])

    return {
        "duration_sec": round(safe_duration, 2),
        "word_count": word_count,
        "wpm": wpm,
        "long_pause_count": long_pause_count,
        "total_long_pause_sec": total_long_pause_sec,
        "max_pause_sec": max_pause_sec,
        "pause_ratio": pause_ratio,
        "low_confidence_words": low_conf_candidates[:10],
    }


def transcribe_audio(
    file_path: Path,
    model_size: str = DEFAULT_WHISPER_MODEL,
    num_thread: int = 8,
) -> dict[str, Any]:
    """Chép lời tệp âm thanh tiếng Anh bằng faster-whisper CPU và tính chỉ số trôi chảy."""
    path = Path(file_path)
    if not path.is_file() or path.stat().st_size == 0:
        return {
            "model_size": model_size,
            "duration_sec": 0.0,
            "transcript": "",
            "metrics": compute_speech_metrics([], 0.0),
        }

    model = _get_whisper_model(model_size=model_size, num_thread=num_thread)
    segments, info = model.transcribe(
        str(path),
        language="en",
        beam_size=5,
        word_timestamps=True,
        vad_filter=True,
    )

    duration_sec = float(getattr(info, "duration", 0.0) or 0.0)
    transcript_parts: list[str] = []
    words: list[dict[str, Any]] = []

    for segment in segments:
        seg_text = (getattr(segment, "text", "") or "").strip()
        if seg_text:
            transcript_parts.append(seg_text)
        seg_words = getattr(segment, "words", None) or []
        for w in seg_words:
            token = (getattr(w, "word", "") or "").strip()
            if not token:
                continue
            words.append(
                {
                    "word": token,
                    "start": float(getattr(w, "start", 0.0)),
                    "end": float(getattr(w, "end", 0.0)),
                    "probability": float(getattr(w, "probability", 1.0)),
                }
            )

    transcript = " ".join(transcript_parts).strip()
    metrics = compute_speech_metrics(words=words, duration_sec=duration_sec)

    return {
        "model_size": model_size,
        "duration_sec": round(duration_sec, 2),
        "transcript": transcript,
        "metrics": metrics,
    }
