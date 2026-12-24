#!/usr/bin/env python3
"""Two-step batch generator for faceless Instagram Reels (hooks + 6-paragraph captions)."""
import argparse
import json
import random
import re
import subprocess
import os
import tempfile
import urllib.request
from pathlib import Path

from hook_queue import hooks_lock, import_candidates, load_json_list, save_json_shared
from hook_standard import (RULES, HOOK_MIN, HOOK_MAX, CTA_MAX, CRITIC_MIN,
    DEFAULT_CTA_SCREEN, HIGHLIGHT_BANNED_RE, HOOK_FORBIDDEN_RE,
    validate_cta_screen, validate_hook_fields, anchor_rotation_errors,
    money_anchor, load_master, validate_critic)

ROOT = Path(__file__).resolve().parent
PROMPT_HOOKS = ROOT / "prompt_hooks.md"
SKILL_MD = ROOT / ".agent" / "skills" / "faceless-reels-pipeline" / "SKILL.md"
PROMPT_CAPTIONS = ROOT / "prompt_captions.md"
APPROVED_JSON = ROOT / "approved_hooks.json"
LEGACY_APPROVED_JSON = ROOT / "approved_hooks_legacy.json"
HOOK_ENGINEERING_MD = Path("/root/Claude/shared-skills/huki/HOOK_ENGINEERING.md")
CANDIDATES_JSON = ROOT / "candidate_hooks.json"
REJECTED_JSON = ROOT / "rejected_hooks.json"
SMAGIN_MINI_ENV = Path("/etc/smagin-mini/env")
PUBLIKATOR_CFG = Path("/root/.config/publikator.json")
MINI_APP_HOOKS_URL = "https://pult.smaginlab.ru/?tab=hooks"
CAPTIONS_DIR = ROOT / "output" / "captions"
CODEX_BIN = "/root/.local/bin/codex"

STOP_PATHS = (
    Path("/root/Claude/shared-skills/kontent-prodyuser/references/stop-slova-instagram.tsv"),
    Path("/root/Claude/shared-skills/huki/references/stop-slova-instagram.tsv"),
)

BANNED_PHRASES = (
    r"светить\s+лицом",
    r"пустые\s+заметки",
    r"открываешь\s+заметки",
    r"выходить\s+на\s+камеру",
    r"теорию\s+про\s+запас",
    r"широкие\s+и\s+модные\s+ниши",
    r"бытов(?:ые|ых|ым|ыми|ую|ой|ая)\s+задач\w*",
    r"бесплатн\w*",
    r"сух(?:ой|им|ого|ому)\s+файл\w*",
    r"(?:чуж(?:ие|их|им)\s+)?бол[ьиеяю]\b",
    r"затык\w*",
    r"после\s+смены",
    r"в\s+современном\s+мире",
    r"секрет\s+успеха",
    r"уникальная\s+методика",
    r"личный\s+бренд",
    r"давайте\s+разбер[её]мся",
    r"\bхук(?:а|и|ов|у|ом|е)?\b",
    r"\bсценар(?:ий|ия|ию|ием|ии|иев)\b",
    r"запуск\s+первого\s+продукта",
    r"ты\s+каждый\s+день\s+решаешь",
    r"многие\s+думают",
    r"gid_miniprodukt",
)

SMYSLY_FORBIDDEN = (
    r"\bбот(?:а|ы|у|ов|ом|е)?\b",
    r"промпт\w*",
    r"нейросет\w*",
    r"монтаж\w*",
    r"алгоритм\w*",
    r"охват\w*",
    r"\bmode\b",
    r"\bсмыслы\b",
    r"\bтехничка\b",
)

VECHER_RE = re.compile(r"(?:за\s+(?:один\s+)?вечер\w*|одного\s+вечера)", re.I)
WEAK_CONSTR_RE = re.compile(r"\bможно\s+(?:собрать|подготовить)\b", re.I)
WATER_CLICHE_RE = (
    re.compile(r"\bодн[ауой]\s+(?:вещь|деталь)\b", re.I),
    re.compile(r"\b(?:2|две|3|три)\s+детал[ией]\b", re.I),
    re.compile(r"по\s+этому\s+(?:правилу|признаку)", re.I),
    re.compile(r"\bпроверь\s+(?:их|свои)\b", re.I),
    re.compile(r"\bначни\s+отсюда\b", re.I),
    re.compile(r"с\s+другой\s+формулировки", re.I),
    re.compile(r"\bуспех[ауом]?\b", re.I),
    re.compile(r"\bразвити[еяюем]\b", re.I),
)

HOOK_UNCERTAIN_RE = (
    re.compile(r"\bможет\s+хватить\b", re.I),
    re.compile(r"\bможно\s+(?:собрать|подготовить)\b", re.I),
    re.compile(r"\bможет\b", re.I),
    re.compile(r"\bможно\b", re.I),
    re.compile(r"планируешь\s+большой\s+курс", re.I),
)

HOOK_STYLE_RULES = (
    "Строго запрещены канцелярит и пассивный залог: «спрятана идея», «лицо скрыто», "
    "«гайд выбирают», «покажи пользу». Назови того, кто действует, и скажи, что он делает. "
    "Пиши простыми глаголами, как сказал бы человеку в разговоре.\n"
    "Строго запрещены инфобизнес-хвосты во втором предложении: «разберём пример», "
    "«найдёшь ниже», «смотри ниже», «разберём структуру» и любые обещания разобрать "
    "что-то дальше. Второе предложение даёт конкретный поворот и сохраняет открытую петлю без ответа и шагов решения."
)

HOOK_STYLE_BANS_RE = re.compile(
    r"\b(?:спрятана\s+идея|лицо\s+скрыто|гайд\s+выбирают|покажи\s+пользу|"
    r"разбер[её]м\s+(?:пример|структуру)|найд[её]шь\s+ниже|смотри\s+ниже|"
    r"что\s+ты\s+упускаешь|прячется\s+подвох|о\s+котором\s+(?:обычно\s+)?молчат|"
    r"давай\s+проверим|перечитать\s+(?:этот\s+)?список|один\s+вопрос\s+заставит|что\s+изменится\s+за)\b",
    re.I,
)


def load_stop_patterns():
    tsv = next((p for p in STOP_PATHS if p.is_file()), None)
    if not tsv:
        raise FileNotFoundError("stop-slova-instagram.tsv not found")
    patterns = []
    for raw in tsv.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        col = line.split("\t", 1)[0].strip()
        if col:
            patterns.append(re.compile(rf"(?<!\w)(?:{col})(?!\w)", re.I))
    return patterns, tsv


def load_approved_db() -> list[dict]:
    if not APPROVED_JSON.is_file():
        raise FileNotFoundError(f"{APPROVED_JSON} not found")
    return json.loads(APPROVED_JSON.read_text(encoding="utf-8"))


GLUE_WORDS = {
    "чтобы", "нужно", "если", "через", "тебе", "люди", "людям", "просто", "один",
    "одна", "одно", "одного", "одной", "будет", "когда", "чтоб", "этого", "этом",
    "этой", "этот", "свой", "свои", "твои", "твой", "твоя", "твоё", "для", "без",
    "под", "над", "про", "при", "или", "как", "что", "это", "все", "уже", "ещё",
    "даже", "только", "пока", "тебя", "себя", "тебе", "можно", "может", "него",
}


def normalize_hook_words(text: str) -> list[str]:
    return re.findall(r"[а-яёa-z0-9]+", str(text or "").lower())


def content_words(text: str) -> set[str]:
    return {w for w in normalize_hook_words(text) if len(w) >= 4 and w not in GLUE_WORDS}


def find_hook_collision(hook: str, existing_rows: list[dict]) -> str | None:
    norm_new = " ".join(normalize_hook_words(hook))
    cw_new = content_words(hook)
    for row in existing_rows:
        old_hook = str(row.get("hook") or "").strip()
        if not old_hook:
            continue
        if " ".join(normalize_hook_words(old_hook)) == norm_new:
            return f"дубль существующего хука: «{old_hook}»"
        cw_old = content_words(old_hook)
        if cw_new and cw_old:
            inter = len(cw_new & cw_old)
            union = len(cw_new | cw_old)
            if inter >= 4 or (union > 0 and inter / union >= 0.55):
                return f"сильное пересечение с хуком «{old_hook}»"
    return None


