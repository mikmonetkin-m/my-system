"""Праздничная бирка-призыв в стиле картинки поверх чистого мастера (без генерации).
uv run --no-project --with pillow python festive_tag.py raw/N.png final/N.png gingerbread
Темы: velvet, gingerbread, chalet, spring, ice. Новую тему добавляй в THEMES.
Текст призыва меняй в LINE1/LINE2; он должен совпадать с реальной выдачей бота.
"""
import sys, math
from PIL import Image, ImageDraw, ImageFont, ImageFilter, ImageOps

FONTS = "/root/Claude/сontent-factory/pinterest-autopilot/assets/fonts/"
LINE1 = "50 промптов для AI-фото"
LINE2 = "в подарок по ссылке"

THEMES = {
    "velvet": dict(top=(128, 18, 34), bot=(80, 8, 20), alpha=245, border=(232, 196, 120), inner=(232, 196, 120, 140),
                   text=(255, 232, 170), shadow=(40, 0, 5, 200), star=(255, 244, 205), glow=(255, 230, 160), icing=False),
    "gingerbread": dict(top=(176, 104, 52), bot=(132, 72, 32), alpha=250, border=(255, 252, 245), inner=None,
                        text=(255, 252, 245), shadow=(70, 30, 8, 220), star=(255, 250, 235), glow=(255, 214, 150), icing=True),
    "chalet": dict(top=(246, 236, 218), bot=(226, 210, 184), alpha=245, border=(150, 30, 34), inner=(150, 30, 34, 120),
                   text=(150, 26, 32), shadow=(255, 255, 255, 160), star=(255, 236, 180), glow=(255, 200, 120), icing=False),
    "spring": dict(top=(10, 92, 100), bot=(6, 52, 64), alpha=235, border=(120, 230, 225), inner=(120, 230, 225, 110),
                   text=(255, 222, 150), shadow=(0, 20, 25, 210), star=(220, 255, 250), glow=(140, 255, 240), icing=False),
    "ice": dict(top=(70, 120, 190), bot=(30, 60, 130), alpha=215, border=(225, 240, 255), inner=(200, 230, 255, 130),
                text=(255, 255, 255), shadow=(10, 20, 70, 220), star=(255, 236, 170), glow=(150, 210, 255), icing=False),
}

src, out = sys.argv[1], sys.argv[2]
name = sys.argv[3] if len(sys.argv) > 3 else "velvet"
T = THEMES[name]
# Preserve the source's proportions: never stretch a portrait into the target.
source = ImageOps.exif_transpose(Image.open(src)).convert("RGB")
fitted = ImageOps.contain(source, (1000, 1500), Image.Resampling.LANCZOS)
if fitted.size == (1000, 1500):
    im = fitted.convert("RGBA")
else:
    # Extend only margins; keep the complete foreground and original intact.
    background = ImageOps.fit(source, (1000, 1500), method=Image.Resampling.LANCZOS)
    background = background.filter(ImageFilter.GaussianBlur(36))
    x, y = (1000 - fitted.width) // 2, (1500 - fitted.height) // 2
    edge_mask = Image.new("L", fitted.size, 255)
    edges = ImageDraw.Draw(edge_mask)
    for k in range(14):
        alpha = int(255 * k / 14)
        if x:
            edges.line((k, 0, k, fitted.height), fill=alpha)
            edges.line((fitted.width - 1 - k, 0, fitted.width - 1 - k, fitted.height), fill=alpha)
        if y:
            edges.line((0, k, fitted.width, k), fill=alpha)
            edges.line((0, fitted.height - 1 - k, fitted.width, fitted.height - 1 - k), fill=alpha)
    background.paste(fitted, (x, y), edge_mask)
    im = background.convert("RGBA")
W, H = im.size

def caveat(size, wght):
    f = ImageFont.truetype(FONTS + "Caveat-Variable.ttf", size)
    try:
        f.set_variation_by_axes([wght])
    except Exception:
        pass
    return f
