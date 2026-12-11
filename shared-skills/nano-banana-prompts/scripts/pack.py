#!/usr/bin/env python3
"""Пакет промптов для Nano Banana: проверка, сборка TXT/HTML, склейка частей.

Один инструмент для любого агента (Claude, Codex, Гермес) и для человека.

  python3 pack.py check  pack.json            # проверить, код выхода 1 при ошибках
  python3 pack.py build  pack.json [-o DIR]   # проверить и собрать ПРОМПТЫ.txt, ПРОМПТЫ.html, QA.json
  python3 pack.py merge  a.json b.json ... -o pack.json   # склеить части, перенумеровать ID

Формат пакета — references/pack.schema.json рядом с навыком.
"""
import argparse, html, json, re, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ETALON = Path("/root/Claude/сontent-factory/pinterest-autopilot/work/22.11.26_nano_refs5_glam/pack.json")
RULES = Path("/root/Claude/сontent-factory/pinterest-autopilot/tools/prompt_pin_rules.json")

STRUCT = ["outline_jaw", "eyes", "nose", "lips", "brows"]
# Слова «теговой каши» Stable Diffusion: Nano Banana их не понимает как качество, а «4K/8K» не повышает разрешение.
BANNED = [
    (r"\b(?:4|8|16)\s?[kк]\b", "обещание 4K/8K словами не повышает разрешение"),
    (r"ultra\s?hd|masterpiece|best quality|trending on artstation|octane render|unreal engine", "теговая каша, Nano Banana понимает обычные фразы"),
    (r"(?:удали|убери|сотри)\w*\s+водян", "не просить удалить водяной знак; создавать новую чистую сцену"),
]
# Подача «хочется откусить» (Михаил, 22.11): крупно, ярко, не плоско сверху.
TOP_DOWN = re.compile(r"снима\w* сверху|вид сверху|строго сверху|сверху вниз|flat\s?-?lay|флэт\s?-?лей|флетлей|с высоты птичьего", re.I)
# Цифры года — только наступающий год (Михаил 22.11: «уже 2027 подвигается, 2026 не годится»).
def season_year(today=None):
    import datetime
    d = today or datetime.date.today()
    return d.year + 1 if d.month >= 9 else d.year
# Лицо — главное (Михаил 22.11): к камере, близко, молодое.
FACE_AWAY = re.compile(r"в профиль|профилем|мимо камеры|в сторону от камеры|смотр\w* в сторону|смотр\w* вниз|смотр\w* на (?:кот|кошк|искр|предмет|собеседник)|отвернул|глаза (?:прикрыты|закрыты)|закрыв глаза|прикрыв глаза|запрокину|(?:огляд|обернул|оборачив|смотр|взгляд)\w*[^.]{0,25}через плечо|опустив взгляд|косится", re.I)
FAR_FRAME = re.compile(r"до колен|полный рост|в полный рост|до середины бедра|до бедра", re.I)
TO_CAMERA = re.compile(r"в камеру|в объектив", re.I)
# Уровень — журнальная фотосессия (Михаил 25.11): бытовые слова дают фото «с телефона».
AMATEUR = re.compile(r"деликатн\w* макияж|без макияжа|лайфстайл|lifestyle|бытов\w* (?:снимок|фото|сцен)|живая (?:зимняя |праздничная )?(?:fashion-)?фотограф|свеж\w* портрет|любительск|снимок на телефон", re.I)
PRO_MAKEUP = re.compile(r"профессиональн\w* макияж|макияж визажист", re.I)
PRO_CAMERA = re.compile(r"малая глубина резкости|малой глубин\w* резкости|боке|85\s?мм|портретн\w* объектив", re.I)
NO_TEXT = re.compile(r"без (?:текста|надписей|букв)|no text|without text", re.I)


def pin_range():
    try:
        r = json.loads(RULES.read_text(encoding="utf-8"))
        return int(r["on_image_min_chars"]), int(r["on_image_max_chars"])
    except Exception:
        return 280, 380