def select_approved_hooks(count: int, mode: str, explicit_ids: list[int] | None = None) -> tuple[list[dict], list[int]]:
    db = load_approved_db()
    if explicit_ids:
        by_id = {int(r["id"]): r for r in db}
        selected = []
        for aid in explicit_ids:
            if aid not in by_id:
                raise RuntimeError(f"Утверждённый хук id={aid} не найден в {APPROVED_JSON}")
            selected.append(by_id[aid])
    else:
        avail = [r for r in db if r.get("mode") == mode and not r.get("used") and not validate_hook_fields(r)]
        if len(avail) < count:
            raise RuntimeError(
                f"Недостаточно неиспользованных утверждённых хуков в режиме {mode}: "
                f"нужно {count}, доступно {len(avail)} (в {APPROVED_JSON})."
            )
        selected = avail[:count]
    used_ids = [int(r["id"]) for r in selected]
    hooks = [
        {**r, "id": i, "approved_id": int(r["id"]), "hook": r.get("hook_screen") or r["hook"], "cta_screen": r.get("cta_screen") or DEFAULT_CTA_SCREEN}
        for i, r in enumerate(selected, 1)
    ]
    return hooks, used_ids


def mark_approved_used(used_ids: list[int]):
    id_set = set(used_ids)
    with hooks_lock(ROOT):
        db = load_approved_db()
        for row in db:
            if int(row["id"]) in id_set:
                row["used"] = True
        save_json_shared(APPROVED_JSON, db)


def check_text_clean(text: str, stop_patterns, mode: str, check_stopwords: bool = True):
    errors = []
    if check_stopwords:
        for pat in stop_patterns:
            m = pat.search(text)
            if m:
                errors.append(f"стоп-слово «{m.group(0)}»")
    for pat in BANNED_PHRASES:
        m = re.search(pat, text, re.I)
        if m:
            errors.append(f"запрещённая фраза «{m.group(0)}»")
    if mode == "СМЫСЛЫ":
        for pat in SMYSLY_FORBIDDEN:
            m = re.search(pat, text, re.I)
            if m:
                errors.append(f"запрещено в режиме СМЫСЛЫ: «{m.group(0)}»")
    return errors


def ending_signature(hook: str) -> tuple[str, str]:
    clean = re.sub(r"[.!?\s]+$", "", hook.strip().lower())
    words = re.findall(r"[а-яёa-z0-9]+", clean)
    tail3 = " ".join(words[-3:]) if len(words) >= 3 else " ".join(words)
    dash_prefix = ""
    if "—" in clean:
        after_dash = clean.rsplit("—", 1)[1].strip()
        dw = re.findall(r"[а-яёa-z0-9]+", after_dash)
        dash_prefix = " ".join(dw[:2])
    elif "," in clean:
        after_comma = clean.rsplit(",", 1)[1].strip()
        cw = re.findall(r"[а-яёa-z0-9]+", after_comma)
        dash_prefix = " ".join(cw[:2])
    return dash_prefix, tail3


CTA_VARIANTS = [
    "Как это устроено — в описании",
    "Весь маршрут — в описании",
    "Пошаговый разбор — в описании",
    "Как начать — в описании",
    "С чего начать — в описании",
]


def normalize_cta_screen(cta: str, idx: int = 0) -> str:
    s = str(cta or "").strip()
    return s if not validate_cta_screen(s) else CTA_VARIANTS[idx % len(CTA_VARIANTS)]


def classify_money_anchor(hook: str) -> str:
    return money_anchor(hook)


KSU_ARCHETYPES = [
    (
        "Бунтарь",
        [
            "R01 «Как же бесит / достало [X]. Вот что вместо этого»",
            "День 6 · R12 «Главная ошибка (Ф2, R12)»",
            "День 7 · Ф2→Ф4 «Ошибка + разворот без слива ответа»",
        ],
    ),
    (
        "Детектив",
        [
            "День 4 · R02 «Хитрый способ (R02)»",
            "День 12 · «Никто не рассказывает об этом (Ф4)»",
        ],
    ),
    (
        "Предсказатель",
        [
            "R09 «Платят не за [X], а за [Y] (R09)»",
            "День 3 · R25 «Сравнение VS (Ф5, R25)»",
        ],
    ),
    (
        "Экспериментатор",
        [
            "День 11 · «Я попробовал — честный опыт без выдуманных цифр»",
            "День 13 · R30 «До / После (R30)»",
        ],
    ),
    (
        "Учитель-рычаг",
        [
            "День 10 · R05/R16 «Без этого и всё равно результат»",
            "День 14 · R17 «Если бы я начинал с нуля (R17)»",
            "День 5 · R06 «Подборка / список (R06)»",
        ],
    ),
    (
        "Фокусник",
        [
            "День 8 · R10 «Предупреждаю (Ф2, R10)»",
            "День 9 · R33 «Представь, что будет (R33)»",
        ],
    ),
]
KSU_MECHANICS_14 = [f"{arch} · {m}" for arch, mechs in KSU_ARCHETYPES for m in mechs]


def validate_hook_item(item: dict, stop_patterns, mode: str, from_approved: bool, require_reasoning: bool = False, check_stopwords: bool = False):
    errors = []
    hook = str(item.get("hook_screen") or item.get("hook") or "").strip()
    hi = str(item.get("highlight") or "").strip()
    cta = str(item.get("cta_screen") or "").strip()
    if not hook or not hi:
        return ["пустой hook_screen или highlight"]
    if hook.count(hi) != 1:
        errors.append("highlight должен входить в hook_screen ровно 1 раз")
    errors.extend(validate_hook_fields(dict(item, hook_screen=hook, highlight=hi, cta_screen=cta)))
    pos_hi = hook.find(hi)
    if pos_hi == 0 or (pos_hi > 0 and len(hook[:pos_hi].split()) < 2):
        errors.append("highlight не должен стоять в самом начале первого предложения (поставь его на контраст или вторую часть хука)")
    if re.match(r"^[.,!?:;—\-«»\"'\s]|[.,!?:;—\-«»\"'\s]$", hi):
        errors.append("highlight не должен содержать знаков препинания на концах")
    hw = len(hi.split())
    if not RULES["highlight_min_words"] <= hw <= RULES["highlight_max_words"]:
        errors.append(f"highlight: длина по мастер-стандарту (сейчас {hw})")
    if HIGHLIGHT_BANNED_RE.search(hi):
        errors.append(f"запрещено подсвечивать безликий штамп в highlight («{hi}»)")
    words = len(hook.split())
    if not HOOK_MIN <= words <= HOOK_MAX:
        errors.append(f"длина хука {words} слов (строго нужно {HOOK_MIN}–{HOOK_MAX} слов)")
    m_forb = HOOK_FORBIDDEN_RE.search(hook)
    if m_forb:
        errors.append(f"запрещённое слово в hook_screen: «{m_forb.group(0)}»")
    if not re.search(r"\b(?:в\s+интернете|из\s+интернета|в\s+сети|из\s+сети|онлайн)\b", hook, re.I):
        errors.append("в hook_screen отсутствует обязательный онлайн-якорь (в интернете / в сети / из интернета / онлайн)")
    has_masked_money = re.search(r"д\*ньг\w*|д\*нег|з\*работ\w*|з\*рабат\w*|д\*ход\w*|оплат\w*|перевод\w*", hook, re.I)
    if not has_masked_money:
        errors.append("в hook_screen отсутствует финансовый якорь с маскировкой (д*ньги / з*работок / д*ход / первые оплаты / переводы)")
    m_unmasked = re.search(r"(?<![а-яё\*])(?:деньг\w*|денег|доход\w*|заработ\w*|зарабат\w*)(?![а-яё])", hook, re.I)
    if m_unmasked:
        errors.append(f"открытый триггер Instagram запрещён — замаскируй звёздочкой или замени на «первые оплаты»: «{m_unmasked.group(0)}»")
    m_coach = re.search(
        r"не\s+жди\s+уверенности|сохрани\s+три\s+шага|начни\s+с\s+малого|"
        r"бытов\w+\s+заминк\w*|без\s+лишней\s+сцены|проверк\w*\s+иде\w*|"
        r"собрать\s+заметки|разбор\w*\s+заметок|цифров\w+\s+продукт\w*|пока\s+ты\s+твердишь|ни\s+рубля|предложи\w*\s+(?:свою\s+)?помощь|для\s+д\*ньги|самостоятельн\w+\s+вещ\w*|погоня\s+(?:за\s+\S+\s+)?тормозит",
        hook, re.I,
    )
    if m_coach:
        errors.append(f"запрещённый коучинг/канцелярит в hook_screen: «{m_coach.group(0)}»")
    if not cta:
        errors.append("пустой cta_screen")
    else:
        cw = len(cta.split())
        if cw > CTA_MAX:
            errors.append(f"cta_screen слишком длинный: {cw} слов (максимум {CTA_MAX})")
        if re.search(r"gid_miniprodukt|\.pdf\b", cta, re.I):
            errors.append("в cta_screen запрещено упоминать .pdf или Gid_miniprodukt")
        if re.search(r'[«»"\']|пиши|напиши|кодов|коммент|первый|сч[её]т|честно', cta, re.I):
            errors.append("в cta_screen запрещены кодовые слова, кавычки и слово «пиши» — только отсылка к описанию")
        if validate_cta_screen(cta):
            errors.append("cta_screen должен быть отсылкой к описанию (содержать слово «в описании»)")
    for pat in HOOK_UNCERTAIN_RE:
        m_u = pat.search(hook)
        if m_u:
            errors.append(f"запрещённое слово-костыль в hook_screen: «{m_u.group(0)}»")
    m_sb = HOOK_STYLE_BANS_RE.search(hook)
    if m_sb:
        errors.append(f"запрещённый канцелярит/хвост в hook_screen: «{m_sb.group(0)}»")
    for pat in WATER_CLICHE_RE:
        m_w = pat.search(hook)
        if m_w:
            errors.append(f"запрещённая вода/штамп в hook_screen: «{m_w.group(0)}»")
    errors.extend(check_text_clean(hook, stop_patterns, mode, check_stopwords=check_stopwords))
    return errors


