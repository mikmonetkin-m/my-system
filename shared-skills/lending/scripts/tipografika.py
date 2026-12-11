#!/usr/bin/env python3
"""Неразрывные пробелы и дефисы в тексте лендинга, чтобы на телефоне ничего не рвалось.

  python3 tipografika.py site/<папка>/index.html

Трогает только текст между тегами (не теги, не <script>, не <head>). Можно запускать повторно.
- после однобуквенных предлогов и союзов (в, и, с, к, у, о, а, я) — &nbsp;
- дефис внутри слова (мини-продукт, чек-лист) — неразрывный &#8209;
- перед тире — &nbsp; (тире не уходит в начало строки)
- число + слово или ₽ (10 тысяч, 990 ₽) — &nbsp;

Двухбуквенные (не, на, ты, что, для…) не склеиваем: в узких карточках строки
становятся рваными. Цены и числа с пробелом внутри («4 880 ₽») пишем руками через &nbsp;.
"""
import re
import sys

p = sys.argv[1]
s = open(p, encoding="utf-8").read()
head, body = s.split("<body", 1)
parts = re.split(r"(<script.*?</script>|<style.*?</style>|<[^>]+>)", body, flags=re.S)
for i, t in enumerate(parts):
    if t.startswith("<"):
        continue
    t = re.sub(r"(?<![\w-])([вВиИсСкКуУоОаАяЯ]) ", r"\1&nbsp;", t)
    t = re.sub(r"(?<=[А-Яа-яЁёA-Za-z])-(?=[А-Яа-яЁёA-Za-z])", "&#8209;", t)
    t = re.sub(r" —", "&nbsp;—", t)
    t = re.sub(r"(\d) (?=[А-Яа-яЁё₽~])", r"\1&nbsp;", t)
    parts[i] = t
open(p, "w", encoding="utf-8").write(head + "<body" + "".join(parts))
print("ok:", p)