def words(s):
    return re.findall(r"[\wёЁ-]+", s)


def scene_part(p):
    return p.split("\n\n", 1)[0]


def jaccard(a, b):
    a, b = set(w.lower() for w in words(a)), set(w.lower() for w in words(b))
    return len(a & b) / max(1, len(a | b))


def norm(s):
    return re.sub(r"\s+", " ", s.lower()).strip(" .,;")


def check(data, min_words, max_words, max_full_share, allow_top_down=False):
    err, warn = [], []
    pack = data.get("pack") or {}
    prompts = data.get("prompts") or []
    refs = data.get("reference_analysis") or []
    lo, hi = pin_range()

    for k in ["topic", "mode", "count", "id_prefix", "aspect", "language", "author"]:
        if pack.get(k) in (None, ""):
            err.append(f"pack.{k} не заполнено")
    n = pack.get("count")
    if isinstance(n, int) and n != len(prompts):
        err.append(f"заказано {n}, в пакете {len(prompts)}")
    prefix = pack.get("id_prefix", "NB")
    aspect = str(pack.get("aspect", "2:3"))

    ids = [p.get("id") for p in prompts]
    want = [f"{prefix}{i:02d}" for i in range(1, len(prompts) + 1)]
    if ids != want:
        err.append(f"ID должны идти подряд {want[0]}…{want[-1] if want else ''}; сейчас {ids[:5]}…")

    seen_text = {}
    full = 0
    for i, p in enumerate(prompts):
        pid = p.get("id", f"#{i+1}")
        txt = p.get("prompt") or ""
        for k in ["title_ru", "hook_ru", "category", "framing", "prompt", "pin_prompt_ru"]:
            if not (p.get(k) or "").strip():
                err.append(f"{pid}: пустое поле {k}")
        wc = len(words(txt))
        if txt and not (min_words <= wc <= max_words):
            err.append(f"{pid}: {wc} слов в промпте, нужно {min_words}–{max_words}")
        if aspect not in txt:
            err.append(f"{pid}: в промпте нет формата {aspect}")
        if not NO_TEXT.search(txt):
            err.append(f"{pid}: нет запрета текста на картинке («без текста…»)")
        if not re.search(r"крупн", txt, re.I):
            err.append(f"{pid}: нет «крупный/крупно» — объект должен быть крупным (правило 22.11)")
        if not re.search(r"ярк", txt, re.I):
            err.append(f"{pid}: нет «яркий/ярко» — картинка должна быть яркой (правило 22.11)")
        if TOP_DOWN.search(txt) and not allow_top_down:
            err.append(f"{pid}: плоский вид сверху запрещён — объект в среде, ракурс на уровне или 30–45° (правило 22.11)")
        for y in set(re.findall(r"\b(20[2-3]\d)\b", txt)):
            if int(y) != season_year():
                err.append(f"{pid}: год {y} устарел — для новогоднего сезона нужен {season_year()}")
        for rx, why in BANNED:
            if re.search(rx, txt, re.I):
                err.append(f"{pid}: {why}")
        key = norm(txt)
        if key in seen_text:
            err.append(f"{pid}: промпт совпадает с {seen_text[key]}")
        seen_text[key] = pid
        pc = len((p.get("pin_prompt_ru") or "").strip())
        if pc and not (lo <= pc <= hi):
            err.append(f"{pid}: pin_prompt_ru {pc} знаков, нужно {lo}–{hi}")
        if "полный рост" in (p.get("framing") or "").lower():
            full += 1

        fp = p.get("face_profile")
        if fp:
            missing = [k for k in STRUCT if norm(fp.get(k, "")) and norm(fp.get(k, "")) not in norm(txt)]
            if len(missing) > 2:
                err.append(f"{pid}: черты лица из карточки не перенесены в промпт ({', '.join(missing)}) — генератор карточку не видит")
            elif missing:
                warn.append(f"{pid}: в промпте нет дословно {', '.join(missing)} (проверь, что смысл перенесён)")
            age = fp.get("age")
            if not isinstance(age, int) or not (20 <= age <= 26):
                err.append(f"{pid}: возраст героини {age}, нужно 20–26 — старых лиц нет нигде (правило 22.11)")
            if not TO_CAMERA.search(txt):
                err.append(f"{pid}: нет «взгляд в камеру» — лицо должно быть обращено к зрителю (правило 22.11)")
            m = FACE_AWAY.search(txt)
            if m:
                err.append(f"{pid}: «{m.group(0)}» — лицо отвёрнуто от камеры (правило 22.11)")
            m = AMATEUR.search(txt)
            if m:
                err.append(f"{pid}: «{m.group(0)}» — бытовая подача, нужна журнальная фотосессия (правило 25.11)")
            if not PRO_MAKEUP.search(txt):
                err.append(f"{pid}: нет «профессиональный макияж» — образ от визажиста и стилиста (правило 25.11)")
            if not PRO_CAMERA.search(txt):
                err.append(f"{pid}: нет «портретный объектив 85 мм / малая глубина резкости / боке» (правило 25.11)")
            m = FAR_FRAME.search(txt + " " + (p.get("framing") or ""))
            if m:
                err.append(f"{pid}: «{m.group(0)}» — для людей кадр не дальше пояса (правило 22.11)")

        if pack.get("mode") == "references" and not p.get("reference_ids"):
            err.append(f"{pid}: в режиме референсов нужен reference_ids")

    # Соседние лица: минимум 3 структурные оси разные.
    people = [(p.get("id"), p.get("face_profile")) for p in prompts if p.get("face_profile")]
    for (a, fa), (b, fb) in zip(people, people[1:]):
        diff = sum(norm(fa.get(k, "")) != norm(fb.get(k, "")) for k in STRUCT)
        if diff < 3:
            err.append(f"{a}/{b}: лица отличаются только по {diff} структурным осям из 5, нужно ≥3")
    profiles = {}
    for pid, fp in people:
        sig = tuple(norm(fp.get(k, "")) for k in STRUCT)
        if sig in profiles:
            err.append(f"{pid}: та же карточка лица, что у {profiles[sig]}")
        profiles[sig] = pid

    # Лица из примера навыка не копировать: 22.11 Гермес взял героиню из examples/ целиком.
    # То же для эталона уровня (refs5, 25.11): сверять подачу, а не брать героинь.
    for src, label in ((HERE.parent / "examples" / "example-pack.json", "примера навыка"), (ETALON, "эталона refs5")):
        try:
            ex = json.loads(src.read_text(encoding="utf-8"))
        except FileNotFoundError:
            continue
        if data.get("pack", {}).get("note", "") == ex["pack"].get("note"):
            continue  # проверяем сам этот файл
        exsig = [tuple(norm(q["face_profile"].get(k, "")) for k in STRUCT) for q in ex["prompts"] if q.get("face_profile")]
        for pid, fp in people:
            sig = tuple(norm(fp.get(k, "")) for k in STRUCT)
            if any(sum(a == b for a, b in zip(sig, e)) >= 3 for e in exsig):
                err.append(f"{pid}: лицо взято из {label} — придумать новое")

    # Похожие сцены (первый абзац): подсказка для ручного просмотра.
    for i in range(len(prompts)):
        for j in range(i + 1, len(prompts)):
            s = jaccard(scene_part(prompts[i].get("prompt", "")), scene_part(prompts[j].get("prompt", "")))
            if s > 0.45:
                warn.append(f"{prompts[i].get('id')}/{prompts[j].get('id')}: сцены похожи на {s:.0%}, проверь, что идеи разные")

    if prompts and full / len(prompts) > max_full_share:
        warn.append(f"полный рост в {full} из {len(prompts)}; по умолчанию большинство кадров ближе (по пояс/по грудь)")

    if pack.get("mode") == "references":
        rids = [r.get("id") for r in refs]
        used = {r for p in prompts for r in (p.get("reference_ids") or [])}
        for r in rids:
            if r not in used:
                err.append(f"референс {r} разобран, но ни один промпт его не использует")
        for r in used - set(rids):
            err.append(f"промпт ссылается на {r}, которого нет в reference_analysis")

    stats = {
        "prompts": len(prompts),
        "ordered": n,
        "with_person": len(people),
        "full_length": full,
        "words_min_max": [min((len(words(p.get("prompt", ""))) for p in prompts), default=0),
                          max((len(words(p.get("prompt", ""))) for p in prompts), default=0)],
        "pin_prompt_chars_min_max": [min((len(p.get("pin_prompt_ru", "")) for p in prompts), default=0),
                                     max((len(p.get("pin_prompt_ru", "")) for p in prompts), default=0)],
        "images_generated": False,
    }
    return err, warn, stats


