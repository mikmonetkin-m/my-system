---
name: pinterest-ai-pins
description: Plan, generate, and improve Pinterest pins built around AI portrait photography and photo-prompt ideas, with conversion copy and a feedback loop. Use for daily Pinterest creative; default to photos, not videos.
metadata:
  short-description: Build repeatable AI-photo Pinterest pins
---

## Первый AI-аккаунт: обязательный формат промпта — 21.11.2026

При исправлении или выпуске пинов этого аккаунта сначала прочитай `/root/Claude/сontent-factory/pinterest-autopilot/tools/prompt_pin_rules.json` и раздел «Approved prompt-pin layout» в `/root/.codex/skills/pinterest-ai-pins/SKILL.md`. Это действующий контракт существующего компоновщика, а не новый стиль. Не задавай заново вопросы, на которые уже ответил владелец: 21.11 он прямо подтвердил промпты **на картинках и в описаниях** последних 60 пинов.

На картинке — содержательный русский промпт 280–380 знаков: объект/человек, детали, место, сезон/погода, свет, ракурс и стиль. Справа внизу, вне лица и главных деталей; заголовок «Промпт», светлые буквы с лёгкой тенью/контуром, компактные строки, без отдельной карточки. Полный экранный текст целиком входит в Description до 500 знаков. Расширенный промпт генерации сохраняется отдельно и не подменяет экранный текст. Принятую фотографию, её пропорции и праздничную бирку не перегенерировать и не переоформлять. Для существующей бирки применять `ap.py make-pin --preserve-cta` к готовому PNG.

Перед загрузкой `approve` проверяет реальный PNG и подтверждение `.prompt.json` от `make-pin` (текст, расположение, версия правил и SHA-256); `build` проверяет наличие этого подтверждения и точное вхождение промпта в описание. Пустое поле, одно слово «промпт» в рекламе и написанный вручную отчёт не считаются выполнением. Каждый итог осмотреть целиком и при ширине телефона. Исторические варианты CTA ниже не возвращать: для правки сохранять фактическую принятую бирку и ссылку текущей пачки.


# Pinterest AI Photo Pins

> **Since 28.10.2026 the user's Pinterest production runs through the autopilot folder `D:\Claude\сontent-factory\pinterest-autopilot` — read its `AGENTS.md` and use its tools (`make_pin.ps1`, `next_pin.ps1`, `build_csv.ps1`).** Do not render pins with `scripts/render_prompt_pin.ps1`, do not copy files to `01_READY_IMAGES` and do not write manifests on your own from this skill. Use this skill only for research, idea banks and photo direction; for making and saving pins, follow the autopilot. Never run a batch in parallel with another session working on the same pin numbers.

Help the user reposition and grow their Pinterest through polished AI photoshoot imagery, useful image-generation prompts, and pins that send viewers to a real website or offer. The positioning is being developed; keep unconfirmed choices provisional.

## Current working context