def validate_hooks_batch(items: list[dict], stop_patterns, mode: str, require_reasoning: bool = False, check_stopwords: bool = False, existing_rows: list[dict] | None = None) -> dict[int, list[str]]:
    """Validate every hook item (16-25 words, cta_screen <= 6 words, anchor rotation <= 2/15, anti-cliche highlight, duplicates)."""
    bad = {}
    seen_tails = set()
    rotation_errors = anchor_rotation_errors(items)
    for idx, item in enumerate(items):
        errs = validate_hook_item(item, stop_patterns, mode, from_approved=False, require_reasoning=require_reasoning, check_stopwords=check_stopwords)
        hook = str(item.get("hook_screen") or item.get("hook") or "").strip()
        errs.extend(rotation_errors.get(idx, []))
        if existing_rows:
            coll = find_hook_collision(hook, existing_rows)
            if coll:
                errs.append(coll)
        _, tail3 = ending_signature(hook)
        if tail3:
            if tail3 in seen_tails:
                errs.append(f"одинаковые финальные слова в пачке («{tail3}»)")
            else:
                seen_tails.add(tail3)
        if errs:
            bad[idx] = errs
    return bad


def validate_caption_item(paragraphs, stop_patterns, mode: str):
    errors = []
    if not isinstance(paragraphs, list) or len(paragraphs) != RULES["caption_paragraphs"]:
        return [f"должно быть ровно {RULES['caption_paragraphs']} абзацев (сейчас {len(paragraphs) if isinstance(paragraphs, list) else type(paragraphs).__name__})"]
    for i in range(5):
        p = str(paragraphs[i] or "").strip()
        if not re.match(rf"^{i + 1}\.\s+\S", p):
            errors.append(f"абзац {i + 1} должен начинаться с «{i + 1}. »")
    p6 = str(paragraphs[5] or "").strip()
    if re.match(r"^\d", p6):
        errors.append("6-й абзац должен быть без номера")
    if p6 != RULES["caption_cta"]:
        errors.append("6-й абзац должен дословно совпадать с CTA мастер-стандарта")
    p5 = str(paragraphs[4] or "").strip()
    if re.search(r"пока\s+(?:ты\s+)?жд[её]шь\s+(?:подходящего|идеального)\s+момента", p5, re.I):
        errors.append("шаблонный 5-й абзац «Пока ждёшь подходящего/идеального момента...»")
    full = "\n\n".join(str(x) for x in paragraphs)
    if re.search(r"gid_miniprodukt|\bpdf\b|\.pdf\b", full, re.I):
        errors.append("запрещено упоминать Gid_miniprodukt.pdf или любые .pdf")
    if re.search(r"разбор\w*\s+заметок|проверк\w*\s+иде\w*|цифров\w+\s+продукт\w*|предлож\w*\s+(?:человеку\s+)?(?:свою\s+)?помощь|фриланс|консультац|выбер\w+\s+задачу|собер\w+\s+инструкци|ид[иё]\w*\s+по\s+этапам|для\s+д\*ньги|самостоятельн\w+\s+вещ\w*|погоня\s+(?:за\s+\S+\s+)?тормозит", full, re.I):
        errors.append("в описании запрещена вода про «разбор заметок», «проверку идеи» и «цифровой продукт»")
    if HOOK_FORBIDDEN_RE.search(full):
        errors.append("caption: запрещённый словарь мастер-стандарта")
    if re.search(RULES["solution_steps_regex"], full, re.I):
        errors.append("caption: запрещено раскрывать шаги решения")
    p15 = "\n\n".join(str(x) for x in paragraphs[:5])
    m_cap_trig = re.search(r"(?<![а-яё\*])(?:деньг\w*|денег|доход\w*|заработ\w*|зарабат\w*)(?![а-яё])", p15, re.I)
    if m_cap_trig:
        errors.append(f"в абзацах 1–5 открытый триггер Instagram — замаскируй звёздочкой или замени на «первые оплаты»: «{m_cap_trig.group(0)}»")
    errors.extend(check_text_clean(full, stop_patterns, mode, check_stopwords=False))
    return errors


def run_codex_json(model: str, effort: str, prompt: str, schema: dict) -> dict:
    with tempfile.TemporaryDirectory(prefix="rf_codex_", dir="/tmp") as td:
        td_path = Path(td)
        schema_path = td_path / "schema.json"
        out_path = td_path / "out.json"
        schema_path.write_text(json.dumps(schema, ensure_ascii=False, indent=2), encoding="utf-8")
        cmd = [
            CODEX_BIN, "exec", "--skip-git-repo-check",
            "-C", str(td_path), "-s", "read-only",
            "-m", model, "-c", f'model_reasoning_effort="{effort}"',
            "--output-schema", str(schema_path),
            "-o", str(out_path), "-",
        ]
        res = subprocess.run(cmd, input=prompt, capture_output=True, text=True, timeout=300)
        if res.returncode != 0 or not out_path.is_file():
            raise RuntimeError(f"Codex {model} failed rc={res.returncode}: {(res.stderr or res.stdout)[-600:]}")
        return json.loads(out_path.read_text(encoding="utf-8"))


def hooks_schema(n: int) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "minItems": n,
                "maxItems": n,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "angle", "hook_screen", "highlight", "cta_screen"],
                    "properties": {
                        "id": {"type": "integer"},
                        "angle": {"type": "string"},
                        "hook_screen": {"type": "string"},
                        "highlight": {"type": "string"},
                        "cta_screen": {"type": "string"},
                    },
                },
            }
        },
    }


def captions_schema(n: int) -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "minItems": n,
                "maxItems": n,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": ["id", "caption"],
                    "properties": {
                        "id": {"type": "integer"},
                        "caption": {"type": "string"},
                    },
                },
            }
        },
    }


