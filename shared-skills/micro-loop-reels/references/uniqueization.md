# Уникализация подложек (метаданные + пиксели)

Готовый код: `/root/Claude/reels-bot/uniq.py` (CLI: `python3 uniq.py вход.mp4 -n 3 -o папка [--seed N]`, пишет `<stem>_report.json` с параметрами и аудитом) и `bot.py` (Telegram, только OWNER_ID, `/n 1–5`, файл ≤20 МБ). Сначала использовать их, не писать заново.

## Правила преобразования
- Без зума и движения: обрезка только СТАТИЧНАЯ 0,6–1,5% (одинаковая весь ролик) + scale обратно в 1080×1920. Никаких анимированных crop/zoompan.
- Не зеркалить (hflip) — лицо Михаила становится «чужим».
- Каждая копия со своим случайным набором: eq яркость ±0,025 / контраст 0,97–1,04 / насыщенность 0,95–1,06 / гамма, hue ±3°, `noise=alls=3..6:allf=t`, скорость ±1–3% (setpts + atempo при звуке), fps 25/29,97/30, CRF 18–22, случайный GOP.
- Ограничивать битрейт `-maxrate 12M -bufsize 24M`: зерно на CRF 18 раздувает 4-секундный клип до ~27 МБ, больше лимита бота.

## Чистка метаданных
- `-map_metadata -1 -map_chapters -1 -dn -sn`, `-fflags +bitexact -flags:v +bitexact -flags:a +bitexact`, `-metadata creation_time= -metadata:s handler_name= -metadata:s vendor_id= -metadata:s:v encoder=`.
- bitexact НЕ убирает строку `x264 - core … options` — она в SEI внутри потока; удалять `-bsf:v filter_units=remove_types=6`. `-x264-params no-info=1` в этой сборке не помог.
- Исходники Flow/Veo несут `handler_name=ISO Media file produced by Google Inc. Created on: <дата>` — проверять, что исчезло.

## Проверка (обязательно перед «готово»)
1. `ffprobe -show_entries format_tags:stream_tags` — допустимы только major_brand/minor_version/compatible_brands/language/handler_name=VideoHandler.
2. Поиск по ВСЕМУ файлу конкретных маркеров: `lavf`, `lavc`, `x264 - core`, `videolan`, `c2pa`, `jumbf`, `<x:xmpmeta`, `google`, `created on`. Короткие маркеры вроде `xmp`/`exif` без регистра дают ложные совпадения в сжатых данных — не использовать.
3. Полный decode `ffmpeg -v error -i out.mp4 -f null -`.
4. Кадр исходника и копий рядом (hstack) — глазом без артефактов и цветового сдвига.

## Честно говорить
- Пиксельный водяной знак (SynthID) так не удаляется — не обещать.
- Токен бота пользователь кладёт сам в `/root/Claude/reels-bot/.env` (`BOT_TOKEN=`), не присылает в чат; отдельный бот, существующий `video-bot.service` не трогать без запроса.
