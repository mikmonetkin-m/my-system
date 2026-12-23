"""Read-only, single-attempt Codex CLI transport for storyboard requests."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from storyboard_adapters import AdapterUnavailable


def _save_attempt(path, model, status, reason=None):
    result = {"model": model, "status": status}
    if reason is not None:
        result["reason"] = reason
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(result, ensure_ascii=False), encoding="utf-8")
    temp.replace(path)


def request_codex(work_dir, model, request):
    cli = shutil.which("codex")
    if not cli:
        cli = shutil.which(str(Path.home() / ".local" / "bin" / "codex"))
    if not cli:
        raise AdapterUnavailable("Codex CLI не установлен.")
    env = {k: v for k, v in os.environ.items() if k not in {
        "OPENAI_API_KEY", "CODEX_API_KEY", "OPENAI_BASE_URL", "OPENAI_API_BASE",
    }}
    login = subprocess.run([cli, "login", "status"], env=env, capture_output=True, text=True, timeout=20)
    if login.returncode or "Logged in using ChatGPT" not in login.stdout + login.stderr:
        raise AdapterUnavailable("Для тестового пользователя нужен вход codex login через ChatGPT.")
    try:
        with (work_dir / "codex_storyboard_attempt.json").open("x", encoding="utf-8") as marker:
            json.dump({"model": model, "status": "started"}, marker)
    except FileExistsError as exc:
        raise AdapterUnavailable("Вызов Codex для этого теста уже был. Автоматический повтор отключён.") from exc
    marker = work_dir / "codex_storyboard_attempt.json"
    try:
        with tempfile.TemporaryDirectory(prefix="yt-codex-storyboard-") as temp:
            temp = Path(temp)
            schema = temp / "schema.json"
            schema.write_text(json.dumps(request.schema), encoding="utf-8")
            output = temp / "answer.json"
            cmd = [
                cli, "exec", "--ignore-user-config", "--ephemeral", "--skip-git-repo-check",
                "--sandbox", "read-only", "--cd", str(temp), "--model", model,
                "-c", 'approval_policy="never"', "-c", 'web_search="disabled"',
                "--disable", "hooks", "--disable", "shell_tool", "--disable", "multi_agent",
                "--disable", "skill_search", "--output-schema", str(schema),
                "--output-last-message", str(output), "--color", "never",
            ]
            for i, picture in enumerate(request.pictures, 1):
                path = temp / f"preview-{i:02d}.jpg"
                path.write_bytes(picture)
                cmd += ["--image", str(path)]
            run = subprocess.run([*cmd, "--", "-"], input=request.prompt, env=env, capture_output=True,
                                 text=True, timeout=360)
            if run.returncode or not output.is_file():
                combined = (run.stdout + run.stderr).lower()
                reason = next((label for pattern, label in (
                    (r"disk quota|read-only file system.*auth", "CLI не смог сохранить данные авторизации"),
                    (r"usage limit|quota|rate limit|429", "достигнут лимит ChatGPT"),
                    (r"not supported|not available|model_not_found", "запрошенная модель недоступна"),
                    (r"401|403|unauthorized|refresh token", "сервер отклонил вход ChatGPT"),
                    (r"read-only file system|permission denied|operation not permitted", "среда заблокировала запуск CLI"),
                    (r"unexpected argument|invalid value|unrecognized|invalid schema", "CLI отклонил параметры или схему"),
                    (r"could not (attach|load|read).*image|failed to (attach|load|read).*image", "CLI не смог прочитать вложения"),
                    (r"dns|connect|network|stream disconnected", "CLI не смог подключиться к ChatGPT"),
                ) if re.search(pattern, combined)), "CLI завершился без JSON")
                diagnostics = [
                    line.strip() for line in run.stderr.splitlines()
                    if re.search(r"^\s*(error|fatal)\b", line, re.IGNORECASE)
                ]
                detail = " ".join(diagnostics[-2:])
                detail = re.sub(r"https?://\S+|\b(?:sk-|eyJ)[\w.-]+", "[скрыто]", detail)[:350]
                raise AdapterUnavailable(f"Codex CLI: {reason}. Код {run.returncode}. {detail}".strip())
            reply = json.loads(output.read_text(encoding="utf-8"))
            reported = re.search(r"^model:\s+(\S+)", run.stderr + "\n" + run.stdout, re.M)
            actual = reported.group(1) if reported else model
    except (AdapterUnavailable, OSError, ValueError, subprocess.SubprocessError) as exc:
        _save_attempt(marker, model, "failed",
                      str(exc) if isinstance(exc, AdapterUnavailable) else type(exc).__name__)
        raise
    _save_attempt(marker, actual, "response_received")
    return actual, reply