def split_caption(caption_str: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", str(caption_str or "").strip()) if p.strip()]


def load_skill_hook_rules() -> str:
    return load_master()


def sample_approved_examples(mode: str, total: int = 10) -> list[dict]:
    rows = [r for r in load_json_list(APPROVED_JSON) if r.get("hook") and not validate_hook_fields(r)]
    by_id = {int(r["id"]): r for r in rows}
    preferred_ids = (
        (38, 39, 42, 43, 45, 56, 58, 60, 63, 70)
        if mode == "ТЕХНИЧКА"
        else (56, 57, 58, 60, 62, 63, 70, 51, 53, 54)
    )
    chosen = [by_id[aid] for aid in preferred_ids if aid in by_id]
    remaining = [r for r in reversed(rows) if r not in chosen]
    remaining.sort(key=lambda r: r.get("mode") != mode)
    return (chosen + remaining)[:total]


def build_candidates_prompt(
    count: int,
    mode: str,
    theme: str,
    approved_examples: list[dict],
    rejected_recent: list[dict],
    avoid_rows: list[dict],
    source_rules: str | None = None,
) -> str:
    return (load_master() + "\n\n" + PROMPT_HOOKS.read_text(encoding="utf-8")
            + f"\nКоличество: {count}; режим: {mode}; фокус: {theme}."
            + "\nИсторические примеры не отменяют текущий мастер-стандарт.")


def _generate_hooks_chunk(*args, **kwargs):
    raise RuntimeError("ИИ-генерация новых хуков на сервере отключена.")


def collect_recent_hooks(limit: int = 45) -> list[str]:
    seen = set()
    out = []
    for path in (APPROVED_JSON, LEGACY_APPROVED_JSON, CANDIDATES_JSON, REJECTED_JSON):
        for row in reversed(load_json_list(path)):
            if not isinstance(row, dict):
                continue
            txt = str(row.get("hook_screen") or row.get("hook") or "").strip()
            key = txt.lower()
            if txt and key not in seen:
                seen.add(key)
                out.append(txt)
            if len(out) >= limit:
                return out
    return out


SAFE_MONEY_ANCHORS = RULES["safe_money_anchors"]


def load_hook_engineering() -> str:
    return load_master()


def critic_schema(n: int, with_caption: bool = False) -> dict:
    req = ["id", "c1_clarity", "c2_contrast", "c3_open_loop", "c4_kitchen_speech", "c5_highlight_caption", "total", "case_ok", "leak_ok", "issues"]
    props = {
        "id": {"type": "integer"},
        "c1_clarity": {"type": "integer"},
        "c2_contrast": {"type": "integer"},
        "c3_open_loop": {"type": "integer"},
        "c4_kitchen_speech": {"type": "integer"},
        "c5_highlight_caption": {"type": "integer"},
        "total": {"type": "integer"},
        "case_ok": {"type": "boolean"},
        "leak_ok": {"type": "boolean"},
        "issues": {"type": "string"},
    }
    if with_caption:
        req.append("caption_no_steps_ok")
        props["caption_no_steps_ok"] = {"type": "boolean"}
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["items"],
        "properties": {
            "items": {
                "type": "array",
                "minItems": n,
                "maxItems": n,
                "items": {
                    "type": "object",
                    "additionalProperties": False,
                    "required": req,
                    "properties": props,
                },
            }
        },
    }


def critic_evaluate_hooks(hooks: list[dict], mode: str) -> dict[int, dict]:
    eng_rules = load_hook_engineering()
    payload = [
        {
            "id": i + 1,
            "angle": h.get("angle", ""),
            "stream": h.get("stream", ""),
            "hook_screen": h.get("hook_screen") or h["hook"],
            "highlight": h["highlight"],
            "cta_screen": h.get("cta_screen", DEFAULT_CTA_SCREEN),
        }
        for i, h in enumerate(hooks)
    ]
    prompt = (
        f"Ты — жёсткий Критик-редактор faceless Reels по стандарту HOOK_ENGINEERING.md.\n\n"
        f"{eng_rules}\n\n"
        f"Проверь каждый из {len(hooks)} хуков (режим {mode}) по 5 критериям (0, 1 или 2 балла за каждый, total = сумма 0..10):\n"
        f"1. c1_clarity (0..2): ясность за 1 секунду (тема онлайн-д*хода и Поток А или Б видны сразу).\n"
        f"2. c2_contrast (0..2): жёсткий перелом/контраст (Scroll-Stop), а не пресный совет.\n"
        f"3. c3_open_loop (0..2): открытая петля — ответ НЕ слит в хуке, хочется открыть описание (leak_ok=true только если ответ НЕ слит).\n"
        f"4. c4_kitchen_speech (0..2): живая речь «на кухне», верные русские падежи (case_ok=true только если нет кривых падежей вроде «для д*ньги»), нет злоупотребления «первые оплаты» (допустимо <= 2 раз на 15 роликов по ротации) и жаргона.\n"
        f"5. c5_highlight_caption (0..2): оценивай ТОЛЬКО точность highlight (подсвечен именно нерв/контраст, НЕ «первые оплаты», НЕ «начать с нуля» и НЕ начало первой фразы). Поле caption на этом этапе ещё не генерировалось — не снижай за него балл и не пиши «Caption не предоставлен».\n"
        f"Порог прохождения — {CRITIC_MIN} из 10. Ставь честные низкие баллы за малейшую воду, кривой падеж, слив интриги или слабый highlight.\n\n"
        f"Кандидаты:\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
        f"Верни JSON {{'items': [...]}} ровно для {len(hooks)} элементов."
    )
    rows = run_codex_json("gpt-6.1-sol", "medium", prompt, critic_schema(len(hooks), with_caption=False))["items"]
    return {int(r["id"]) - 1: r for r in rows}


def critic_evaluate_reels(hooks: list[dict], captions: list[list[str]], mode: str) -> dict[int, dict]:
    eng_rules = load_hook_engineering()
    payload = [
        {
            "id": i + 1,
            "stream": h.get("stream", ""),
            "angle": h.get("angle", ""),
            "hook_screen": h.get("hook_screen") or h["hook"],
            "highlight": h["highlight"],
            "cta_screen": h.get("cta_screen", DEFAULT_CTA_SCREEN),
            "caption": "\n\n".join(paras),
        }
        for i, (h, paras) in enumerate(zip(hooks, captions))
    ]
    prompt = (
        f"Ты — жёсткий Критик-редактор faceless Reels по стандарту HOOK_ENGINEERING.md.\n\n"
        f"{eng_rules}\n\n"
        f"Оцени каждую полную связку (hook_screen + highlight + cta_screen + 6-абзацный caption, режим {mode}) по 5 критериям (0..2 балла, total 0..10):\n"
        f"1. c1_clarity (0..2): ясность за 1 сек (Поток А или Б, онлайн-д*ход).\n"
        f"2. c2_contrast (0..2): резкий контраст/стопор.\n"
        f"3. c3_open_loop (0..2): ответ НЕ слит ни в хуке, ни в описании (leak_ok=true).\n"
        f"4. c4_kitchen_speech (0..2): живая русская речь, верные падежи (case_ok=true), без канцелярита и штампов.\n"
        f"5. c5_highlight_caption (0..2): точный highlight и caption строго на УСИЛЕНИЕ БОЛИ без объяснения шагов решения (caption_no_steps_ok=true только если в описании НЕТ шагов вроде «выбери/собери/иди по этапам»).\n"
        f"Проходной порог: total >= 9, case_ok=true, leak_ok=true, caption_no_steps_ok=true.\n\n"
        f"Связки:\n{json.dumps(payload, ensure_ascii=False, indent=2)}\n\n"
        f"Верни JSON {{'items': [...]}} ровно для {len(hooks)} элементов."
    )
    rows = run_codex_json("gpt-6.1-sol", "medium", prompt, critic_schema(len(hooks), with_caption=True))["items"]
    return {int(r["id"]) - 1: r for r in rows}


def pick_diverse_mechanics(count: int) -> list[tuple[str, str]]:
    """Round-robin across shuffled 6 archetypes so a 5-6 reel batch hits 5-6 distinct archetypes."""
    arch_order = list(KSU_ARCHETYPES)
    random.shuffle(arch_order)
    queues = []
    for arch, mechs in arch_order:
        m_copy = list(mechs)
        random.shuffle(m_copy)
        queues.append((arch, m_copy))
    out: list[tuple[str, str]] = []
    round_idx = 0
    while len(out) < count:
        for arch, m_copy in queues:
            if len(out) >= count:
                break
            mech = m_copy[round_idx % len(m_copy)]
            out.append((arch, f"{arch} · {mech}"))
        round_idx += 1
    return out


def joint_reel_schema() -> dict:
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["id", "angle", "hook_screen", "highlight", "cta_screen", "caption"],
        "properties": {
            "id": {"type": "integer"},
            "angle": {"type": "string"},
            "hook_screen": {"type": "string"},
            "highlight": {"type": "string"},
            "cta_screen": {"type": "string"},
            "caption": {"type": "string"},
        },
    }


