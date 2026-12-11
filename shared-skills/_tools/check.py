#!/usr/bin/env python3
"""Проверка порядка хранения навыков: всё наше — только в общей папке."""
import os, re, subprocess, sys
from pathlib import Path

SHARED = Path("/root/Claude/shared-skills")
problems = []

def skill_name(p: Path):
    m = re.search(r"^name:\s*(.+)$", p.read_text(encoding="utf-8", errors="replace"), re.M)
    return m.group(1).strip().strip('"') if m else None

names = {}
for s in sorted(SHARED.glob("*/SKILL.md")):
    n = skill_name(s) or s.parent.name
    if n in names:
        problems.append(f"одинаковое name '{n}': {names[n]} и {s.parent}")
    names[n] = s.parent

for agent, d, skip in [("Claude", Path("/root/.claude/skills"), {"synced"}),
                       ("Codex", Path("/root/.codex/skills"), {".system"})]:
    if not d.exists():
        continue
    for e in sorted(d.iterdir()):
        if e.name in skip or e.name.startswith("."):
            continue
        if e.is_symlink():
            if not e.resolve().exists():
                problems.append(f"{agent}: ссылка никуда не ведёт: {e}")
            elif SHARED not in e.resolve().parents:
                problems.append(f"{agent}: ссылка ведёт не в общую папку: {e} -> {e.resolve()}")
        else:
            problems.append(f"{agent}: личная копия навыка (не ссылка): {e}")
    for s in names.values():
        if not (d / s.name).exists():
            problems.append(f"{agent}: не подключён общий навык {s.name} (запусти _tools/link.sh)")

hermes = Path("/root/.hermes/skills")
manifest = (hermes / ".bundled_manifest").read_text() if (hermes / ".bundled_manifest").exists() else ""
bundled = {l.split(":")[0] for l in manifest.splitlines() if ":" in l}
for p in hermes.rglob("SKILL.md"):
    if any(part.startswith(".") for part in p.relative_to(hermes).parts):
        continue
    if p.parent.name not in bundled:
        problems.append(f"Гермес: собственный навык вне общей папки: {p.parent}")
cfg = Path("/root/.hermes/config.yaml").read_text()
if str(SHARED) not in cfg:
    problems.append("Гермес: external_dirs не указывает на общую папку")

st = subprocess.run(["git", "-C", str(SHARED), "status", "--porcelain"], capture_output=True, text=True)
if st.stdout.strip():
    problems.append("неотправленные в историю правки в общей папке:\n  " + st.stdout.strip().replace("\n", "\n  "))

# Зафиксированный формат пина B3 (решение Михаила 22.11): печать правил, шрифты, эталон 774
ap = Path("/root/Claude/сontent-factory/pinterest-autopilot")
t = subprocess.run(["uv", "run", "--no-project", "--with", "pillow", "python", str(ap / "tools/test_pin_layout.py")],
                   capture_output=True, text=True, cwd=ap)
if t.returncode != 0:
    problems.append("формат пина B3 нарушен (tools/test_pin_layout.py):\n  " + (t.stdout + t.stderr).strip().replace("\n", "\n  "))

print(f"Навыков в общей папке: {len(names)}")
if problems:
    print("ПРОБЛЕМЫ:"); [print(" -", x) for x in problems]; sys.exit(1)
print("OK: все навыки в одном месте, у агентов только ссылки, история чистая.")
