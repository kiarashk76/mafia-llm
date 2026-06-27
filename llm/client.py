"""OpenAI-style LLM client (one stateless class).

Works with OpenAI or any OpenAI-compatible endpoint (Gemini, vLLM, Ollama, ...)
by setting ``base_url``. Stateless - conversation history lives in
:class:`llm.session.ChatSession`.

One method to talk to the model: :meth:`LLMClient.ask`. Pass any mix of text
strings and images, in order::

    client.ask("Say hi in one sentence.")
    client.ask("Describe this:", img_array)             # numpy/PIL: pass directly
    client.ask("BEFORE:", image("a.png"), "AFTER:", image("b.png"), "What changed?")

Rule: strings are TEXT. A file path is a string, so wrap it with ``image(...)``
to send the picture. Numpy arrays and PIL images can be passed directly.
"""

from __future__ import annotations

import base64
import io
import os
from typing import Any, Dict, List, Optional

import numpy as np
from openai import OpenAI

# {"role": ..., "content": ...} where content is a str (or a list of parts for images).
Message = Dict[str, Any]


def image(src: Any) -> Dict[str, Any]:
    """Encode a local image as an OpenAI image content-part (no file written).

    Args:
        src: a file path, a numpy array, or a PIL image.

    Returns:
        ``{"type": "image_url", "image_url": {"url": "data:image/png;base64,..."}}``
        - the dict you drop into :meth:`LLMClient.ask`.
    """
    from PIL import Image

    if isinstance(src, (str, os.PathLike)):
        im = Image.open(src)
    elif isinstance(src, Image.Image):
        im = src
    else:  # numpy array / array-like
        im = Image.fromarray(np.asarray(src, dtype="uint8"))

    buffer = io.BytesIO()
    im.convert("RGB").save(buffer, format="PNG")
    url = "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()
    return {"type": "image_url", "image_url": {"url": url}}


def build_content(parts: tuple):
    """Turn ``ask``'s ``*parts`` into a message ``content`` (list of parts).

    Each part becomes an ordered content-part: a ``str`` -> text; an image part
    dict (from :func:`image`) is passed through; a numpy array or PIL image is
    encoded via :func:`image`.

    Args:
        parts: text strings, images (numpy/PIL), and/or image parts.

    Returns:
        A list of content-part dicts.
    """
    content: List[Any] = []
    for part in parts:
        if isinstance(part, str):
            content.append({"type": "text", "text": part})
        elif isinstance(part, dict):
            content.append(part)          # already a content part (e.g. from image())
        else:
            content.append(image(part))   # numpy array / PIL image
    return content


class LLMClient:
    """Thin wrapper over the OpenAI chat-completions API."""

    def __init__(self, model: str = "gemini-2.5-flash-lite", api_key: Optional[str] = None,
                 base_url: Optional[str] = None, timeout: Optional[float] = None,
                 max_retries: int = 2) -> None:
        """Args:
            model: Model id (e.g. ``"gpt-4o-mini"``, ``"gemini-2.5-flash"``).
            api_key: API key (falls back to ``OPENAI_API_KEY``).
            base_url: Endpoint for OpenAI-compatible servers (falls back to
                ``OPENAI_BASE_URL``).
            timeout: Per-request timeout in seconds (``None`` = SDK default).
            max_retries: Automatic retries on 429 / 5xx / connection errors
                (OpenAI SDK default is 2). Raise it to ride out transient
                503 "high demand" responses.
        """
        self.model = model
        # Built once and reused: it holds a keep-alive connection pool.
        extra = {} if timeout is None else {"timeout": timeout}
        self._client = OpenAI(
            api_key=api_key or os.environ.get("OPENAI_API_KEY"),
            base_url=base_url or os.environ.get("OPENAI_BASE_URL"),
            max_retries=max_retries,
            **extra,
        )

    def ask(self, *parts: Any, system: Optional[str] = None,
            temperature: float = 0.0, max_tokens: Optional[int] = None) -> str:
        """Send one message (any mix of text and images) and return the reply.

        Args:
            *parts: text strings and/or images (use :func:`image` for file
                paths; pass numpy arrays / PIL images directly), in order.
            system: Optional system instruction.
            temperature: Sampling temperature (``0.0`` = deterministic).
            max_tokens: Optional cap on generated tokens.

        Returns:
            The assistant reply text.
        """
        messages: List[Message] = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": build_content(parts)})
        return self._send(messages, temperature=temperature, max_tokens=max_tokens)

    def _send(self, messages: List[Message], temperature: float = 0.0,
              max_tokens: Optional[int] = None) -> str:
        """Low-level: send a full messages list, return the reply text.

        Used by :meth:`ask` and by :class:`llm.session.ChatSession` (which sends
        accumulated multi-turn history). Not usually called directly.
        """
        response = self._client.chat.completions.create(
            model=self.model, messages=messages,
            temperature=temperature, max_tokens=max_tokens,
        )
        return response.choices[0].message.content
