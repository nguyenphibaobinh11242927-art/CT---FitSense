"""Server-side JSON chat client for the local Ollama model."""

import os

import requests

from src.workout_planner import WorkoutPlanError


OLLAMA_BASE_URL = "http://127.0.0.1:11434"
OLLAMA_MODEL = "qwen3.5:4b"


class LocalAIServiceError(WorkoutPlanError):
    """The Ollama service could not complete a request."""


def complete_with_ollama(
    prompt: str,
    *,
    system_prompt: str | None = None,
    response_schema: dict | None = None,
    max_tokens: int = 2300,
    context_window: int = 8192,
    timeout: tuple[float, float] = (3, 90),
) -> str:
    base_url = (os.getenv("OLLAMA_BASE_URL", "").strip() or OLLAMA_BASE_URL).rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "").strip() or OLLAMA_MODEL
    messages = [{"role": "user", "content": prompt}]
    if system_prompt is not None:
        messages.insert(0, {"role": "system", "content": system_prompt})

    try:
        response = requests.post(
            f"{base_url}/api/chat",
            json={
                "model": model,
                "messages": messages,
                "format": response_schema if response_schema is not None else "json",
                "stream": False,
                "think": False,
                "options": {"temperature": 0, "num_predict": max_tokens, "num_ctx": context_window},
            },
            timeout=timeout,
            allow_redirects=False,
        )
    except requests.Timeout as exc:
        raise LocalAIServiceError("Ollama phản hồi quá chậm. Bạn thử gửi lại nhé.") from exc
    except requests.RequestException as exc:
        raise LocalAIServiceError("Chưa kết nối được Ollama trên máy chủ FitSense.") from exc

    if response.status_code == 404:
        raise LocalAIServiceError(f"Ollama chưa có model {model}. Hãy tải model trên máy chủ FitSense.")
    if response.status_code in {429, 503}:
        raise LocalAIServiceError("Ollama đang bận. Bạn thử lại sau nhé.")
    if response.status_code != 200:
        raise LocalAIServiceError(f"Ollama trả lỗi HTTP {response.status_code}.")

    try:
        payload = response.json()
        content = payload["message"]["content"]
    except (ValueError, KeyError, TypeError) as exc:
        raise LocalAIServiceError("Ollama trả phản hồi không đúng định dạng.") from exc
    if payload.get("done_reason") == "length" or not isinstance(content, str) or not content.strip():
        raise LocalAIServiceError("Ollama chưa trả được nội dung đầy đủ. Bạn thử lại nhé.")
    return content
