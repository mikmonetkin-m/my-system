"""Подготовка сценария для клонирования голоса (YouTube-завод «Тёмная сторона смысла»).

Функции:
- замена чисел на русские слова прописью (целые, десятичные, проценты, знаки №);
- чистка markdown-разметки, HTML-тегов и редакторских скобок;
- проверка и опциональное исправление тегов {{pause=N}} (строго после знаков препинания).
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

PAUSE_RE = re.compile(r"\{\{\s*pause\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*\}\}", re.IGNORECASE)
PUNCT_BEFORE_PAUSE = set(".!?…:;—–,")

_UNITS_M = (
    "", "один", "два", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"
)
_UNITS_F = (
    "", "одна", "две", "три", "четыре", "пять", "шесть", "семь", "восемь", "девять"
)
_TEENS = (
    "десять", "одиннадцать", "двенадцать", "тринадцать", "четырнадцать",
    "пятнадцать", "шестнадцать", "семнадцать", "восемнадцать", "девятнадцать",
)
_TENS = (
    "", "", "двадцать", "тридцать", "сорок", "пятьдесят",
    "шестьдесят", "семьдесят", "восемьдесят", "девяносто",
)
_HUNDREDS = (
    "", "сто", "двести", "триста", "четыреста", "пятьсот",
    "шестьсот", "семьсот", "восемьсот", "девятьсот",
)
_SCALES = (
    ("", "", "", False),
    ("тысяча", "тысячи", "тысяч", True),
    ("миллион", "миллиона", "миллионов", False),
    ("миллиард", "миллиарда", "миллиардов", False),
    ("триллион", "триллиона", "триллионов", False),
)


def _plural_ru(n: int, form1: str, form2: str, form5: str) -> str:
    n100 = abs(n) % 100
    n10 = n100 % 10
    if 11 <= n100 <= 19:
        return form5
    if n10 == 1:
        return form1
    if 2 <= n10 <= 4:
        return form2
    return form5


def _triplet_to_words(n: int, feminine: bool = False) -> list[str]:
    words: list[str] = []
    h = n // 100
    t = (n % 100) // 10
    u = n % 10
    if h:
        words.append(_HUNDREDS[h])
    if t == 1:
        words.append(_TEENS[u])
    else:
        if t:
            words.append(_TENS[t])
        if u:
            words.append((_UNITS_F if feminine else _UNITS_M)[u])
    return words


def num_to_words_ru(n: int, feminine: bool = False) -> str:
    """Преобразует целое число в русские слова прописью."""
    if n == 0:
        return "ноль"
    if n < 0:
        return "минус " + num_to_words_ru(-n, feminine=feminine)

    parts: list[str] = []
    scale_idx = 0
    rem = n
    while rem > 0:
        chunk = rem % 1000
        rem //= 1000
        if chunk:
            if scale_idx >= len(_SCALES):
                parts.append(str(chunk))
            else:
                f1, f2, f5, is_fem = _SCALES[scale_idx]
                use_fem = is_fem if scale_idx > 0 else feminine
                chunk_words = _triplet_to_words(chunk, feminine=use_fem)
                if f1:
                    chunk_words.append(_plural_ru(chunk, f1, f2, f5))
                parts.append(" ".join(chunk_words))
        scale_idx += 1

    return " ".join(reversed(parts))


def decimal_to_words_ru(int_part: str, frac_part: str) -> str:
    """Преобразует десятичную дробь (например, 3.5 -> три и пять)."""
    whole = num_to_words_ru(int(int_part), feminine=True)
    frac_val = int(frac_part.lstrip("0") or "0")
    frac_words = num_to_words_ru(frac_val, feminine=True)
    whole_unit = _plural_ru(int(int_part), "целая", "целых", "целых")
    dec_len = len(frac_part)
    if dec_len == 1:
        frac_unit = _plural_ru(frac_val, "десятая", "десятых", "десятых")
    elif dec_len == 2:
        frac_unit = _plural_ru(frac_val, "сотая", "сотых", "сотых")
    else:
        frac_unit = _plural_ru(frac_val, "тысячная", "тысячных", "тысячных")
    return f"{whole} {whole_unit} {frac_words} {frac_unit}"


def replace_numbers_ru(text: str) -> str:
    """Заменяет числа, десятичные дроби и проценты на слова прописью, не трогая {{pause=N}}."""
    saved: dict[str, str] = {}

    def _save(m: re.Match[str]) -> str:
        k = f"\x00PAUSE_NUM_{len(saved)}\x00"
        saved[k] = f"{{{{pause={m.group(1)}}}}}"
        return k

    text = PAUSE_RE.sub(_save, text)
    # Проценты с десятичными или целыми: 12.5% / 50%
    def _pct_repl(m: re.Match[str]) -> str:
        raw = m.group(1).replace(",", ".")
        if "." in raw:
            a, b = raw.split(".", 1)
            return f"{decimal_to_words_ru(a, b)} процента"
        val = int(raw)
        return f"{num_to_words_ru(val)} {_plural_ru(val, 'процент', 'процента', 'процентов')}"

    text = re.sub(r"(?<!\w)(\d+(?:[.,]\d+)?)\s*%", _pct_repl, text)
    text = re.sub(r"№\s*(\d+)", lambda m: f"номер {num_to_words_ru(int(m.group(1)))}", text)

    # Десятичные дроби: 3.14 / 3,5
    def _dec_repl(m: re.Match[str]) -> str:
        return decimal_to_words_ru(m.group(1), m.group(2))

    text = re.sub(r"(?<!\w)(\d+)[.,](\d+)(?!\w)", _dec_repl, text)

    # Целые числа (в т.ч. с пробелами-разделителями разрядов: 1 500 -> 1500)
    def _int_repl(m: re.Match[str]) -> str:
        digits = m.group(1).replace(" ", "")
        return num_to_words_ru(int(digits))

    text = re.sub(r"(?<!\w)(\d{1,3}(?: \d{3})+|\d+)(?!\w)", _int_repl, text)
    for k, v in saved.items():
        text = text.replace(k, v)
    return text


def clean_markup(text: str) -> str:
    """Удаляет markdown-разметку и редакторские скобки, сохраняя {{pause=N}}."""
    placeholders: dict[str, str] = {}

    def _save_pause(m: re.Match[str]) -> str:
        key = f"\x00PAUSETAG{len(placeholders)}\x00"
        placeholders[key] = f"{{{{pause={m.group(1)}}}}}"
        return key

    text = PAUSE_RE.sub(_save_pause, text)

    # Ссылки [текст](url) -> текст
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    # Редакторские пометки в скобках: (...), [...], {...}
    text = re.sub(r"\([^)]*\)", " ", text)
    text = re.sub(r"\[[^\]]*\]", " ", text)
    text = re.sub(r"\{[^}]*\}", " ", text)
    # HTML-теги
    text = re.sub(r"<[^>]+>", " ", text)
    # Заголовки и списки markdown
    text = re.sub(r"(?m)^\s{0,3}#{1,6}\s+", "", text)
    text = re.sub(r"(?m)^\s*[-*•]\s+", "", text)
    # Жирный/курсив/код
    text = re.sub(r"[*_`~]+", "", text)

    for key, tag in placeholders.items():
        text = text.replace(key, tag)

    # Нормализация пробелов
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([,.!?;:])", r"\1", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return "\n".join(line.strip() for line in text.splitlines()).strip()


def validate_pauses(text: str) -> list[str]:
    """Проверяет, что каждый тег {{pause=N}} стоит строго после знака препинания."""
    issues: list[str] = []
    for m in PAUSE_RE.finditer(text):
        pos = m.start()
        before = text[:pos].rstrip()
        if not before or before[-1] not in PUNCT_BEFORE_PAUSE:
            ctx_start = max(0, pos - 25)
            ctx_end = min(len(text), m.end() + 15)
            snippet = text[ctx_start:ctx_end].replace("\n", " ")
            issues.append(f"Тег {m.group(0)} без знака препинания перед ним: «{snippet}»")
    return issues


def fix_pause_placement(text: str) -> str:
    """Ставит точку перед {{pause=N}}, если перед тегом нет знака препинания."""
    def _repl(m: re.Match[str]) -> str:
        prefix = m.group(1)
        tag = f"{{{{pause={m.group(2)}}}}}"
        stripped = prefix.rstrip()
        if not stripped:
            return tag
        if stripped[-1] in PUNCT_BEFORE_PAUSE:
            return f"{stripped} {tag}"
        return f"{stripped}. {tag}"

    # Обрабатываем поочерёдно
    out = text
    while True:
        new_out = re.sub(
            r"([^\n]*?)\{\{\s*pause\s*=\s*([0-9]+(?:\.[0-9]+)?)\s*\}\}",
            _repl,
            out,
            count=1,
            flags=re.IGNORECASE,
        )
        if new_out == out:
            break
        out = new_out
    return out


def prepare_script(text: str, fix_pauses: bool = False) -> tuple[str, list[str]]:
    """Полный конвейер подготовки текста под клон голоса."""
    cleaned = clean_markup(text)
    with_words = replace_numbers_ru(cleaned)
    if fix_pauses:
        with_words = fix_pause_placement(with_words)
    issues = validate_pauses(with_words)
    return with_words, issues


def main() -> int:
    parser = argparse.ArgumentParser(description="Подготовка сценария для Voice Clone")
    parser.add_argument("input", type=Path, help="Входной файл сценария (.txt/.md)")
    parser.add_argument("-o", "--output", type=Path, help="Куда сохранить результат")
    parser.add_argument("--fix-pauses", action="store_true", help="Автоматически добавлять точку перед {{pause=N}}")
    parser.add_argument("--check", action="store_true", help="Вернуть код 1 при ошибках расстановки {{pause=N}}")
    args = parser.parse_args()

    raw = args.input.read_text(encoding="utf-8")
    prepared, issues = prepare_script(raw, fix_pauses=args.fix_pauses)

    if args.output:
        args.output.write_text(prepared, encoding="utf-8")
    else:
        print(prepared)

    for issue in issues:
        print(f"[WARN] {issue}", file=sys.stderr)

    if args.check and issues:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