def generate_hooks(count: int, mode: str, theme: str, stop_patterns, check_stopwords: bool = False, existing_rows: list[dict] | None = None, use_dynamic_prompt: bool = True, streams_override: list[str] | None = None) -> list[dict]:
    base_prompt = load_master() + "\n\n" + PROMPT_HOOKS.read_text(encoding="utf-8")
    eng_rules = load_hook_engineering()
    if existing_rows is None:
        existing_rows = (
            load_json_list(APPROVED_JSON)
            + load_json_list(LEGACY_APPROVED_JSON)
            + load_json_list(CANDIDATES_JSON)
            + load_json_list(REJECTED_JSON)
        )
    recent = collect_recent_hooks(limit=45)
    recent_block = "\n".join(f"- {h}" for h in recent) if recent else "- (история пуста)"

    arch_mechs = pick_diverse_mechanics(count)
    chosen_archetypes = [a for a, _ in arch_mechs]
    chosen_mechanics = [m for _, m in arch_mechs]

    anchors_pool = list(SAFE_MONEY_ANCHORS)
    random.shuffle(anchors_pool)
    chosen_anchors = [anchors_pool[i % len(anchors_pool)] for i in range(count)]

    if streams_override and len(streams_override) == count:
        chosen_streams = list(streams_override)
    else:
        chosen_streams = ["Поток А" if i % 2 == 0 else "Поток Б" for i in range(count)]

    stream_desc = {
        "Поток А": "Поток А (есть обычный опыт -> тормоз «кому это нужно, за такое не платят»)",
        "Поток Б": "Поток Б (уверен, что идей ноль -> бесят советы «найди призвание», нужна схема на 2 ч/день)",
    }
    assignments = "\n".join(
        f"  {i}. {mech} | {stream_desc[chosen_streams[i - 1]]} | ЯКОРЬ: «{chosen_anchors[i - 1]}»"
        for i, mech in enumerate(chosen_mechanics, 1)
    )

    prompt = (
        f"{eng_rules}\n\n---\n\n{base_prompt}\n\n"
        f"Параметры запуска:\n"
        f"- Режим: {mode}\n"
        f"- Нужно вернуть ровно {count} хуков СТРОГО по следующим рамкам, потокам и РАЗНЫМ денежным якорям (не более 2 раз один якорь на 15 роликов):\n"
        f"{assignments}\n\n"
        f"ПОСЛЕДНИЕ {len(recent)} ХУКОВ ИЗ ИСТОРИИ (не повторяй их тезисы и формулировки):\n"
        f"{recent_block}\n\n"
        f"ЖЁСТКИЕ ПРОВЕРКИ:\n"
        f"- hook_screen: {RULES['hook_target_min']}–{RULES['hook_target_max']} слова (строго {HOOK_MIN}–{HOOK_MAX} слов), ровно 2 коротких разговорных предложения, все 3 блока Kallaway (Контекст 1с + Стопор + Незакрытая петля без слива ответа).\n"
        f"- ЗАПРЕЩЕНО использовать слова «может», «можно», «бесплатно», «боль», «затык», «продажи», «продукт», «гайд», «файл», «ниша», «экспертность».\n"
        f"- highlight: 2–4 слова КОНТРАСТА или БОЛИ (ЗАПРЕЩЕНО подсвечивать «первые оплаты», «для первых оплат», «обычного опыта», «начать с нуля»).\n"
        f"- В каждом хуке используй ТОЛЬКО его назначенный якорь в верном падеже и НЕ употребляй в этом же хуке остальные слова из списка (первые оплаты / переводы / д*ньги / з*работок / д*ход).\n"
        f"- Живая речь «на кухне» без канцелярита и редакторских штампов вроде «давай проверим», «что изменится за 2 часа», «один вопрос заставит перечитать». Вторая фраза — живой, неожиданный, конкретный поворот, после которого зритель сам открывает описание.\n"
        f"- ЗАПРЕЩЕНЫ туманные клише-приманки: «что ты упускаешь», «прячется подвох», «о котором обычно молчат», «ищешь источник». Открытая петля должна бить в конкретный житейский парадокс.\n"
        f"- highlight ставь НЕ ближе 3-го слова хука (лучше во 2-й половине или на слове-развороте).\n"
        f"- БЕЗ открытых триггеров (деньги, денег, заработок, зарабатывать, доход).\n"
        f"- cta_screen: до {CTA_MAX} слов со словом «в описании», без кодовых слов и кавычек.\n"
        f"Верни ТОЛЬКО JSON-объект {{\"items\": [...]}} ровно с {count} элементами (id 1..{count})."
    )
    raw_items = run_codex_json("gpt-6.1-sol", "medium", prompt, hooks_schema(count))["items"]
    hooks = []
    for idx, it in enumerate(raw_items, 1):
        h_text = str(it.get("hook_screen") or it.get("hook") or "").strip()
        cta_text = normalize_cta_screen(it.get("cta_screen"), idx - 1)
        hooks.append({
            "id": idx,
            "archetype": chosen_archetypes[idx - 1],
            "angle": str(it.get("angle") or chosen_mechanics[idx - 1]).strip(),
            "stream": chosen_streams[idx - 1],
            "money_anchor": chosen_anchors[idx - 1],
            "hook_screen": h_text,
            "hook": h_text,
            "highlight": str(it.get("highlight") or "").strip(),
            "cta_screen": cta_text,
        })

    def _rewrite_indices(bad_map: dict[int, list[str]]):
        bad_indices = sorted(bad_map.keys())
        fix_items_desc = []
        for b_idx in bad_indices:
            cur = hooks[b_idx]
            taken_others = sorted({
                classify_money_anchor(str(hooks[j].get("hook_screen") or hooks[j].get("hook") or ""))
                for j in range(len(hooks)) if j != b_idx
            } - {""})
            fix_items_desc.append({
                "id": b_idx + 1,
                "archetype": chosen_archetypes[b_idx],
                "mechanic": chosen_mechanics[b_idx],
                "stream": stream_desc[chosen_streams[b_idx]],
                "required_anchor": chosen_anchors[b_idx],
                "forbidden_other_anchors": taken_others,
                "issues": bad_map[b_idx],
                "previous_draft": {
                    "hook_screen": cur.get("hook_screen"),
                    "highlight": cur.get("highlight"),
                    "cta_screen": cur.get("cta_screen"),
                },
            })
        fix_prompt = (
            f"{eng_rules}\n\n{base_prompt}\n\n"
            f"Перепиши НА 10/10 ровно {len(bad_indices)} забракованных хуков (сохрани точные id из списка):\n"
            f"{json.dumps(fix_items_desc, ensure_ascii=False, indent=2)}\n\n"
            f"ЖЁСТКИЕ ТРЕБОВАНИЯ:\n"
            f"- {RULES['hook_target_min']}–{RULES['hook_target_max']} слова (строго {HOOK_MIN}–{HOOK_MAX}), ровно 2 коротких живых предложения «как на кухне».\n"
            f"- ЗАПРЕЩЕНЫ слова «может», «можно», «бесплатно», «боль», «затык» и редакторские приманки («что ты упускаешь», «прячется подвох», «о котором молчат», «давай проверим», «перечитать этот список», «один вопрос заставит», «что изменится за»).\n"
            f"- УДАР В КОНКРЕТНОЕ ПОВЕДЕНИЕ + резкий Scroll-Stop + открытая петля без слива ответа.\n"
            f"- Для каждого id используй ТОЛЬКО его required_anchor и НЕ используй слова из forbidden_other_anchors.\n"
            f"- highlight: 2–4 слова КОНТРАСТА/БОЛИ (НЕ в начале 1-й фразы, НЕ в первых 2 словах, НЕ «первые оплаты» и НЕ «начать с нуля»).\n"
            f"- cta_screen: <= {CTA_MAX} слов со словом «в описании».\n"
            f"Верни JSON-объект {{\"items\": [...]}} ровно из {len(bad_indices)} элементов."
        )
        rewritten = run_codex_json("gpt-6.1-sol", "medium", fix_prompt, hooks_schema(len(bad_indices)))["items"]
        rew_by_id = {int(it["id"]): it for it in rewritten}
        for pos, b_idx in enumerate(bad_indices):
            fixed = rew_by_id.get(b_idx + 1) or rewritten[pos]
            h_text = str(fixed.get("hook_screen") or fixed.get("hook") or "").strip()
            cta_text = normalize_cta_screen(fixed.get("cta_screen"), b_idx)
            hooks[b_idx] = {
                "id": b_idx + 1,
                "archetype": chosen_archetypes[b_idx],
                "angle": str(fixed.get("angle") or chosen_mechanics[b_idx]).strip(),
                "stream": chosen_streams[b_idx],
                "money_anchor": chosen_anchors[b_idx],
                "hook_screen": h_text,
                "hook": h_text,
                "highlight": str(fixed.get("highlight") or "").strip(),
                "cta_screen": cta_text,
            }

    # Pass 1: fast structural/regex convergence + Pass 2: strict Critic filter (>= 9/10, case_ok, leak_ok)
    for _cround in range(5):
        for _reg in range(4):
            bad = validate_hooks_batch(hooks, stop_patterns, mode, require_reasoning=False, check_stopwords=check_stopwords, existing_rows=existing_rows)
            if not bad:
                break
            _rewrite_indices(bad)
        bad = validate_hooks_batch(hooks, stop_patterns, mode, require_reasoning=False, check_stopwords=check_stopwords, existing_rows=existing_rows)
        if bad:
            raise RuntimeError(f"Hooks batch failed regex validation before Critic: {bad}")
        critic_map = critic_evaluate_hooks(hooks, mode)
        critic_bad = {}
        for idx, h in enumerate(hooks):
            cr = critic_map.get(idx, {})
            h["critic_score"] = int(cr.get("total", 0))
            h["critic_breakdown"] = cr
            if validate_critic(cr, with_caption="caption_no_steps_ok" in cr) or h["critic_score"] < CRITIC_MIN or not cr.get("case_ok", True) or not cr.get("leak_ok", True):
                critic_bad[idx] = [f"Critic {h['critic_score']}/10 (case_ok={cr.get('case_ok')}, leak_ok={cr.get('leak_ok')}): {cr.get('issues', '')}"]
        if not critic_bad:
            return hooks
        _rewrite_indices(critic_bad)

    for _reg in range(3):
        bad = validate_hooks_batch(hooks, stop_patterns, mode, require_reasoning=False, check_stopwords=check_stopwords, existing_rows=existing_rows)
        if not bad:
            break
        _rewrite_indices(bad)

    leftover = validate_hooks_batch(hooks, stop_patterns, mode, require_reasoning=False, check_stopwords=check_stopwords, existing_rows=existing_rows)
    if leftover:
        raise RuntimeError(f"Hooks batch failed validation after Critic loop: {leftover}")
    final_critic = critic_evaluate_hooks(hooks, mode)
    failed_critic = {}
    for idx, h in enumerate(hooks):
        cr = final_critic.get(idx, {})
        h["critic_score"] = int(cr.get("total", 0))
        h["critic_breakdown"] = cr
        if validate_critic(cr, with_caption="caption_no_steps_ok" in cr) or h["critic_score"] < CRITIC_MIN or not cr.get("case_ok", True) or not cr.get("leak_ok", True):
            failed_critic[idx] = cr
    if failed_critic:
        raise RuntimeError(f"Hooks batch did not reach Critic >= 9/10: {failed_critic}")
    return hooks