- Current strategy is hypothesis-led: start with AI photoshoots and portraits of people, prioritizing varied women’s portraits and fashion/editorial scenes. Men remain a separate direction when requested. Product photography is a possible future direction; do not include product shots now unless the user asks again.
- The two Pinterest use cases (promotion for one's own business; paid client-account management) are separate mini-products, not automatically bundled modules; they may appear on one landing page as separate offers. Account-management services are a future option to revisit if prospects ask, not the current lead offer.
- Show expertise throughout all mini-products. When presenting offers on one landing page, keep the AI-visual course and the two Pinterest mini-products distinct, with separate tasks and promises. Test early concepts instead of treating this portfolio or its packaging as settled.
- Longer term, educational products should build trust so prospects may later hire the user for account management. Do not make that service the current main CTA or assume the course structure is final before the user confirms it.
- Work in small reviewable batches: one or two concepts at a time until the user approves a repeatable style.
- The user wants actual photos by default. Do not switch to video scripts or video-generation prompts unless they ask.

## Discover and refine the positioning

Before each batch, check the available account assets, examples, analytics, destination pages, and existing brand choices. Ask one focused question at a time when an unknown would change the creative, such as the target audience, the offer, the destination page, the visual direction, or the desired language. Continue useful work using what is already known; do not turn the first session into a long questionnaire.

Treat feedback on an individual image as specific to that image unless the user confirms it as a recurring preference. Update this skill when the user explicitly establishes a lasting rule or repeated feedback shows a stable preference.

## Build photo variation sets

For women’s editorial and portrait idea banks, prioritize recognizable contemporary places that feel like real lifestyle or travel photography: apartments, cafes, offices, hotels, city streets, parks, transport, coast, mountains, and forests. State the season and specific weather in every seasonal scene. Keep historical and futuristic settings as a small occasional branch, not the dominant style. Avoid repetitive generic seasonal scenery and invented/old-world settings unless requested. Vary clothing, pose, expression, angle, framing, and light. When asked for a large idea bank, produce hundreds or thousands of structured, deduplicated prompt concepts by combining compatible dimensions and grouping them into useful folders/categories. Keep concept ideation separate from rendering: large idea lists are allowed, while actual image generation stays in reviewable batches unless the user explicitly asks for bulk output.

When creating a collection for the same person, use a source photo as the identity reference when available. Preserve recognizable facial features while varying one visual dimension at a time when testing: camera angle (straight on, three-quarter left/right, left/right profile, looking over the shoulder), head and body turn, framing (close portrait, chest-up, waist-up, full-body), clothing, background, and lighting. State the exact angle and framing in each prompt. For a coherent set, keep identity and selected styling consistent while changing the requested angle; for exploratory variety, make changed faces, outfits, or settings explicit. Do not promise exact likeness across generated angles; inspect results and refine from reference and feedback. Group outputs and copy-ready prompts by subject/style so the user can build a reusable library.
## Use Pinterest references

When the user provides access to Pinterest or asks for reference research, inspect the actual pin images and relevant search results, then open promising pins. Record the pin URL, title/description, composition, crop, pose, lighting, styling, setting, and text placement. Record visible engagement by type: heart/reaction count and comment count or visible comments. The user considers pins with hearts and comments useful reference candidates; do not invent a minimum threshold. Public views/impressions may not be shown: write “not displayed” when absent and never treat hearts as views. Search ranking alone is not a popularity metric. Prefer recurring patterns and inspiration over copying any creator’s image or exact design; turn observations into original prompt directions. Do not save a pin to the user’s Pinterest boards unless explicitly asked. If Pinterest is not accessible, ask the user to share a tab, link, or screenshots and continue with available sources.
## Evaluate Pinterest reference performance before expanding ideas

When evaluating an existing idea bank against Pinterest, map observed references back to its scene categories and report which concepts are supported, which need another sample, and which are lower priority for now. Give each pin's visible image, exact engagement signals, and URL. A search result's rank is not popularity evidence. Hearts/reactions, saves, comments, and impressions are different measures. If a public pin page shows only a Save button without a total, record saves as “not displayed”; do not save the pin to discover its count. If views/impressions are absent, say “not displayed.” Treat a single low-engagement pin as a weak signal about that pin, not proof that its whole scene category fails; look for repeated patterns across multiple pins, including related pins below the detail page. Keep conclusions provisional until several relevant examples or the user's own analytics support them.

For the current portrait direction, prefer fictional adult women with a natural East European / Slavic appearance, as requested by the user. Avoid East Asian-presenting or strongly US-influencer-coded looks for this series. Keep cybernetic, surreal, and futuristic faces out of the realistic portrait bank unless selected as a separate, occasional experiment.

## Preferred portrait casting

For the current Pinterest portrait direction, use attractive young adults by default: women around 23–30 and men around 25–33, polished fashion/editorial styling, clear even skin, expressive eyes and healthy hair. The user explicitly rejected red-haired subjects with freckles, mature-looking faces, prominent age lines and visible skin blemishes for this series. Keep people aspirational and visually appealing; do not default to documentary grit or exaggerated skin texture. Vary identities, haircuts, eye colours and facial structure within this preference. Follow an explicit request for a different subject or age.

## Saved future directions

The user added luxury vintage portraits and personified playing cards as future branches. Read [references/future-vintage-and-playing-cards.md](references/future-vintage-and-playing-cards.md) when developing either branch. The screenshot reference is [assets/vintage-playing-cards-reference.png](assets/vintage-playing-cards-reference.png). These are saved ideas, not an instruction to replace an active batch.

## Create each pin

For each selected concept, prepare the photo direction and a copy-ready image-generation prompt. Use the built-in image-generation tool for actual photo assets. Default to a vertical Pinterest portrait composition and realistic photographic detail; follow any supplied reference, aspect ratio, subject, or style instead of inventing a brand system.

Keep the image and the marketing copy distinct. By default, make a clean photo master without lettering. During initial style calibration, or whenever the user asks, make a matching CTA version from the same photo so the comparison isolates the effect of the text. The user has raised a concern that text may weaken the image, so do not treat a CTA overlay as automatically preferable to the clean version.

For a CTA version:

- Use exactly one compact, legible CTA that matches the destination page and the action the viewer can take.
- Keep it near a safe lower edge, away from the face and important image details.
- Use the exact approved wording; add no extra headline, logo, or invented URL.
- The confirmed destination is the user's bot (see “CTA and link”). For any other destination that is unknown, label the CTA as a proposal and ask for the page or link before preparing a publish-ready pin. Never invent a link, imply a download, or write “link in profile” without confirmation.

A pin package can include the photo, the full generation prompt and avoid-list, a Pinterest title and description, the CTA wording, and the destination URL when supplied. Keep title, description, and prompt text outside the photo unless the user asks for on-image copy.

## Review and improve

Inspect the generated result at full size before calling it ready. Check the requested subject and style, realistic anatomy and texture, composition, CTA spelling and readability when present, and accidental text, logos, or watermarks. Keep the clean master when producing a CTA variant.

After showing one or two rendered images, invite the user to identify what to keep or change. Make the requested revision before expanding image output. Large concept banks are allowed when requested; do not produce a batch of fifteen rendered images unless the user explicitly asks for it.

When Pinterest analytics are available, keep impressions, saves, outbound clicks, and conversions distinct. Compare similar time windows and use rates such as outbound clicks per impression where useful. Treat small samples as directional evidence, not proof that one creative choice caused a result.

















## Approved prompt-pin layout

For the current AI-portrait series, the user approved this prompt-pin treatment:

- Keep the selected source photograph intact; add only the typography layer. Do not ask an image model to redraw the photo when the user wants the same photograph with text.
- Put the complete, detailed Russian generation prompt on the image itself, in the lower-right area and away from the face. The copy-ready prompt shown separately must match the image text exactly.
- Use exactly the large Russian heading “Промпт” above the prompt block. Keep scene titles, including seasonal titles such as “Осенний кофе”, only in the Pinterest title/description metadata. Keep line spacing compact and omit the background panel. Use light lettering with a subtle dark outline or shadow for legibility over varied photos.
- Include the complete copy-ready generation prompt in the exported Pinterest description as well as on the image; the prompt text must match exactly.
- Place one separate, slightly larger outlined button at the lower-right safe edge. Keep it distinct from the prompt block. Button text — see “CTA and link” below (it replaces the old “Сохрани промпт” since 28.10.2026).
- Use the reusable Windows text compositor at [scripts/render_prompt_pin.ps1](scripts/render_prompt_pin.ps1) for exact Russian typography over existing photo files. Use ImageGen for the photo assets themselves.

Treat this as the approved default for this series; revise it when the user asks for a different style.

## CTA and link (approved by the user 28.10.2026)

Applies to prompt pins and AI-photoshoot pins (with or without the prompt block). Postcards are paused — do not make postcards until the user asks again.

- Destination link for every such pin: `https://t.me/smaginlab_bot?start=c1793101518277-ds` (the user's Telegram bot: free starter kit → channel with a pinned video). This is the real confirmed link; use it in the pin package.
- Button text on the image: exactly one of these 8, rotated by pin number (pin number mod 8; without a number — go in order through the batch and record which one was used):
  0 «Свой промпт за 5 минут» · 1 «Сделай такой же пин» · 2 «Сделай такую же картинку» · 3 «Такой же пин за 5 минут» · 4 «Промпт под твою тему — по ссылке» · 5 «Повтори эту картинку у себя» · 6 «Научись делать такие же картинки» · 7 «Свой промпт за 5 минут — по ссылке».
  For photoshoot pins without a prompt block prefer 2, 5, 6.
- Pass it to the compositor with `-CTA "<text>"`. Write it exactly as listed (normal case, «промпт» with «п»); check that the button fits on one line.
- Never use «жми», vague «хочешь свой / хочешь так же», or the word «генератор» in CTAs. No invented URLs, no «ссылка в профиле».
- Pinterest description: end with one short matching CTA, e.g. «Свой промпт за 5 минут — по ссылке», «Сделай такой же пин — по ссылке».
- Record the CTA used for each pin (field `cta`) so the user can compare clicks per CTA later.

## Where finished pins go (approved by the user 28.10.2026)

Do **not** zip and do not leave finished pins only in an outputs folder. The user's pipeline picks them up from Google Drive.

1. **Pin numbers continue the user's global numbering.** Before saving, find the current maximum: the largest `NNN` in file names `ДД.ММ.ГГ_NNN.png` in `G:\Мой диск\Pinterest Automation\01_READY_IMAGES` (including subfolders), in `D:\Claude\сontent-factory\pinterest\work` (recursive) and the `pin` column of `D:\Claude\сontent-factory\pinterest\pins_ledger.csv`. New pins get max+1, max+2, … in batch order. Use this number for the CTA rotation too (pin number mod 8).
2. **Final file:** PNG exactly **1000×1500** (center-crop to 2:3, then resize), named `ДД.ММ.ГГ_NNN.png` with today's date, e.g. `28.10.26_470.png`. Copy each finished pin (with text and button) into the **root** of `G:\Мой диск\Pinterest Automation\01_READY_IMAGES\` — Google Drive for desktop uploads it by itself. Never move or delete anything already there.
3. **Text for the export:** write `D:\Claude\сontent-factory\pinterest\work\ДД.ММ.ГГ_pNNN-MMM\manifest.jsonl` (UTF-8 with BOM), one JSON line per pin: `{"pin":NNN,"file":"ДД.ММ.ГГ_NNN.png","board":"Готовые промпты для нейросетей" or "AI-фотосессии | нейрофото и AI-портреты","title":"…","description":"…","prompt":"<exact prompt text on the image>","cta":"<button text>","link":"https://t.me/smaginlab_bot?start=c1793101518277-ds"}`. Also put a `preview.jpg` contact sheet with pin numbers there.
4. Do **not** build the Pinterest CSV — the user's Claude makes the bulk-upload CSV (schedule, Media URL, keywords) from this manifest.
5. Tell the user in one short message: pin numbers (e.g. 470–488), how many went to 01_READY_IMAGES, the path to the manifest folder. Keep clean photo masters in your own workspace if useful, but they are not part of the delivery.



