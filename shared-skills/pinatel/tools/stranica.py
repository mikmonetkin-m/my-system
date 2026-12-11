#!/usr/bin/env python3
"""Страница Пинателя (Михаил 05.12.2026: «пульт для меня не информативный… надо понятнее и проще»).

Собирает одну страницу из:
  /root/Claude/insta/kouch/plan.json            — план недели, задачи дня, «не делаем», пинок (пишет пинатель)
  /srv/reels-generator/avto/zhurnal.jsonl        — отправленные тестовые рилсы (гипотеза, хук, дата, просмотры)
  /srv/reels-generator/avto/chernoviki/*.json    — хуки, которые ждут отбора Михаила
  /srv/reels-generator/avto/gipotezy.json        — банк гипотез
  пульт (state.sqlite3)                          — застрявшие задачи, разброс по направлениям
и пишет /root/Claude/insta/kouch/stranica/index.html → https://pinatel.167-104-102-118.sslip.io/

Запуск: python3 /root/Claude/shared-skills/pinatel/tools/stranica.py   (cron раз в час + после каждой правки плана)
"""
import html, json, sqlite3
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

MSK = ZoneInfo("Europe/Moscow")
KOUCH = Path("/root/Claude/insta/kouch")
AVTO = Path("/srv/reels-generator/avto")
PULT = Path("/root/.local/share/mikhail-mission-control/state.sqlite3")
GEN_DB = Path("/srv/reels-generator/data/db.sqlite")
OUT = KOUCH / "stranica" / "index.html"
e = lambda s: html.escape(str(s or ""))


def jl(p):
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()] if p.exists() else []


def pult_signaly():
    out = {"zastryalo": [], "mihail": [], "razbros": Counter()}
    try:
        c = sqlite3.connect(f"file:{PULT}?mode=ro", uri=True)
        d = json.loads(c.execute("select payload from ledger").fetchone()[0])
        proj = {p["id"]: p.get("name") or p["id"] for p in d["projects"]}
        byid = {t["id"]: t for t in d["tasks"]}
        now = datetime.now(timezone.utc)
        for t in d["tasks"]:
            if t["status"] not in ("doing", "todo", "blocked", "review"):
                continue
            title = t["title"].replace("[Claude] ", "").replace("[Codex] ", "").replace("[Гермес] ", "")
            try:
                age = (now - datetime.fromisoformat(t.get("updated_at"))).days
            except Exception:
                age = 0
            if t["status"] == "doing" and age >= 3:
                out["zastryalo"].append((age, proj.get(t["project_id"], ""), title, t.get("next_action", "")))
            if "[Михаил]" in t["title"]:
                out["mihail"].append((age, title.replace("[Михаил] ", ""), t.get("next_action", "")))
        since = (now - timedelta(days=7)).isoformat()
        for (tid,) in c.execute("select task_id from events where at>? and actor!='cron'", (since,)):
            p = byid.get(tid, {}).get("project_id")
            if p:
                out["razbros"][proj.get(p, p)] += 1
        out["zastryalo"].sort(reverse=True); out["mihail"].sort(reverse=True)
    except Exception as ex:
        out["oshibka"] = str(ex)
    return out


def podlozhek_svobodno():
    try:
        c = sqlite3.connect(f"file:{GEN_DB}?mode=ro", uri=True)
        return c.execute("select count(*) from items where kind='podlozhka' and coalesce(used,0)=0").fetchone()[0]
    except Exception:
        return None


