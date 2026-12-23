"""Configure the transport used to request a storyboard."""
from __future__ import annotations

import base64
import json
import urllib.request
from dataclasses import dataclass


class AdapterUnavailable(Exception):
    """A storyboard cannot be requested with the current transport."""


@dataclass(frozen=True)
class StoryboardRequest:
    prompt: str
    pictures: tuple[bytes, ...]
    schema: dict


def request_ollama(work_dir, model, request):
    payload = {
        "model": model, "stream": False, "format": request.schema, "options": {"temperature": 0},
        "messages": [{"role": "user", "images": [base64.b64encode(p).decode("ascii") for p in request.pictures],
                      "content": request.prompt}],
    }
    http_request = urllib.request.Request(
        "http://127.0.0.1:11434/api/chat", data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(http_request, timeout=240) as response:
        reply = json.load(response)
    return reply.get("model", model), json.loads(reply["message"]["content"])


def select_adapter(name):
    if name == "codex":
        from storyboard_codex import request_codex
        return request_codex
    if name == "ollama":
        return request_ollama
    if name == "disabled":
        raise AdapterUnavailable("Адаптер раскадровки выключен. Ожидается сохранённый план.")
    raise AdapterUnavailable(f"Неизвестный адаптер раскадровки: {name}")
