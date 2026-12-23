import json
import re
from typing import Any

import httpx

DEFAULT_TIMEOUT_SEC = 900.0
CODE_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)


class LLMClientError(Exception):
    """Ngoại lệ chung cho lỗi kết nối hoặc phản hồi từ nhà cung cấp AI."""


def _build_base_url(base_url: str) -> str:
    return base_url.strip().rstrip("/")


def extract_json_object(raw_text: str) -> dict[str, Any]:
    """Bóc lớp vỏ Markdown code fence và trích xuất đối tượng JSON hợp lệ đầu tiên."""
    if not raw_text or not raw_text.strip():
        raise LLMClientError("Mô hình AI trả về nội dung rỗng.")

    text = raw_text.strip()

    # 1. Thử bóc khối ```json ... ``` nếu có
    fence_match = CODE_FENCE_RE.search(text)
    if fence_match:
        candidate = fence_match.group(1).strip()
        try:
            parsed = json.loads(candidate)
            return parsed if isinstance(parsed, dict) else {"result": parsed}
        except json.JSONDecodeError:
            text = candidate

    # 2. Thử parse trực tiếp toàn bộ chuỗi
    try:
        parsed = json.loads(text)
        return parsed if isinstance(parsed, dict) else {"result": parsed}
    except json.JSONDecodeError:
        pass

    # 3. Trích xuất khối {...} hợp lệ đầu tiên bằng JSONDecoder.raw_decode
    decoder = json.JSONDecoder()
    for idx, ch in enumerate(text):
        if ch != "{":
            continue
        try:
            parsed, _ = decoder.raw_decode(text[idx:])
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            continue

    raise LLMClientError(
        f"AI không trả về JSON hợp lệ. Nội dung nhận được: {raw_text[:300]}"
    )


async def generate_json_response(
    settings: dict[str, Any],
    prompt: str,
    system_prompt: str = "Bạn là trợ lý AI hữu ích. Chỉ trả về đúng một đối tượng JSON hợp lệ.",
    timeout: float = DEFAULT_TIMEOUT_SEC,
    temperature: float = 0.2,
    max_tokens: int = 700,
) -> dict[str, Any]:
    """Gửi yêu cầu bất đồng bộ tới Ollama hoặc API tương thích OpenAI và trả về kết quả JSON."""
    provider = str(settings.get("provider", "ollama")).strip().lower()
    base_url = _build_base_url(str(settings.get("base_url", "")))
    api_key = str(settings.get("api_key", "")).strip()
    model_name = str(settings.get("model_name", "qwen2.5:7b")).strip()
    num_thread = int(settings.get("num_thread", 4))
    force_cpu = bool(settings.get("force_cpu", True))

    if not base_url:
        raise LLMClientError("Chưa cấu hình base_url cho dịch vụ AI.")
    if not model_name:
        raise LLMClientError("Chưa cấu hình model_name cho dịch vụ AI.")

    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": prompt},
    ]

    http_timeout = httpx.Timeout(connect=30.0, read=timeout, write=30.0, pool=30.0)
    try:
        async with httpx.AsyncClient(timeout=http_timeout) as client:
            if provider == "ollama":
                url = f"{base_url}/api/chat"
                options: dict[str, Any] = {
                    "num_thread": num_thread,
                    "num_ctx": 4096,
                    "temperature": temperature,
                    "num_predict": max_tokens,
                }
                if force_cpu:
                    options["num_gpu"] = 0

                payload: dict[str, Any] = {
                    "model": model_name,
                    "messages": messages,
                    "stream": False,
                    "format": "json",
                    "options": options,
                }
                response = await client.post(url, json=payload)
                response.raise_for_status()
                data = response.json()
                raw_content = data.get("message", {}).get("content", "")

            elif provider == "openai_compatible":
                url = f"{base_url}/chat/completions"
                headers = {"Content-Type": "application/json"}
                if api_key:
                    headers["Authorization"] = f"Bearer {api_key}"

                payload = {
                    "model": model_name,
                    "messages": messages,
                    "temperature": temperature,
                    "max_tokens": max_tokens,
                    "response_format": {"type": "json_object"},
                }
                response = await client.post(url, headers=headers, json=payload)
                response.raise_for_status()
                data = response.json()
                choices = data.get("choices") or []
                if not choices:
                    raise LLMClientError("Phản hồi từ API tương thích OpenAI không có trường choices.")
                raw_content = choices[0].get("message", {}).get("content", "")

            else:
                raise LLMClientError(
                    f"Nhà cung cấp '{provider}' không được hỗ trợ. Chỉ chấp nhận 'ollama' hoặc 'openai_compatible'."
                )

    except httpx.TimeoutException as exc:
        raise LLMClientError(
            f"Quá thời gian chờ phản hồi từ AI ({timeout}s). Kiểm tra lại tài nguyên CPU hoặc kích thước mô hình."
        ) from exc
    except httpx.ConnectError as exc:
        raise LLMClientError(
            f"Không thể kết nối tới máy chủ AI tại '{base_url}'. Hãy chắc chắn dịch vụ đang chạy."
        ) from exc
    except httpx.HTTPStatusError as exc:
        detail = exc.response.text[:300] if exc.response is not None else str(exc)
        status_code = exc.response.status_code if exc.response is not None else "unknown"
        raise LLMClientError(
            f"Máy chủ AI trả về lỗi HTTP {status_code}: {detail}"
        ) from exc
    except httpx.RequestError as exc:
        raise LLMClientError(f"Lỗi mạng khi gọi dịch vụ AI: {exc}") from exc

    return extract_json_object(raw_content)
