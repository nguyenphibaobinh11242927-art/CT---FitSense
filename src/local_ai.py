"""Server-side JSON chat client supporting Google AI Studio (Gemini) and local Ollama."""

import os
import time

import requests

from src.workout_planner import WorkoutPlanError


OLLAMA_BASE_URL = "http://127.0.0.1:11434"
OLLAMA_MODEL = "qwen3.5:4b"
GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_MODEL = "gemini-3.5-flash-lite"


class LocalAIServiceError(WorkoutPlanError):
    """The configured AI service could not complete a request."""


def _gemini_api_key() -> str:
    return (
        os.getenv("GEMINI_API_KEY", "").strip()
        or os.getenv("GOOGLE_API_KEY", "").strip()
        or os.getenv("GOOGLE_STUDIO_API_KEY", "").strip()
    )


def active_ai_provider() -> str:
    """Return 'gemini' when Google AI Studio is configured, otherwise 'ollama'."""
    explicit = os.getenv("AI_PROVIDER", "").strip().lower()
    if explicit in {"gemini", "google", "google_studio", "google_ai_studio"}:
        return "gemini"
    if explicit == "ollama":
        return "ollama"
    if _gemini_api_key():
        return "gemini"
    return "ollama"


def active_ai_model_label() -> str:
    if active_ai_provider() == "gemini":
        model = os.getenv("GEMINI_MODEL", "").strip() or GEMINI_MODEL
        return f"Google AI Studio ({model})"
    model = os.getenv("OLLAMA_MODEL", "").strip() or OLLAMA_MODEL
    return f"Ollama ({model})"


def _build_gemini_contents(prompt: str, chat_history: list[dict] | None) -> list[dict]:
    contents: list[dict] = []
    for turn in chat_history or []:
        if not isinstance(turn, dict):
            continue
        raw_role = str(turn.get("role", "")).strip().lower()
        text = str(turn.get("content") or turn.get("text") or "").strip()
        if not text:
            continue
        role = "model" if raw_role in {"assistant", "model"} else "user"
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].append({"text": text})
        else:
            contents.append({"role": role, "parts": [{"text": text}]})
    # Gemini generateContent requires conversation history to start with a user turn.
    while contents and contents[0]["role"] == "model":
        contents.pop(0)
    if contents and contents[-1]["role"] == "user":
        contents[-1]["parts"].append({"text": prompt})
    else:
        contents.append({"role": "user", "parts": [{"text": prompt}]})
    return contents


def complete_with_gemini(
    prompt: str,
    *,
    system_prompt: str | None = None,
    response_schema: dict | None = None,
    chat_history: list[dict] | None = None,
    max_tokens: int = 2300,
    context_window: int = 8192,
    timeout: tuple[float, float] = (5, 90),
) -> str:
    """Call Google AI Studio (Gemini generateContent REST API) expecting JSON text."""
    del context_window  # Managed automatically by Gemini models
    api_key = _gemini_api_key()
    if not api_key:
        raise LocalAIServiceError(
            "Chưa cấu hình GEMINI_API_KEY cho Google AI Studio trong file .env."
        )

    base_url = (os.getenv("GEMINI_BASE_URL", "").strip() or GEMINI_BASE_URL).rstrip("/")
    model = os.getenv("GEMINI_MODEL", "").strip() or GEMINI_MODEL

    generation_config: dict = {
        "temperature": 0,
        "maxOutputTokens": max_tokens,
        "responseMimeType": "application/json",
    }
    if response_schema is not None:
        generation_config["responseJsonSchema"] = {
            k: v for k, v in response_schema.items() if k != "$schema"
        }

    body: dict = {
        "contents": _build_gemini_contents(prompt, chat_history),
        "generationConfig": generation_config,
    }
    if system_prompt is not None:
        body["systemInstruction"] = {"parts": [{"text": system_prompt}]}

    retry_delays = (1.0, 2.5)
    response = None
    for attempt in range(len(retry_delays) + 1):
        try:
            response = requests.post(
                f"{base_url}/models/{model}:generateContent",
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=body,
                timeout=timeout,
                allow_redirects=False,
            )
        except requests.Timeout as exc:
            if attempt < len(retry_delays):
                time.sleep(retry_delays[attempt])
                continue
            raise LocalAIServiceError("Google AI Studio phản hồi quá chậm. Bạn thử gửi lại nhé.") from exc
        except requests.RequestException as exc:
            raise LocalAIServiceError("Chưa kết nối được Google AI Studio từ máy chủ FitSense.") from exc

        if response.status_code in {429, 503} and attempt < len(retry_delays):
            time.sleep(retry_delays[attempt])
            continue
        break

    if response.status_code in {401, 403}:
        raise LocalAIServiceError("API key Google AI Studio không hợp lệ hoặc không có quyền truy cập.")
    if response.status_code == 404:
        raise LocalAIServiceError(f"Model Google AI Studio '{model}' không tồn tại hoặc không còn hỗ trợ.")
    if response.status_code in {429, 503}:
        raise LocalAIServiceError("Google AI Studio đang quá tải hoặc vượt hạn mức. Bạn thử lại sau nhé.")
    if response.status_code != 200:
        raise LocalAIServiceError(f"Google AI Studio trả lỗi HTTP {response.status_code}.")

    try:
        payload = response.json()
        candidates = payload.get("candidates") or []
        candidate = candidates[0]
        parts = candidate["content"]["parts"]
        content = "".join(
            part.get("text", "")
            for part in parts
            if isinstance(part, dict) and not part.get("thought")
        )
    except (ValueError, KeyError, IndexError, TypeError) as exc:
        raise LocalAIServiceError("Google AI Studio trả phản hồi không đúng định dạng.") from exc

    if candidate.get("finishReason") == "MAX_TOKENS" or not isinstance(content, str) or not content.strip():
        raise LocalAIServiceError("Google AI Studio chưa trả được nội dung đầy đủ. Bạn thử lại nhé.")
    return content


def complete_with_ollama(
    prompt: str,
    *,
    system_prompt: str | None = None,
    response_schema: dict | None = None,
    chat_history: list[dict] | None = None,
    max_tokens: int = 2300,
    context_window: int = 8192,
    timeout: tuple[float, float] = (3, 90),
) -> str:
    """Unified JSON completion entry point (routes to Google AI Studio when configured, else Ollama)."""
    if active_ai_provider() == "gemini":
        return complete_with_gemini(
            prompt,
            system_prompt=system_prompt,
            response_schema=response_schema,
            chat_history=chat_history,
            max_tokens=max_tokens,
            context_window=context_window,
            timeout=(max(5, timeout[0]) if isinstance(timeout, tuple) else timeout, timeout[1])
            if isinstance(timeout, tuple)
            else timeout,
        )

    base_url = (os.getenv("OLLAMA_BASE_URL", "").strip() or OLLAMA_BASE_URL).rstrip("/")
    model = os.getenv("OLLAMA_MODEL", "").strip() or OLLAMA_MODEL
    messages: list[dict] = []
    if system_prompt is not None:
        messages.append({"role": "system", "content": system_prompt})
    for turn in chat_history or []:
        if not isinstance(turn, dict):
            continue
        raw_role = str(turn.get("role", "")).strip().lower()
        text = str(turn.get("content") or turn.get("text") or "").strip()
        if not text:
            continue
        role = "assistant" if raw_role in {"assistant", "model"} else "user"
        messages.append({"role": role, "content": text})
    messages.append({"role": "user", "content": prompt})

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


complete_with_ai = complete_with_ollama