def generate_captions(hooks: list, mode: str, theme: str, stop_patterns, existing_rows: list[dict] | None = None):
    base_prompt = load_master() + "\n\n" + PROMPT_CAPTIONS.read_text(encoding="utf-8")
    hooks_prompt = PROMPT_HOOKS.read_text(encoding="utf-8")
    eng_rules = load_hook_engineering()
    if existing_rows is None:
        existing_rows = (
            load_json_list(APPROVED_JSON)
            + load_json_list(LEGACY_APPROVED_JSON)
            + load_json_list(CANDIDATES_JSON)
            + load_json_list(REJECTED_JSON)
        )
    hooks_json = json.dumps(
        [{"id": i + 1, "angle": h.get("angle", ""), "stream": h.get("stream", "Поток А"), "hook_screen": h.get("hook_screen") or h["hook"]} for i, h in enumerate(hooks)],
        ensure_ascii=False, indent=2,
    )
    prompt = (
        f"{eng_rules}\n\n---\n\n{base_prompt}\n\n"
        f"Параметры запуска:\n- Режим: {mode}\n- Тема/фокус: {theme}\n"
        f"- Список хуков ({len(hooks)} шт.):\n{hooks_json}\n\n"
        f"ЖЁСТКО: строго 6 абзацев через \n\n ('1. ' .. '5. ' и 6-й БЕЗ цифры с 'ПЕРВЫЙ'). "
        f"БЕЗ Gid_miniprodukt.pdf и БЕЗ любых .pdf — в 6-м абзаце пиши: 'Напиши «ПЕРВЫЙ» в комментариях — отправлю пошаговую схему запуска в личные сообщения.' "
        f"БЕЗ открытых триггеров (деньги, денег, заработок, зарабатывать, доход — в абзацах 1–5 пиши д*ньги, з*работок, д*ход, первые оплаты из интернета, переводы). "
        f"ТОЛЬКО УСИЛЕНИЕ БОЛИ, НОЛЬ ШАГОВ РЕШЕНИЯ! Запрещены «выбери задачу», «собери инструкцию», «иди по этапам».\n"
        f"Верни JSON-объект {{\"items\": [{{\"id\": 1, \"caption\": \"...\"}}]}} ровно для всех {len(hooks)} хуков."
    )
    items = run_codex_json("gpt-6-luna", "medium", prompt, captions_schema(len(hooks)))["items"]
    by_id = {it["id"]: it for it in items}
    result = []
    for idx, h in enumerate(hooks, 1):
        item = by_id.get(idx) or items[idx - 1]
        paras = split_caption(item.get("caption"))
        errs = validate_caption_item(paras, stop_patterns, mode)
        attempt = 0
        while errs and attempt < 3:
            attempt += 1
            fix_prompt = (
                f"{eng_rules}\n\n{base_prompt}\n\n"
                f"Перегенерируй ТОЛЬКО 1 описание (id={idx}) для хука:\n"
                f"{json.dumps({'id': idx, 'stream': h.get('stream', 'Поток А'), 'hook_screen': h.get('hook_screen') or h['hook']}, ensure_ascii=False)}\n"
                f"Режим: {mode}. Тема: {theme}.\n"
                f"Ошибки валидатора: {'; '.join(errs)}.\n"
                f"Строго 6 абзацев через \n\n ('1. ' .. '5. ' и 6-й фиксированный с 'ПЕРВЫЙ'), ТОЛЬКО усиление боли без шагов, без открытых триггеров и без .pdf.\n"
                f"Верни JSON-объект {{\"items\": [{{\"id\": {idx}, \"caption\": \"...\"}}]}}."
            )
            fixed = run_codex_json("gpt-6-luna", "medium", fix_prompt, captions_schema(1))["items"][0]
            paras = split_caption(fixed.get("caption"))
            errs = validate_caption_item(paras, stop_patterns, mode)
        if errs:
            raise RuntimeError(f"Caption {idx} failed validation after retries: {errs}")
        result.append(paras)

    # Pass 2: Full-reel Critic check (hook + highlight + caption), allowing joint rewrite until >= 9/10
    for _cround in range(3):
        cmap = critic_evaluate_reels(hooks, result, mode)
        to_fix = []
        for idx, h in enumerate(hooks):
            cr = cmap.get(idx, {})
            h["critic_score"] = int(cr.get("total", 0))
            h["critic_breakdown"] = cr
            if validate_critic(cr, with_caption="caption_no_steps_ok" in cr) or h["critic_score"] < CRITIC_MIN or not cr.get("caption_no_steps_ok", True) or not cr.get("case_ok", True) or not cr.get("leak_ok", True):
                to_fix.append((idx, cr))
        if not to_fix:
            return result
        fix_model = "gpt-6.1-sol" if _cround >= 1 else "gpt-6-luna"
        for idx, cr in to_fix:
            h = hooks[idx]
            hook_weak = (
                cr.get("c1_clarity", 2) < 2
                or cr.get("c2_contrast", 2) < 2
                or cr.get("c3_open_loop", 2) < 2
                or cr.get("c4_kitchen_speech", 2) < 2
                or not cr.get("case_ok", True)
                or not cr.get("leak_ok", True)
            )
            if hook_weak:
                cur_caption = "\n\n".join(result[idx])
                taken_others_j = sorted({
                    classify_money_anchor(str(hooks[j].get("hook_screen") or hooks[j].get("hook") or ""))
                    for j in range(len(hooks)) if j != idx
                } - {""})
                taken_j_str = ", ".join(taken_others_j) if taken_others_j else "нет"
                joint_prompt = (
                    f"{eng_rules}\n\n{hooks_prompt}\n\n{base_prompt}\n\n"
                    f"Критик забраковал связку id={idx + 1} ({h.get('angle', '')}, {h.get('stream', '')}, ЯКОРЬ: «{h.get('money_anchor', '')}»).\n"
                    f"Оценка Критика: {cr.get('total')}/10 | case_ok={cr.get('case_ok')} | leak_ok={cr.get('leak_ok')} | caption_no_steps_ok={cr.get('caption_no_steps_ok')}.\n"
                    f"Замечание Критика: {cr.get('issues', '')}\n"
                    f"Текущая связка:\n{json.dumps({'hook_screen': h.get('hook_screen'), 'highlight': h.get('highlight'), 'cta_screen': h.get('cta_screen'), 'caption': cur_caption}, ensure_ascii=False, indent=2)}\n\n"
                    f"Перепиши всю связку id={idx + 1} на 10/10:\n"
                    f"- hook_screen: {RULES['hook_target_min']}–{RULES['hook_target_max']} слова (строго {HOOK_MIN}–{HOOK_MAX}), ровно 2 коротких разговорных предложения, используй ТОЛЬКО якорь «{h.get('money_anchor', '')}» в верном падеже (ЗАПРЕЩЕНЫ занятые в других хуках якоря: {taken_j_str}), БЕЗ «может/можно», БЕЗ слива ответа.\n"
                    f"- highlight: 2–4 слова КОНТРАСТА/БОЛИ (НЕ «первые оплаты», НЕ «начать с нуля»).\n"
                    f"- caption: 6 абзацев строго на УСИЛЕНИЕ БОЛИ, НОЛЬ шагов решения, без .pdf и открытых триггеров.\n"
                    f"Верни JSON-объект c ключами id, angle, hook_screen, highlight, cta_screen, caption."
                )
                for _attempt in range(2):
                    fixed = run_codex_json(fix_model, "medium", joint_prompt, joint_reel_schema())
                    cand_hooks = [dict(h) for h in hooks]
                    cand_hooks[idx] = {
                        **h,
                        "angle": str(fixed.get("angle") or h.get("angle", "")).strip(),
                        "hook_screen": str(fixed.get("hook_screen") or "").strip(),
                        "hook": str(fixed.get("hook_screen") or "").strip(),
                        "highlight": str(fixed.get("highlight") or "").strip(),
                        "cta_screen": normalize_cta_screen(fixed.get("cta_screen") or h.get("cta_screen"), idx),
                    }
                    h_errs = validate_hooks_batch(cand_hooks, stop_patterns, mode, require_reasoning=False, check_stopwords=False, existing_rows=existing_rows)
                    paras = split_caption(fixed.get("caption"))
                    c_errs = validate_caption_item(paras, stop_patterns, mode)
                    if not h_errs.get(idx) and not c_errs:
                        hooks[idx] = cand_hooks[idx]
                        result[idx] = paras
                        break
                    joint_prompt += f"\nОшибки валидатора при прошлой попытке: {h_errs.get(idx, []) + c_errs}. Исправь!"
            else:
                fix_prompt = (
                    f"{eng_rules}\n\n{base_prompt}\n\n"
                    f"Перепиши 6-абзацное описание (id={idx + 1}) под хук:\n"
                    f"{json.dumps({'id': idx + 1, 'stream': h.get('stream', 'Поток А'), 'hook_screen': h.get('hook_screen') or h['hook']}, ensure_ascii=False)}\n"
                    f"Оценка Критика была {cr.get('total')}/10 (caption_no_steps_ok={cr.get('caption_no_steps_ok')}, leak_ok={cr.get('leak_ok')}, case_ok={cr.get('case_ok')}).\n"
                    f"Замечание Критика: {cr.get('issues', '')}\n"
                    f"Убери малейшие шаги решения, усиль боль и узнавание бытовой сцены, соблюди маскировку триггеров и фиксированный 6-й абзац.\n"
                    f"Верни JSON-объект {{\"items\": [{{\"id\": {idx + 1}, \"caption\": \"...\"}}]}}."
                )
                fixed = run_codex_json(fix_model, "medium", fix_prompt, captions_schema(1))["items"][0]
                paras = split_caption(fixed.get("caption"))
                errs = validate_caption_item(paras, stop_patterns, mode)
                if not errs:
                    result[idx] = paras

    # Final verification pass so < 9/10 never escapes
    final_cmap = critic_evaluate_reels(hooks, result, mode)
    failed_reels = {}
    for idx, h in enumerate(hooks):
        cr = final_cmap.get(idx, {})
        h["critic_score"] = int(cr.get("total", 0))
        h["critic_breakdown"] = cr
        if validate_critic(cr, with_caption="caption_no_steps_ok" in cr) or h["critic_score"] < CRITIC_MIN or not cr.get("caption_no_steps_ok", True) or not cr.get("case_ok", True) or not cr.get("leak_ok", True):
            failed_reels[idx] = cr
    if failed_reels:
        raise RuntimeError(f"Reels did not reach Critic >= 9/10 after joint rewrite: {failed_reels}")
    return result