f1, f2 = caveat(64, 700), caveat(50, 650)

tmp = ImageDraw.Draw(im)
w1 = tmp.textlength(LINE1, font=f1); w2 = tmp.textlength(LINE2, font=f2)
tw, th = int(max(w1, w2) + 120), 170
tx, ty = (W - tw) // 2, H - th - 95
R = 38

layer = Image.new("RGBA", im.size, (0, 0, 0, 0))
sh = Image.new("RGBA", im.size, (0, 0, 0, 0))
ImageDraw.Draw(sh).rounded_rectangle([tx + 6, ty + 12, tx + tw + 6, ty + th + 12], R, fill=(15, 8, 5, 140))
layer = Image.alpha_composite(layer, sh.filter(ImageFilter.GaussianBlur(14)))

grad = Image.new("RGBA", im.size, (0, 0, 0, 0))
d = ImageDraw.Draw(grad)
for i in range(th):
    t = i / th
    c = tuple(int(T["top"][k] + (T["bot"][k] - T["top"][k]) * t) for k in range(3)) + (T["alpha"],)
    d.line([(tx, ty + i), (tx + tw, ty + i)], fill=c)
mask = Image.new("L", im.size, 0)
ImageDraw.Draw(mask).rounded_rectangle([tx, ty, tx + tw, ty + th], R, fill=255)
grad.putalpha(Image.composite(grad.getchannel("A"), Image.new("L", im.size, 0), mask))
layer = Image.alpha_composite(layer, grad)
d = ImageDraw.Draw(layer)

if T["icing"]:
    d.rounded_rectangle([tx, ty, tx + tw, ty + th], R, outline=T["border"] + (255,), width=7)
    for x in range(tx + R, tx + tw - R + 1, 34):  # только верхний ряд: нижний задевает вторую строку
        d.ellipse([x - 5, ty + 13, x + 5, ty + 23], fill=T["border"] + (255,))
else:
    d.rounded_rectangle([tx, ty, tx + tw, ty + th], R, outline=T["border"] + (255,), width=5)
    if T["inner"]:
        d.rounded_rectangle([tx + 12, ty + 12, tx + tw - 12, ty + th - 12], R - 10, outline=T["inner"], width=2)

def gtext(x, y, s, f):
    d.text((x + 2, y + 3), s, font=f, fill=T["shadow"])
    d.text((x, y), s, font=f, fill=T["text"] + (255,))
yoff = 10 if T["icing"] else 0
gtext(tx + (tw - w1) / 2, ty + 22 + yoff, LINE1, f1)
gtext(tx + (tw - w2) / 2, ty + 96 + yoff, LINE2, f2)

def star(cx, cy, r):
    pts = []
    for k in range(8):
        rr = r if k % 2 == 0 else r * 0.28
        ang = math.pi / 4 * k - math.pi / 2
        pts.append((cx + rr * math.cos(ang), cy + rr * math.sin(ang)))
    glow = Image.new("RGBA", im.size, (0, 0, 0, 0))
    ImageDraw.Draw(glow).ellipse([cx - r * 0.9, cy - r * 0.9, cx + r * 0.9, cy + r * 0.9], fill=T["glow"] + (115,))
    return glow.filter(ImageFilter.GaussianBlur(r * 0.5)), pts

for cx, cy, r in [(tx - 10, ty + 10, 30), (tx + tw + 6, ty + th - 30, 24), (tx + tw - 40, ty - 18, 18),
                  (tx + 40, ty + th + 14, 14), (tx + tw * 0.55, ty - 14, 11)]:
    g, pts = star(cx, cy, r)
    layer = Image.alpha_composite(layer, g)
    ImageDraw.Draw(layer).polygon(pts, fill=T["star"] + (255,))

res = Image.alpha_composite(im, layer).convert("RGB")
res.save(out)
print("OK", out, res.size, name)