def report(err, warn, stats):
    for w in warn:
        print("ВНИМАНИЕ:", w)
    for e in err:
        print("ОШИБКА:", e)
    print(json.dumps(stats, ensure_ascii=False))
    print("ПРОВЕРКА ПРОЙДЕНА" if not err else f"ПРОВЕРКА НЕ ПРОЙДЕНА: {len(err)} ошибок")


HTML_HEAD = """<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{title}</title><style>
body{{font:16px/1.5 system-ui,-apple-system,Segoe UI,Roboto,sans-serif;margin:0;background:#f4f2ee;color:#1d1d1d}}
header{{position:sticky;top:0;background:#1f2328;color:#fff;padding:12px 16px;z-index:2}}
header h1{{font-size:18px;margin:0 0 6px}} header input{{width:100%;max-width:420px;padding:8px;border-radius:8px;border:0;font-size:15px}}
main{{max-width:860px;margin:0 auto;padding:12px}}
article{{background:#fff;border-radius:12px;padding:14px 16px;margin:12px 0;box-shadow:0 1px 3px rgba(0,0,0,.08)}}
h2{{font-size:17px;margin:0 0 4px}} .meta{{color:#666;font-size:13px;margin-bottom:8px}}
textarea{{width:100%;box-sizing:border-box;min-height:180px;font:14px/1.45 inherit;border:1px solid #ddd;border-radius:8px;padding:8px}}
button{{margin-top:8px;padding:10px 14px;border:0;border-radius:8px;background:#f5c518;color:#1d1d1d;font-weight:600;font-size:15px;cursor:pointer}}
details{{margin-top:8px;font-size:14px;color:#444}}
</style><header><h1>{title}</h1><input placeholder="Поиск по промптам" oninput="filterCards(this.value)"></header><main>
<p>{note}</p>
"""
HTML_TAIL = """</main><script>
async function copyPrompt(id,button){const area=document.getElementById(id);const text=area.value;
try{if(!navigator.clipboard)throw new Error('fallback');await navigator.clipboard.writeText(text);}
catch(e){area.focus();area.select();area.setSelectionRange(0,area.value.length);
if(!document.execCommand||!document.execCommand('copy')){button.textContent='Выделено — скопируйте вручную';return;}}
button.textContent='Скопировано ✓';setTimeout(()=>button.textContent='Скопировать промпт',1800);}
function filterCards(v){const q=v.toLocaleLowerCase('ru');for(const c of document.querySelectorAll('article'))c.hidden=!c.textContent.toLocaleLowerCase('ru').includes(q);}
</script></html>"""


