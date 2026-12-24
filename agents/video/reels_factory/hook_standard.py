"""Executable consumer of the only Reels standard; no fallback rules."""
import json
import os
import re
from pathlib import Path

MASTER_PATH = Path(os.environ.get("HOOK_ENGINEERING_PATH", "/root/Claude/shared-skills/huki/HOOK_ENGINEERING.md"))

def load_master():
    return MASTER_PATH.read_text(encoding="utf-8")

match = re.search(r"```json hook-contract\s*\n(.*?)\n```", load_master(), re.S)
if not match:
    raise RuntimeError(f"Missing hook-contract in {MASTER_PATH}")
RULES = json.loads(match.group(1))
HOOK_MIN = RULES["hook_min_words"]
HOOK_MAX = RULES["hook_max_words"]
CTA_MAX = RULES["cta_max_words"]
CRITIC_MIN = RULES["critic_min_score"]
DEFAULT_CTA_SCREEN = RULES["default_cta"]
HIGHLIGHT_BANNED_RE = re.compile(RULES["highlight_banned_regex"], re.I)
HOOK_FORBIDDEN_RE = re.compile(RULES["forbidden_regex"], re.I)


def sentence_count(text):
    return len([p for p in re.split(r"[.!?]+(?:\s+|$)", text.strip()) if p.strip()])


def validate_cta_screen(cta):
    cta = str(cta or "").strip()
    if not cta or len(cta.split()) > CTA_MAX:
        return f"cta_screen: требуется от 1 до {CTA_MAX} слов"
    if not re.search(r"\b" + re.escape(RULES["cta_required_phrase"]) + r"\b", cta, re.I):
        return "cta_screen должен содержать «в описании»"
    if re.search(r'[«»"\']|пиши|напиши|кодов|коммент|первый|сч[её]т|честно|\.pdf', cta, re.I):
        return "cta_screen: запрещены кодовые слова, кавычки, «пиши» и .pdf"
    if HOOK_FORBIDDEN_RE.search(cta):
        return "cta_screen: запрещённый словарь"
    return None


def validate_hook_fields(item):
    hook = str(item.get("hook_screen") or item.get("hook") or "").strip()
    hi = str(item.get("highlight") or "").strip()
    cta = str(item.get("cta_screen") or "").strip()
    errors = []
    if not HOOK_MIN <= len(hook.split()) <= HOOK_MAX:
        errors.append(f"hook_screen: требуется {HOOK_MIN}–{HOOK_MAX} слов")
    if sentence_count(hook) != RULES["hook_sentences"]:
        errors.append("hook_screen: нужны две короткие разговорные фразы")
    if not re.search(RULES["online_anchor_regex"], hook, re.I):
        errors.append("hook_screen: нет онлайн-якоря")
    if not re.search(RULES["financial_anchor_regex"], hook, re.I):
        errors.append("hook_screen: нет финансового якоря")
    if re.search(RULES["unmasked_money_regex"], hook, re.I):
        errors.append("hook_screen: открытый финансовый триггер")
    if HOOK_FORBIDDEN_RE.search(hook):
        errors.append("hook_screen: запрещённый словарь")
    if not hi or hook.count(hi) != 1 or hook.startswith(hi):
        errors.append("highlight: требуется одно вхождение вне начала хука")
    if not RULES["highlight_min_words"] <= len(hi.split()) <= RULES["highlight_max_words"]:
        errors.append("highlight: неверная длина")
    if HIGHLIGHT_BANNED_RE.search(hi) or re.search(r"^[.,!?:;—\-«»\"'\s]|[.,!?:;—\-«»\"'\s]$", hi):
        errors.append("highlight: штамп или знаки по краям")
    err = validate_cta_screen(cta)
    if err:
        errors.append(err)
    return errors


def money_anchor(text):
    normalized = " ".join(text.casefold().split())
    # Count concrete expressions, not whole money-word families.
    for anchor in sorted(RULES["safe_money_anchors"], key=len, reverse=True):
        if anchor.casefold() in normalized:
            return anchor.casefold()
    m = re.search(RULES["financial_anchor_regex"], normalized, re.I)
    online = re.search(RULES["online_anchor_regex"], normalized, re.I)
    return (m.group(0) + " " + online.group(0)) if m and online else ""


def anchor_rotation_errors(items):
    errors = {}
    for idx, row in enumerate(items):
        key = money_anchor(str(row.get("hook_screen") or row.get("hook") or ""))
        if not key:
            continue
        start = max(0, idx - RULES["anchor_window"] + 1)
        count = sum(money_anchor(str(r.get("hook_screen") or r.get("hook") or "")) == key for r in items[start:idx + 1])
        if count > RULES["anchor_max_repeats"]:
            errors[idx] = [f"финансовый якорь «{key}» повторён чаще лимита мастера"]
    return errors


def validate_critic(report, with_caption=True):
    if not isinstance(report, dict):
        return ["нет Critic-отчёта"]
    keys = ("c1_clarity", "c2_contrast", "c3_open_loop", "c4_kitchen_speech", "c5_highlight_caption")
    scores = [report.get(k) for k in keys]
    if any(type(s) is not int or not 0 <= s <= 2 for s in scores):
        return ["Critic: каждый критерий должен быть целым от 0 до 2"]
    total = report.get("total")
    if type(total) is not int or total != sum(scores) or total < CRITIC_MIN:
        return ["Critic: сумма критериев не совпадает с total или ниже порога мастера"]
    flags = ["case_ok", "leak_ok"] + (["caption_no_steps_ok"] if with_caption else [])
    if any(report.get(k) is not True for k in flags):
        return ["Critic: не приняты падежи, интрига или отсутствие шагов в описании"]
    return []
