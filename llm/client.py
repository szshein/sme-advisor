"""Gemini 呼叫封裝：逾時、失敗重試 1 次、仍失敗則拋出 LLMError 由呼叫端改用備援。

金鑰與模型名稱從 st.secrets（.streamlit/secrets.toml 或 Streamlit Cloud 的 Secrets）讀取，
也接受同名環境變數（給 scripts/ 使用）。絕對不要把金鑰寫進程式碼。
"""
from __future__ import annotations

import os
import time
from typing import Any, Dict, Iterator, Optional, Tuple, Type, TypeVar

from pydantic import BaseModel

from llm.prompts import SYSTEM

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
# 連線或金鑰錯誤後，這段時間內直接走備援，避免每個步驟都卡在逾時（斷路器）
CIRCUIT_SECONDS = 60
_state: Dict[str, Any] = {"down_until": 0.0, "last_error": None, "client": None, "client_key": None}


class LLMError(Exception):
    """LLM 無法使用（未設定金鑰、連線失敗、逾時、格式錯誤）。"""


def _secret(name: str) -> Optional[str]:
    try:
        import streamlit as st
        value = st.secrets.get(name)  # 沒有 secrets.toml 時會拋出例外
        if value:
            return str(value)
    except Exception:
        pass
    return os.environ.get(name) or None


def secret(name: str) -> Optional[str]:
    """讀取 st.secrets（或同名環境變數）中的設定；沒有設定回傳 None。"""
    return _secret(name)


def settings() -> Dict[str, Optional[str]]:
    key = _secret("GEMINI_API_KEY")
    if key and ("貼上" in key or key.strip() == ""):
        key = None
    return {"api_key": key, "model": _secret("GEMINI_MODEL") or DEFAULT_MODEL}


def is_configured() -> bool:
    return bool(settings()["api_key"])


def status() -> str:
    """給側邊欄顯示：ok／no_key／down。"""
    if not is_configured():
        return "no_key"
    if time.time() < _state["down_until"]:
        return "down"
    return "ok"


def last_error() -> Optional[str]:
    return _state["last_error"]


def _client():
    from google import genai
    key = settings()["api_key"]
    if not key:
        raise LLMError("未設定 GEMINI_API_KEY")
    if _state["client"] is None or _state["client_key"] != key:
        _state["client"] = genai.Client(api_key=key)
        _state["client_key"] = key
    return _state["client"]


def _trip(exc: Exception) -> None:
    _state["last_error"] = f"{type(exc).__name__}: {str(exc)[:200]}"
    _state["down_until"] = time.time() + CIRCUIT_SECONDS


def _check_available() -> None:
    if not is_configured():
        raise LLMError("未設定 GEMINI_API_KEY")
    if time.time() < _state["down_until"]:
        raise LLMError(f"LLM 暫時停用：{_state['last_error']}")


def call_json(prompt: str, schema: Type[T], timeout: int = 20, temperature: float = 0.3,
              file: Optional[Tuple[bytes, str]] = None) -> T:
    """要求 JSON 結構化輸出並以 pydantic 驗證。失敗重試 1 次，仍失敗拋出 LLMError。

    file：選填 (檔案內容, MIME 類型)，例如上傳的 PDF 財報，會與 prompt 一起送出。
    """
    _check_available()
    from google.genai import types

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        response_mime_type="application/json",
        response_schema=schema,
        temperature=temperature,
        http_options=types.HttpOptions(timeout=timeout * 1000),
    )
    last_exc: Optional[Exception] = None
    for attempt in range(2):
        try:
            contents: Any = prompt
            if file is not None:
                contents = [types.Part.from_bytes(data=file[0], mime_type=file[1]), prompt]
            resp = _client().models.generate_content(model=settings()["model"], contents=contents, config=config)
            parsed = resp.parsed
            if isinstance(parsed, schema):
                return parsed
            if not resp.text:
                raise LLMError("LLM 回傳空白內容")
            return schema.model_validate_json(resp.text)
        except Exception as exc:  # 逾時、網路、金鑰錯誤、格式錯誤都在這裡
            last_exc = exc
            if attempt == 0:
                time.sleep(0.5)
    _trip(last_exc)  # type: ignore[arg-type]
    raise LLMError(str(last_exc))


def call_text(prompt: str, stream: bool = True, timeout: int = 30) -> Iterator[str]:
    """純文字輸出；stream=True 時逐段產出文字。失敗重試 1 次（僅限尚未開始輸出時）。"""
    _check_available()
    from google.genai import types

    config = types.GenerateContentConfig(system_instruction=SYSTEM, temperature=0.4,
                                         http_options=types.HttpOptions(timeout=timeout * 1000))
    last_exc: Optional[Exception] = None
    for attempt in range(2):
        started = False
        try:
            model = settings()["model"]
            if not stream:
                resp = _client().models.generate_content(model=model, contents=prompt, config=config)
                yield resp.text or ""
                return
            for chunk in _client().models.generate_content_stream(model=model, contents=prompt, config=config):
                if chunk.text:
                    started = True
                    yield chunk.text
            return
        except Exception as exc:
            last_exc = exc
            if started:  # 已經輸出一部分，不重試，交給呼叫端處理
                break
    _trip(last_exc)  # type: ignore[arg-type]
    raise LLMError(str(last_exc))
