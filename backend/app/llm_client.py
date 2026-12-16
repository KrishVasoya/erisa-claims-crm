from __future__ import annotations

import httpx

from app.config import settings


class LLMUnavailable(Exception):
    pass


class LLMInvalidResponse(Exception):
    pass


def generate_prose(system: str, content: str) -> str:
    base = settings.llm_base_url.strip().rstrip("/")
    model = settings.llm_model.strip()
    key = settings.llm_api_key.strip()
    try:
        url = httpx.URL(base)
        if (
            url.scheme not in {"http", "https"}
            or not url.host
            or url.query
            or url.fragment
            or url.userinfo
            or not model
            or not key
        ):
            raise ValueError
    except (ValueError, httpx.InvalidURL):
        raise LLMUnavailable("LLM configuration is invalid") from None
    try:
        response = httpx.post(
            f"{base}/chat/completions",
            headers={"Authorization": f"Bearer {key}"},
            json={
                "model": model,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": content},
                ],
            },
            timeout=httpx.Timeout(30.0, connect=5.0),
            follow_redirects=False,
        )
        response.raise_for_status()
    except httpx.HTTPError:
        raise LLMUnavailable("Model service unavailable") from None
    try:
        text = response.json()["choices"][0]["message"]["content"]
        if not isinstance(text, str) or not text.strip():
            raise ValueError
        return text
    except (ValueError, KeyError, IndexError, TypeError):
        raise LLMInvalidResponse("Model service returned an invalid response") from None