LIVE_JS = r"""<script>
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];
async function api(p,b){const r=await fetch(p,{method:b?'POST':'GET',headers:{'Content-Type':'application/json'},body:b?JSON.stringify(b):undefined});
 const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||r.status);return j}
$$('.hooks').forEach(c=>{
 const all=c.querySelector('.all');if(!all)return;
 all.onclick=()=>{const xs=c.querySelectorAll('.pick'),on=[...xs].every(x=>x.checked);xs.forEach(x=>x.checked=!on)};
 c.querySelector('.go').onclick=async ev=>{const vz=[...c.querySelectorAll('.pick:checked')].map(x=>+x.value);
  if(!vz.length){alert('Отметь хотя бы один хук');return}
  const zam={};c.querySelectorAll('.htx').forEach(t=>{if(t.value.trim()!==t.dataset.orig)zam[t.dataset.n]=t.value.trim()});
  ev.target.disabled=true;ev.target.textContent='Собираю… ролики придут в чат публикатора';
  try{await api('/api/otbor',{seriya:c.dataset.seriya,vzyat:vz,zamena:zam,per_day:+c.querySelector('.pd').value||3});loadChat();wait()}
  catch(e){alert(e.message);ev.target.disabled=false}}});
$$('.sogl').forEach(c=>{const s=c.dataset.seriya;
 c.querySelectorAll('.rl').forEach(r=>{const n=+r.dataset.n;
  r.querySelector('.zam').onclick=async ev=>{ev.target.disabled=true;ev.target.textContent='Пересобираю…';
   try{await api('/api/zamena',{seriya:s,n});wait(()=>location.reload())}catch(e){alert(e.message);ev.target.disabled=false}};
  r.querySelector('.ubr').onclick=async ev=>{if(!confirm('Не отправлять №'+n+'?'))return;ev.target.disabled=true;
   try{await api('/api/ubrat',{seriya:s,n});wait(()=>location.reload())}catch(e){alert(e.message);ev.target.disabled=false}}});
 c.querySelector('.otp').onclick=async ev=>{ev.target.disabled=true;ev.target.textContent='Отправляю в публикатор…';
  try{await api('/api/otpravit',{seriya:s});loadChat();wait(()=>location.reload())}catch(e){alert(e.message);ev.target.disabled=false}}});
const sp=$('.savepv');if(sp)sp.onclick=async()=>{const v=$$('.pv input').filter(i=>i.value!=='').map(i=>({reel:i.dataset.reel,prosmotry:+i.value}));
 if(!v.length)return;sp.disabled=true;await api('/api/prosmotry',{items:v});location.reload()};
const mo=$('.more');if(mo)mo.onclick=async()=>{mo.disabled=true;mo.textContent='Пишу хуки… около минуты';await api('/api/huki',{});wait(()=>location.reload())};
let busy=false;
const esc=t=>t.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
async function loadChat(){const j=await api('/api/chat');const box=$('#msgs');if(!box)return j;const at=box.scrollHeight-box.scrollTop-box.clientHeight<40;
 box.innerHTML=j.msgs.map(m=>`<div class="m ${m.ot}"><small>${m.ot==='mikhail'?'Ты':'Пинатель'} · ${m.at.slice(8,10)}.${m.at.slice(5,7)} ${m.at.slice(11,16)}</small>${esc(m.tekst)}</div>`).join('')+(j.busy?`<div class="m pinatel"><small>Пинатель</small>${esc(j.busy)}…</div>`:'');
 if(at||busy)box.scrollTop=box.scrollHeight;busy=!!j.busy;return j}
function wait(done){const t=setInterval(async()=>{const j=await loadChat();if(!j.busy){clearInterval(t);done&&done()}},2500)}
$('#mb').onclick=async()=>{const t=$('#mt').value.trim();if(!t)return;$('#mt').value='';busy=true;await api('/api/chat',{tekst:t});await loadChat();wait()};
$('#mt').addEventListener('keydown',e=>{if(e.key==='Enter'&&(e.ctrlKey||e.metaKey))$('#mb').click()});
loadChat().then(j=>{if(j&&j.busy)wait()});

</script>"""