def build(data, out):
    out.mkdir(parents=True, exist_ok=True)
    pack = data["pack"]
    title = f"Nano Banana — {pack['topic']} ({len(data['prompts'])})"
    lines = [title, "", "Каждый промпт копировать в Nano Banana целиком. Картинки агент не генерировал.", ""]
    cards = []
    for p in data["prompts"]:
        lines += [f"=== {p['id']}. {p['title_ru']} ===", f"Идея: {p['hook_ru']}  |  {p['category']}  |  {p['framing']}", "",
                  p["prompt"].strip(), "", "Промпт для пина (черновик, сверить с готовой картинкой):", p["pin_prompt_ru"].strip(), "", ""]
        e = html.escape
        cards.append(
            f"<article><h2>{e(p['id'])}. {e(p['title_ru'])}</h2>"
            f"<div class=meta>{e(p['hook_ru'])} · {e(p['category'])} · {e(p['framing'])}</div>"
            f"<textarea id=p{e(p['id'])} readonly>{e(p['prompt'].strip())}</textarea>"
            f"<button onclick=\"copyPrompt('p{e(p['id'])}',this)\">Скопировать промпт</button>"
            f"<details><summary>Промпт для пина ({len(p['pin_prompt_ru'])} знаков, черновик)</summary>{e(p['pin_prompt_ru'])}</details></article>")
    (out / "ПРОМПТЫ.txt").write_text("\n".join(lines), encoding="utf-8")
    note = html.escape(pack.get("note") or "") + " Картинки агент не генерировал."
    (out / "ПРОМПТЫ.html").write_text(HTML_HEAD.format(title=html.escape(title), note=note) + "\n".join(cards) + HTML_TAIL, encoding="utf-8")