def load_and_validate_batch(batch_path: Path, default_mode: str, stop_patterns) -> dict:
    """Validate pre-written batch.json structure, hooks, and captions without LLM calls."""
    if not batch_path.is_file():
        raise FileNotFoundError(f"Batch file not found: {batch_path}")
    batch = json.loads(batch_path.read_text(encoding="utf-8"))
    if not isinstance(batch, dict):
        raise RuntimeError(f"{batch_path} must contain a JSON object")
    reels = batch.get("reels")
    if not isinstance(reels, list) or not reels:
        raise RuntimeError(f"{batch_path} must contain a non-empty 'reels' array")
    mode = str(batch.get("mode") or default_mode).strip()
    if mode not in ("СМЫСЛЫ", "ТЕХНИЧКА"):
        raise RuntimeError(f"Unsupported mode in {batch_path}: {mode!r}")

    hook_items = []
    per_reel_errors = {}
    seen_ids = set()
    for idx, row in enumerate(reels):
        if not isinstance(row, dict):
            per_reel_errors[idx] = [f"элемент reels[{idx}] должен быть JSON-объектом"]
            hook_items.append({"id": idx + 1, "hook": "", "highlight": ""})
            continue
        rid = str(row.get("id") or "").strip()
        errs = []
        if not rid:
            errs.append("отсутствует непустой 'id'")
        elif rid in seen_ids:
            errs.append(f"дублирующийся id={rid!r}")
        else:
            seen_ids.add(rid)
        if errs:
            per_reel_errors[idx] = errs
        item = {
            "id": rid or idx + 1,
            "hook_screen": str(row.get("hook_screen") or row.get("text") or "").strip(),
            "hook": str(row.get("hook_screen") or row.get("text") or "").strip(),
            "highlight": str(row.get("accent") or row.get("highlight") or "").strip(),
            "cta_screen": str(row.get("cta_screen") or DEFAULT_CTA_SCREEN).strip(),
        }
        for opt in ("angle", "conflict", "concrete_anchor"):
            if opt in row:
                item[opt] = row[opt]
        hook_items.append(item)

    hook_errors = validate_hooks_batch(hook_items, stop_patterns, mode, require_reasoning=False)
    for idx, errs in hook_errors.items():
        per_reel_errors.setdefault(idx, []).extend(errs)

    for idx, row in enumerate(reels):
        if not isinstance(row, dict):
            continue
        critic_errs = validate_critic(row.get("critic_breakdown"))
        if critic_errs:
            per_reel_errors.setdefault(idx, []).extend(critic_errs)
        cap_errs = validate_caption_item(row.get("paragraphs"), stop_patterns, mode)
        if cap_errs:
            per_reel_errors.setdefault(idx, []).extend(cap_errs)

    if per_reel_errors:
        lines = []
        for idx in sorted(per_reel_errors):
            rid = reels[idx].get("id", idx + 1) if isinstance(reels[idx], dict) else idx + 1
            lines.append(f"  reel[{idx}] (id={rid}): " + "; ".join(per_reel_errors[idx]))
        raise RuntimeError("Batch validation failed:\n" + "\n".join(lines))

    CAPTIONS_DIR.mkdir(parents=True, exist_ok=True)
    for row in reels:
        rid = str(row["id"]).strip()
        cap_file = CAPTIONS_DIR / f"{rid}.txt"
        cap_file.write_text("\n\n".join(str(p).strip() for p in row["paragraphs"]) + "\n", encoding="utf-8")
    return batch


def load_mini_bot_creds() -> tuple[str, str]:
    token = os.environ.get("TELEGRAM_PULT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_PULT_CHAT", "").strip()
    if (not token or not chat_id) and SMAGIN_MINI_ENV.is_file():
        for raw in SMAGIN_MINI_ENV.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, _, v = line.partition("=")
            k = k.strip()
            v = v.strip().strip('"').strip("'")
            if k == "BOT_TOKEN" and not token:
                token = v
            elif k == "OWNER_ID" and not chat_id:
                chat_id = v
    if (not token or not chat_id) and PUBLIKATOR_CFG.is_file():
        cfg = json.loads(PUBLIKATOR_CFG.read_text(encoding="utf-8"))
        token = token or str(cfg.get("token") or "").strip()
        chat_id = chat_id or str(cfg.get("chat_id") or "").strip()
    if not token or not chat_id:
        raise RuntimeError("Telegram bot credentials not found in /etc/smagin-mini/env or publikator.json")
    return token, chat_id