def build(live=False):
    plan = json.loads((KOUCH / "plan.json").read_text())
    zh = jl(AVTO / "zhurnal.jsonl")
    gip = json.loads((AVTO / "gipotezy.json").read_text())["gipotezy"] if (AVTO / "gipotezy.json").exists() else []
    chern = []
    for p in sorted((AVTO / "chernoviki").glob("*.json")) if (AVTO / "chernoviki").exists() else []:
        ch = json.loads(p.read_text())
        if ch.get("status") in ("zhdyot_otbora", "na_soglasovanii"):
            chern.append(ch)
    sig = pult_signaly()
    svob = podlozhek_svobodno()

    # прогресс недели
    rils = [r for r in zh if r.get("data") != "ОБРАЗЕЦ"]
    po_gip = Counter(r["gipoteza"] for r in rils)
    prosm = {}
    for r in rils:
        if r.get("prosmotry") is not None:
            prosm.setdefault(r["gipoteza"], []).append(int(r["prosmotry"]))
    metr = {"vylozheno": len(rils), "gipotez": len(po_gip)}

    def bar(v, cel):
        pr = min(100, round(100 * v / cel)) if cel else 0
        return f'<div class="bar"><i style="width:{pr}%"></i></div><div class="num">{v} из {cel}</div>'

    celi = "".join(
        f'<li><div class="ct">{e(c["tekst"])}</div>{bar(metr.get(c["metrika"], 0), c["cel"]) if c.get("metrika") else ""}</li>'
        for c in plan.get("celi_nedeli", []))
    segodnya = "".join(
        f'<li><label><input type="checkbox" data-k="{i}"><span>{e(t["tekst"])}</span></label><em>{e(t.get("vremya"))}</em></li>'
        for i, t in enumerate(plan.get("segodnya", [])))

    hooks_html = ""
    for ch in chern:
        g = ch["gipoteza"]
        if ch.get("status") == "na_soglasovanii":
            rl = ch.get("soglasovanie", {}).get("roliki", [])
            if live:
                kart = "".join(
                    f'<div class="rl" data-n="{r["n"]}"><img src="/kadry/{e(r["kadr"])}" loading="lazy">'
                    f'<div class="rlt">№{r["n"]} · {e(r["data"])}</div><div class="muted rlh">{e(r["hook"])}</div>'
                    f'<button class="ghost zam">Другая подложка</button><button class="ghost ubr">Не отправлять</button></div>'
                    for r in rl)
                hooks_html += (f'<div class="card sogl warn" data-seriya="{e(ch["seriya"])}"><h3>Проверь ролики · {e(g["id"])} «{e(g["nazvanie"])}»</h3>'
                               f'<p class="muted">В публикатор ещё ничего не ушло. Не нравится подложка — «Другая подложка». Всё ок — «Отправить».</p>'
                               f'<div class="rlg">{kart}</div>'
                               f'<button class="otp">Всё ок — отправить {len(rl)} в публикатор →</button></div>')
            else:
                hooks_html += (f'<div class="card warn"><h3>Ролики ждут проверки · {e(g["id"])} «{e(g["nazvanie"])}»</h3>'
                               f'<p class="hint">{len(rl)} роликов собраны и ждут твоего «Отправить» на странице пинателя.</p></div>')
            continue
        if live:
            items = "".join(f'<li class="hk"><label><input type="checkbox" class="pick" value="{i}"></label>'
                            f'<textarea class="htx" data-n="{i}" data-orig="{e(h["hook"])}" rows="2">{e(h["hook"])}</textarea></li>'
                            for i, h in enumerate(ch["hooks"], 1))
            hooks_html += (f'<div class="card hooks" data-seriya="{e(ch["seriya"])}"><h3>Выбери хуки · {e(g["id"])} «{e(g["nazvanie"])}»</h3>'
                           f'<p class="muted">{e(g["ugol"])}</p><ol class="hl">{items}</ol>'
                           f'<div class="row"><button class="ghost all">Отметить все</button>'
                           f'<label class="muted">в день <input class="pd" type="number" min="1" max="10" value="3"></label></div>'
                           f'<button class="go">Собрать ролики из отмеченных →</button>'
                           f'<p class="muted">Текст можно поправить прямо в строке. Сначала ролики появятся здесь на проверку, в публикатор — после твоего «Отправить».</p></div>')
            continue
        items = "".join(f"<li>{e(h['hook'])}</li>" for h in ch["hooks"])
        hooks_html += (f'<div class="card hooks"><h3>Ждут твоего отбора · {e(g["id"])} «{e(g["nazvanie"])}»</h3>'
                       f'<p class="muted">{e(g["ugol"])}</p><ol>{items}</ol>'
                       f'<p class="hint">Ответь пинателю номерами: <b>1,3,5-9</b> или <b>все</b>. Правка: <b>4 = свой текст</b>. '
                       f'Ролики соберутся и придут на проверку на страницу.</p></div>')

    st_name = {"v_rabote": "в работе", "pauza": "пауза", "pobeditel": "победитель", "otbroshena": "отброшена"}
    gip_rows = ""
    for g in gip:
        v = prosm.get(g["id"], [])
        med = sorted(v)[len(v) // 2] if v else None
        gip_rows += (f'<tr class="s-{e(g.get("status"))}"><td><b>{e(g["id"])}</b></td><td>{e(g["nazvanie"])}'
                     f'<div class="muted">{e(g["ugol"])}</div></td><td class="c">{po_gip.get(g["id"], 0)}</td>'
                     f'<td class="c">{med if med is not None else "—"}</td><td>{e(st_name.get(g.get("status"), g.get("status")))}</td></tr>')

    zastr = "".join(f'<li><b>{a} дн.</b> {e(t)} <span class="muted">· {e(p)}</span></li>' for a, p, t, n in sig["zastryalo"][:6])
    mih = "".join(f'<li>{e(t)}{f"<div class=muted>{e(n)}</div>" if n else ""}</li>' for a, t, n in sig["mihail"][:6])
    razb = sig["razbros"]
    razbros_txt = ""
    if razb:
        top = razb.most_common()
        razbros_txt = (f'<p>За 7 дней работа шла по <b>{len(top)}</b> направлениям: '
                       + ", ".join(f"{e(k)} ({v})" for k, v in top[:6])
                       + ('. Фокус размазан — на этой неделе всё, что не рилсы, ждёт.' if len(top) > 3 else '.') + '</p>')
    ne = "".join(f"<li>{e(x)}</li>" for x in plan.get("ne_delaem", []))
    park = "".join(f"<li>{e(x)}</li>" for x in plan.get("parkovka", []))
    ritm = "".join(f"<li>{e(x)}</li>" for x in plan.get("ritm", []))
    ist = "".join(f'<li><b>{e(x["data"])}</b> {e(x["tekst"])}</li>' for x in plan.get("istoriya", [])[-6:][::-1])
    svob_txt = ("" if svob is None else
                f'<div class="card {"warn" if svob < 15 else ""}"><h3>Подложки</h3><p>Свободных в генераторе: <b>{svob}</b>. '
                + ("Хватит меньше чем на неделю — залей новые или размножь в генераторе." if svob < 21 else "На неделю хватит.") + '</p></div>')
    zhivye = ""
    if live:
        bez = [r for r in zh if r.get("prosmotry") is None and r.get("data") not in (None, "ОБРАЗЕЦ")]
        if bez:
            rows = "".join(f'<li class="pv"><span><b>{e(r["data"])} · {e(r["gipoteza"])} №{r["n"]}</b> {e(r["hook"])}</span>'
                           f'<input type="number" min="0" placeholder="просм." data-reel="{e(r["reel"])}"></li>' for r in bez[-15:])
            zhivye += (f'<h2>Просмотры роликов</h2><div class="card"><ul class="pvl">{rows}</ul>'
                       f'<button class="savepv">Сохранить просмотры</button><p class="muted">Впиши цифры из Инсты, пустые пропусти.</p></div>')
        zhivye += ('<h2 id="chat">Чат с пинателем</h2><div class="card chat"><div id="msgs"></div>'
                   '<div class="send"><textarea id="mt" rows="2" placeholder="Что сделал, где застрял, что поправить…"></textarea>'
                   '<button id="mb">→</button></div><div class="row"><button class="ghost more">Ещё 15 хуков на другую гипотезу</button></div></div>'
                   '<a class="fab" href="#chat">💬</a>')
    per = plan.get("period", {})
    now = datetime.now(MSK).strftime("%d.%m %H:%M")

    page = f"""<!doctype html><html lang="ru"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">
<title>Пинатель</title><style>
:root{{--bg:#1d1e21;--card:#26282c;--line:#34373c;--tx:#f1efe9;--mu:#a3a29c;--ac:#E87A3E;--ok:#7bd88f}}
*{{box-sizing:border-box}}body{{margin:0;background:var(--bg);color:var(--tx);font:17px/1.5 -apple-system,Segoe UI,Roboto,sans-serif}}
.w{{max-width:760px;margin:0 auto;padding:20px 16px 60px}}
header{{display:flex;justify-content:space-between;align-items:baseline;gap:12px;margin-bottom:6px}}
h1{{font-size:28px;margin:0}}h2{{font-size:15px;letter-spacing:.06em;text-transform:uppercase;color:var(--mu);margin:30px 0 10px}}
h3{{margin:0 0 8px;font-size:18px}}.muted{{color:var(--mu);font-size:14px}}
.fokus{{background:var(--ac);color:#1d1e21;border-radius:16px;padding:18px 18px 16px;margin:14px 0}}
.fokus b{{display:block;font-size:22px;line-height:1.25;margin-bottom:6px}}.fokus p{{margin:0;font-size:15px}}
.pinok{{border-left:4px solid var(--ac);padding:4px 0 4px 14px;font-size:18px;margin:18px 0}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:14px;padding:16px;margin:10px 0}}
.card.warn{{border-color:var(--ac)}}ul,ol{{margin:0;padding-left:20px}}li{{margin:6px 0}}
.today{{list-style:none;padding:0}}.today li{{display:flex;justify-content:space-between;gap:10px;background:var(--card);border:1px solid var(--line);border-radius:12px;padding:14px;margin:8px 0}}
.today label{{display:flex;gap:12px;align-items:flex-start;cursor:pointer}}.today input{{width:22px;height:22px;accent-color:var(--ac);flex:none;margin-top:2px}}
.today input:checked+span{{text-decoration:line-through;color:var(--mu)}}.today em{{color:var(--mu);font-style:normal;font-size:14px;white-space:nowrap}}
.goals{{list-style:none;padding:0}}.goals li{{margin:12px 0}}.bar{{height:10px;background:var(--line);border-radius:6px;overflow:hidden;margin-top:6px}}
.bar i{{display:block;height:100%;background:var(--ac)}}.num{{font-size:13px;color:var(--mu);margin-top:3px}}
.rlg{{display:grid;grid-template-columns:repeat(auto-fill,minmax(150px,1fr));gap:10px;margin:10px 0}}.rl{{background:#1d1e21;border:1px solid var(--line);border-radius:12px;padding:6px}}.rl img{{width:100%;border-radius:8px;display:block}}.rlt{{font-weight:700;margin-top:6px}}.rlh{{font-size:13px;line-height:1.3}}.rl button{{width:100%;margin-top:6px;padding:8px;font-size:14px}}.hooks ol li{{font-size:17px}}.hint{{background:#33302b;border-radius:10px;padding:10px 12px;font-size:15px;margin:12px 0 0}}
table{{width:100%;border-collapse:collapse;font-size:15px}}td,th{{padding:9px 6px;border-bottom:1px solid var(--line);vertical-align:top;text-align:left}}
th{{color:var(--mu);font-weight:500;font-size:13px}}.c{{text-align:center}}tr.s-pobeditel td{{color:var(--ok)}}tr.s-otbroshena td{{opacity:.45}}
.hk{{display:flex;gap:10px;align-items:flex-start;list-style:none;margin:8px 0}}.hl{{padding:0}}
.hk input{{width:24px;height:24px;accent-color:var(--ac);margin-top:8px}}.htx{{flex:1;background:#1d1e21;color:var(--tx);border:1px solid var(--line);border-radius:10px;padding:8px 10px;font:inherit;resize:vertical}}
button{{font:inherit;border:0;border-radius:12px;padding:13px 16px;background:var(--ac);color:#1d1e21;font-weight:700;cursor:pointer;width:100%;margin-top:10px}}
button.ghost{{background:transparent;color:var(--tx);border:1px solid var(--line);font-weight:500;width:auto}}button:disabled{{opacity:.5}}
.row{{display:flex;gap:10px;align-items:center;justify-content:space-between;flex-wrap:wrap}}.pd{{width:56px;background:#1d1e21;color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:6px}}
.pvl{{list-style:none;padding:0}}.pv{{display:flex;gap:10px;justify-content:space-between;align-items:center;border-bottom:1px solid var(--line);padding:8px 0;font-size:15px}}
.pv input{{width:96px;background:#1d1e21;color:var(--tx);border:1px solid var(--line);border-radius:8px;padding:8px;font:inherit}}
#msgs{{max-height:420px;overflow-y:auto;display:flex;flex-direction:column;gap:8px}}.m{{padding:10px 12px;border-radius:12px;max-width:88%;white-space:pre-wrap;font-size:16px}}
.m.mikhail{{align-self:flex-end;background:#3a342c}}.m.pinatel{{align-self:flex-start;background:#1d1e21;border:1px solid var(--line)}}.m small{{display:block;color:var(--mu);font-size:12px}}
.send{{display:flex;gap:8px;margin-top:12px}}.send textarea{{flex:1;background:#1d1e21;color:var(--tx);border:1px solid var(--line);border-radius:12px;padding:10px;font:inherit}}.send button{{width:56px;margin:0}}
.fab{{position:fixed;right:16px;bottom:16px;width:56px;height:56px;border-radius:50%;background:var(--ac);display:flex;align-items:center;justify-content:center;font-size:26px;text-decoration:none;box-shadow:0 6px 20px #0008}}
.two{{display:grid;grid-template-columns:1fr 1fr;gap:10px}}@media(max-width:620px){{.two{{grid-template-columns:1fr}}h1{{font-size:24px}}}}
</style></head><body><div class="w">
<header><h1>Пинатель</h1><span class="muted">обновлено {now}</span></header>
<div class="muted">{e(per.get("nazvanie"))} · {e(per.get("s"))}–{e(per.get("po"))}</div>
<div class="fokus"><b>{e(plan.get("fokus"))}</b><p>{e(plan.get("pochemu"))}</p></div>
<div class="pinok">{e(plan.get("pinok"))}</div>

<h2>Сегодня</h2><ul class="today">{segodnya}</ul>
{hooks_html}

{zhivye}
<h2>Цели недели</h2><div class="card"><ul class="goals">{celi}</ul></div>
<h2>Как идёт день</h2><div class="card"><ol>{ritm}</ol></div>

<h2>Гипотезы рилсов</h2><div class="card"><table><tr><th></th><th>Гипотеза</th><th class="c">Роликов</th><th class="c">Просмотры (медиана)</th><th>Статус</th></tr>{gip_rows}</table>
<p class="muted">Просмотры пишем с твоих скринов. Победитель — только когда есть цифры минимум по 5 роликам.</p></div>
{svob_txt}

<h2>Где встали</h2>
<div class="card">{razbros_txt}{f"<h3>Висит без движения</h3><ul>{zastr}</ul>" if zastr else ""}
{f"<h3 style='margin-top:14px'>Ждёт тебя</h3><ul>{mih}</ul>" if mih else ""}</div>

<div class="two"><div><h2>Сейчас не делаем</h2><div class="card"><ul>{ne}</ul></div></div>
<div><h2>Парковка</h2><div class="card"><ul>{park}</ul></div></div></div>
<h2>История</h2><div class="card"><ul>{ist}</ul></div>
</div><script>
const K='pinatel-'+{json.dumps(plan.get("obnovleno", ""))};const s=JSON.parse(localStorage.getItem(K)||'{{}}');
document.querySelectorAll('.today input').forEach(i=>{{i.checked=!!s[i.dataset.k];i.onchange=()=>{{s[i.dataset.k]=i.checked;localStorage.setItem(K,JSON.stringify(s))}}}});
</script>{LIVE_JS if live else ""}</body></html>"""
    return page


def main():
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(build(False))
    print("Страница:", OUT)


if __name__ == "__main__":
    main()