def merge(paths, out):
    parts = [json.loads(Path(p).read_text(encoding="utf-8")) for p in paths]
    base = json.loads(json.dumps(parts[0]))
    prefix = base["pack"].get("id_prefix", "NB")
    prompts, refs, seen = [], [], set()
    for d in parts:
        for r in d.get("reference_analysis") or []:
            if r["id"] not in seen:
                refs.append(r); seen.add(r["id"])
        prompts += d.get("prompts") or []
    for i, p in enumerate(prompts, 1):
        p["id"] = f"{prefix}{i:02d}"
    base["prompts"], base["reference_analysis"] = prompts, refs
    base["pack"]["count"] = len(prompts)
    base["pack"]["author"] = " + ".join(dict.fromkeys(d["pack"].get("author", "?") for d in parts))
    Path(out).write_text(json.dumps(base, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"склеено {len(parts)} частей, {len(prompts)} промптов → {out}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    for name in ("check", "build"):
        s = sub.add_parser(name)
        s.add_argument("pack")
        s.add_argument("--min-words", type=int, default=110)
        s.add_argument("--max-words", type=int, default=240)
        s.add_argument("--max-full-share", type=float, default=0.3)
        s.add_argument("--allow-top-down", action="store_true", help="только по прямой просьбе Михаила снять сверху")
        if name == "build":
            s.add_argument("-o", "--out", help="папка результата (по умолчанию рядом с pack.json)")
    m = sub.add_parser("merge"); m.add_argument("parts", nargs="+"); m.add_argument("-o", "--out", required=True)
    a = ap.parse_args()

    if a.cmd == "merge":
        return merge(a.parts, a.out)
    path = Path(a.pack)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as ex:
        print("ОШИБКА: не читается JSON:", ex); sys.exit(1)
    err, warn, stats = check(data, a.min_words, a.max_words, a.max_full_share, a.allow_top_down)
    report(err, warn, stats)
    if a.cmd == "build":
        out = Path(a.out) if a.out else path.parent
        (out).mkdir(parents=True, exist_ok=True)
        (out / "QA.json").write_text(json.dumps({"errors": err, "warnings": warn, **stats}, ensure_ascii=False, indent=1), encoding="utf-8")
        if err:
            print("Сборка остановлена: сначала исправить ошибки."); sys.exit(1)
        build(data, out)
        print(f"собрано: {out/'ПРОМПТЫ.txt'}  {out/'ПРОМПТЫ.html'}  {out/'QA.json'}")
    sys.exit(1 if err else 0)


if __name__ == "__main__":
    main()
