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
PREACHY_TONE_RE = re.compile(RULES["preachy_tone_regex"], re.I)
VAGUE_CLICKBAIT_RE = re.compile(RULES["vague_clickbait_regex"], re.I)
CLUSTER3_MONEY_LEAK_RE = re.compile(RULES["cluster3_money_leak_regex"], re.I)


def split_sentences_with_punct(text):
    return [s.strip() for s in re.findall(r"[^.!?]+[.!?]?", text.strip()) if re.search(r"[а-яёa-z0-9]", s, re.I)]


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
    if "*" in cta:
        return "cta_screen: запрещены звёздочки"
    return None


def validate_caption_cta(p6: str) -> str | None:
    p6 = str(p6 or "").strip()
    if re.match(r"^\d", p6):
        return "6-й абзац должен быть без номера"
    if "*" in p6:
        return "в 6-м абзаце запрещены звёздочки (*)"
    if re.search(r"gid_miniprodukt|\.pdf(?![а-яё])", p6, re.I):
        return "в 6-м абзаце запрещено упоминать .pdf или Gid_miniprodukt"
    prefix = RULES["caption_cta_prefix"]
    if not p6.startswith(prefix) or len(p6) <= len(prefix) + 3:
        return f"6-й абзац должен начинаться с «{prefix} ...» и содержать адаптированный хвост"
    tail = p6[len(prefix):].strip()
    if HOOK_FORBIDDEN_RE.search(tail):
        return "в хвосте 6-го абзаца запрещённый инфобизовый сленг"
    return None


def validate_hook_fields(item):
    hook = str(item.get("hook_screen") or item.get("hook") or "").strip()
    hi = str(item.get("highlight") or "").strip()
    cta = str(item.get("cta_screen") or "").strip()
    cluster = str(item.get("cluster") or item.get("stream") or "").strip()
    errors = []
    if not HOOK_MIN <= len(hook.split()) <= HOOK_MAX:
        errors.append(f"hook_screen: требуется {HOOK_MIN}–{HOOK_MAX} слов (сейчас {len(hook.split())})")
    sents = split_sentences_with_punct(hook)
    if len(sents) != RULES["hook_sentences"] or sentence_count(hook) != RULES["hook_sentences"]:
        errors.append("hook_screen: нужны ровно два коротких разговорных предложения")
    else:
        min_sw = RULES.get("hook_sentence_min_words", 4)
        if any(len(s.split()) < min_sw for s in sents):
            errors.append(f"hook_screen: каждое предложение должно быть минимум {min_sw} слов")
        if sents[0].endswith("?") and sents[1].endswith("?"):
            errors.append("hook_screen: запрещены два вопроса подряд")
        if not re.search(RULES["s1_context_regex"], sents[0], re.I):
            errors.append("hook_screen: в 1-м предложении нужен чёткий предмет разговора по одному из 4 кластеров")
    if "*" in hook:
        errors.append("hook_screen: запрещены звёздочки (*)")
    if not re.search(RULES["cluster_context_regex"], hook, re.I):
        errors.append("hook_screen: отсутствует тема из 4 кластеров")
    if re.search(RULES["unmasked_money_regex"], hook, re.I):
        errors.append("hook_screen: запрещены прямые слова деньги/доход/заработок")
    if "кластер 3" in cluster.lower():
        m_c3 = CLUSTER3_MONEY_LEAK_RE.search(hook)
        if m_c3:
            errors.append(f"Кластер 3: запрещено приплетать заработок/клиентов/бизнес («{m_c3.group(0)}»)")
    if HOOK_FORBIDDEN_RE.search(hook):
        errors.append("hook_screen: запрещённый инфобизовый сленг")
    if PREACHY_TONE_RE.search(hook):
        errors.append("hook_screen: запрещён поучительный тон")
    if VAGUE_CLICKBAIT_RE.search(hook):
        errors.append("hook_screen: запрещён туманный кликбейт")
    if not hi or hook.count(hi) != 1 or hook.startswith(hi):
        errors.append("highlight: требуется одно вхождение вне начала хука")
    if not RULES["highlight_min_words"] <= len(hi.split()) <= RULES["highlight_max_words"]:
        errors.append("highlight: неверная длина")
    if re.match(r"^но(?![а-яё])", hi, re.I):
        errors.append("highlight: не начинай с союза «но»")
    if HIGHLIGHT_BANNED_RE.search(hi) or re.search(r"^[.,!?:;—\-«»\"'\s]|[.,!?:;—\-«»\"'\s]$", hi):
        errors.append("highlight: штамп или знаки по краям")
    err = validate_cta_screen(cta)
    if err:
        errors.append(err)
    return errors


def topic_anchor(text):
    normalized = " ".join(text.casefold().split())
    for anchor in sorted(RULES["safe_topic_anchors"], key=len, reverse=True):
        if anchor.casefold() in normalized:
            return anchor.casefold()
    m = re.search(RULES["cluster_context_regex"], normalized, re.I)
    return m.group(0).casefold() if m else ""


def money_anchor(text):
    return topic_anchor(text)


def starting_word(text):
    m = re.search(r"[а-яёa-z0-9]+", str(text or "").casefold())
    return m.group(0) if m else ""


def anchor_rotation_errors(items):
    errors = {}
    win = RULES["anchor_window"]
    max_r = RULES["anchor_max_repeats"]
    for idx, row in enumerate(items):
        key = topic_anchor(str(row.get("hook_screen") or row.get("hook") or ""))
        if not key:
            continue
        start = max(0, idx - win + 1)
        count = sum(topic_anchor(str(r.get("hook_screen") or r.get("hook") or "")) == key for r in items[start:idx + 1])
        if count > max_r:
            errors[idx] = [f"якорь темы «{key}» повторён чаще лимита ({max_r} на {win} хуков)"]
    return errors


def start_word_rotation_errors(items):
    errors = {}
    win = RULES.get("start_word_window", 10)
    max_r = RULES.get("start_word_max_repeats", 2)
    for idx, row in enumerate(items):
        w = starting_word(str(row.get("hook_screen") or row.get("hook") or ""))
        if not w:
            continue
        start = max(0, idx - win + 1)
        count = sum(starting_word(str(r.get("hook_screen") or r.get("hook") or "")) == w for r in items[start:idx + 1])
        if count > max_r:
            errors[idx] = [f"клонированное начало «{w}» (максимум {max_r} на {win} хуков)"]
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