def notify_candidates_telegram(added_count: int, mode: str):
    token, chat_id = load_mini_bot_creds()
    approved = load_json_list(APPROVED_JSON)
    candidates = load_json_list(CANDIDATES_JSON)
    free_smysly = sum(1 for r in approved if r.get("mode") == "СМЫСЛЫ" and not r.get("used"))
    free_tech = sum(1 for r in approved if r.get("mode") == "ТЕХНИЧКА" and not r.get("used"))
    text = (
        f"🎣 Новые хуки-кандидаты: +{added_count} ({mode})\n"
        f"• Ждут проверки: {len(candidates)} шт.\n"
        f"• Свободно в золотом фонде: СМЫСЛЫ — {free_smysly} | ТЕХНИЧКА — {free_tech}"
    )
    payload = {
        "chat_id": int(chat_id) if chat_id.lstrip("-").isdigit() else chat_id,
        "text": text,
        "reply_markup": {
            "inline_keyboard": [[
                {"text": "Проверить хуки", "web_app": {"url": MINI_APP_HOOKS_URL}}
            ]]
        },
    }
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        res = json.load(resp)
        if not res.get("ok"):
            raise RuntimeError(f"Telegram sendMessage failed: {res}")


def run_candidates_only(count: int, mode: str, theme: str, stop_patterns) -> list[dict]:
    approved = load_json_list(APPROVED_JSON)
    rejected = load_json_list(REJECTED_JSON)
    candidates = load_json_list(CANDIDATES_JSON)
    existing_all = approved + rejected + candidates
    hooks = generate_hooks(
        count,
        mode,
        theme,
        stop_patterns,
        check_stopwords=False,
        existing_rows=existing_all,
        use_dynamic_prompt=True,
    )
    added = import_candidates(ROOT, [{**hook, "mode": mode} for hook in hooks])
    if added:
        notify_candidates_telegram(len(added), mode)
    return added


def main():
    parser = argparse.ArgumentParser(description="Two-step Reels batch generator")
    parser.add_argument("--count", type=int, default=3)
    parser.add_argument("--mode", choices=("СМЫСЛЫ", "ТЕХНИЧКА"), default="СМЫСЛЫ")
    parser.add_argument("--theme", default="Запуск первого мини-продукта без съёмок себя и долгой подготовки")
    parser.add_argument("--from-approved", action="store_true")
    parser.add_argument("--generate-hooks", action="store_true", help="Auto-generate fresh hooks via Codex (medium effort)")
    parser.add_argument("--from-batch", action="store_true", help="Validate existing batch.json without calling gpt-6.1-sol or gpt-6-luna")
    parser.add_argument("--candidates-only", action="store_true", help="Generate N candidate hooks into candidate_hooks.json and notify via Telegram")
    parser.add_argument("--import-file", type=Path, help="Import a JSON array into candidate_hooks.json without generating hooks")
    parser.add_argument("--hooks-only", action="store_true", help="Dry-run hook generation only")
    parser.add_argument("--approved-ids", default="", help="Comma-separated 1-based IDs from approved_hooks.json")
    parser.add_argument("--batch", default="", help="Optional input batch.json path for --from-batch (defaults to --out)")
    parser.add_argument("--out", default=str(ROOT / "batch.json"))
    args = parser.parse_args()

    if args.candidates_only:
        stop_patterns, _ = load_stop_patterns()
        added = run_candidates_only(args.count, args.mode, args.theme, stop_patterns)
        print(json.dumps({"added": len(added), "mode": args.mode}, ensure_ascii=False))
        return
    if sum(bool(x) for x in (args.from_batch, args.from_approved, args.import_file)) > 1:
        parser.error("--from-batch, --from-approved and --import-file are mutually exclusive")
    if args.import_file:
        try:
            raw_obj = json.loads(args.import_file.read_text(encoding="utf-8-sig"))
            if isinstance(raw_obj, dict):
                raw_items = raw_obj.get("items") if isinstance(raw_obj.get("items"), list) else raw_obj.get("hooks")
            else:
                raw_items = raw_obj
            if not isinstance(raw_items, list):
                raise ValueError("Ожидается JSON-массив (или объект с ключом items/hooks).")
            norm_items = []
            for it in raw_items:
                if isinstance(it, dict):
                    row = dict(it)
                    if not row.get("mode"):
                        row["mode"] = args.mode
                    if "hook" not in row and "text" in row:
                        row["hook"] = row["text"]
                    if "highlight" not in row and "accent" in row:
                        row["highlight"] = row["accent"]
                    norm_items.append(row)
                else:
                    norm_items.append(it)
            added = import_candidates(ROOT, norm_items)
            total_now = len(load_json_list(CANDIDATES_JSON))
        except (OSError, ValueError, RuntimeError) as exc:
            parser.exit(1, f"Ошибка импорта: {exc}\n")
        print(json.dumps({"added": len(added), "skipped": len(norm_items) - len(added), "total_candidates": total_now}))
        return

    stop_patterns, stop_path = load_stop_patterns()
    if args.from_batch:
        batch_path = Path(args.batch or args.out)
        batch = load_and_validate_batch(batch_path, args.mode, stop_patterns)
        print(f"VALIDATED {len(batch['reels'])} reels -> {batch_path} (skipped gpt-6.1-sol and gpt-6-luna)")
        return
    used_approved_ids = []
    if args.from_approved and not args.generate_hooks:
        explicit = [int(x.strip()) for x in args.approved_ids.split(",") if x.strip()] if args.approved_ids.strip() else None
        try:
            hooks, used_approved_ids = select_approved_hooks(args.count, args.mode, explicit)
            for h in hooks:
                h.setdefault("hook_screen", h["hook"])
                h.setdefault("cta_screen", DEFAULT_CTA_SCREEN)
                errs = validate_hook_item(h, stop_patterns, args.mode, from_approved=True)
                if errs:
                    raise RuntimeError(f"Approved hook #{h['approved_id']} invalid: {errs}")
            hook_source = "approved_hooks.json"
        except RuntimeError:
            if explicit:
                raise
            hooks = generate_hooks(args.count, args.mode, args.theme, stop_patterns)
            hook_source = "codex_auto_fallback"
    else:
        hooks = generate_hooks(args.count, args.mode, args.theme, stop_patterns)
        hook_source = "codex_auto"

    if args.hooks_only:
        print(json.dumps({"mode": args.mode, "theme": args.theme, "hook_source": hook_source, "hooks": hooks}, ensure_ascii=False, indent=2))
        return

    captions = generate_captions(hooks, args.mode, args.theme, stop_patterns)

    CAPTIONS_DIR.mkdir(parents=True, exist_ok=True)
    reels = []
    for i, (h, paras) in enumerate(zip(hooks, captions), 1):
        rid = f"{i:02d}"
        cap_file = CAPTIONS_DIR / f"{rid}.txt"
        cap_file.write_text("\n\n".join(p.strip() for p in paras) + "\n", encoding="utf-8")
        row = {
            "id": rid,
            "hook_screen": h.get("hook_screen") or h["hook"],
            "cta_screen": h.get("cta_screen") or DEFAULT_CTA_SCREEN,
            "text": h.get("hook_screen") or h["hook"],
            "accent": h["highlight"],
            "paragraphs": [p.strip() for p in paras],
            "caption_path": str(cap_file),
        }
        for opt in ("approved_id", "angle", "stream", "money_anchor", "critic_score", "critic_breakdown", "conflict", "concrete_anchor"):
            if opt in h:
                row[opt] = h[opt]
        reels.append(row)

    batch = {
        "codeword": "ПЕРВЫЙ",
        "product": "Мини-продукт за вечер",
        "mode": args.mode,
        "theme": args.theme,
        "duration_sec": 5.0,
        "hook_source": hook_source,
        "caption_model": "gpt-6-luna",
        "stop_words_file": str(stop_path),
        "reels": reels,
    }
    out_path = Path(args.out)
    out_path.write_text(json.dumps(batch, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if used_approved_ids:
        mark_approved_used(used_approved_ids)
    print(f"GENERATED {len(reels)} reels -> {out_path}")


if __name__ == "__main__":
    main()
