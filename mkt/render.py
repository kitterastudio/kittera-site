"""Reels видео угсрагч: 1080×1920, 30 кадр/сек, 10 секунд.

Кадр бүрийг Pillow-оор зурж ffmpeg-д дамжуулна (диск рүү кадр бичихгүй). Кредит, гадны үйлчилгээ хэрэггүй.
Дараалал: 0–1.15 с дэгээ бичвэр (эхний кадраас бүтэн харагдана) · 1.15–7.9 с асуултын карт · 7.7–10 с «тогло» гэсэн уриалга.
Хүн эхний секундэд гүйлгэх эсэхээ шийддэг тул дэгээ аажим гарч ирэхгүй, асуулт ~1.3 секундэд бүтэн харагдана.
Хөгжим: music={'path', 'start'} өгвөл тэр хэсгийг -16 LUFS болгож эхэнд, төгсгөлд намсгана; өгөөгүй бол чимээгүй.
Бичвэр бүгд дэлгэцийн голд: Instagram, Facebook-ийн товчнууд доод 20%, баруун захыг халхалдаг.
"""
import math
import os
import subprocess
from functools import lru_cache

from PIL import Image, ImageDraw, ImageFilter, ImageFont

W, H, FPS, SECS = 1080, 1920, 30, 10.0
HOOK_END, CARD_IN = 1.15, 1.15  # дэгээ бүрэн алга болсны дараа карт орно (давхцвал бичвэр бужигнана)

FONT_FILES = {'meowfess': '/fonts/Montserrat.ttf', 'twofess': '/fonts/Golos.ttf'}

# Тоглоом бүрийн өнгө, бичвэр. Meowfess = тоглоомын картын өнгө (багц бүр өөр), Twofess = цайвар дулаан.
STYLE = {
    'meowfess': {
        'name': 'Meowfess', 'url': 'meowfess.kittera.com', 'ink_on_bg': (255, 255, 255),
        'card_ink': (22, 14, 32), 'pill_bg': (255, 255, 255), 'pill_ink': (22, 14, 32),
        'cta': 'Найзуудтайгаа тогло', 'cta2': 'Үнэгүй · Бүртгэлгүй',
    },
    'twofess': {
        'name': 'Twofess', 'url': 'twofess.kittera.com', 'ink_on_bg': (31, 26, 23), 'bg': (247, 242, 238),
        'accent': (217, 68, 58), 'card_ink': (31, 26, 23), 'pill_bg': (217, 68, 58), 'pill_ink': (255, 255, 255),
        'cta': 'Хоёулаа хариулаад хамтдаа нээ', 'cta2': 'Үнэгүй · Бүртгэлгүй',
    },
}


@lru_cache(maxsize=64)
def font(game, size, weight):
    f = ImageFont.truetype(FONT_FILES[game], size)
    try:
        f.set_variation_by_axes([weight])
    except Exception:
        pass
    return f


def hex_rgb(h):
    h = h.lstrip('#')
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def wrap(draw, text, fnt, maxw):
    """Үгээр мөр таслана. Нэг үг дангаараа хэт урт бол тэр мөрөнд үлдээнэ (fit жижигрүүлнэ)."""
    lines, cur = [], ''
    for w in text.split():
        t = (cur + ' ' + w).strip()
        if not cur or draw.textlength(t, font=fnt) <= maxw:
            cur = t
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    return lines


def fit(draw, text, game, weight, maxw, maxh, start, minsize, lh=1.2):
    """Багтах хамгийн том үсгийн хэмжээ. Буцаана: (font, мөрүүд, хэмжээ)."""
    size = start
    while size >= minsize:
        f = font(game, size, weight)
        lines = wrap(draw, text, f, maxw)
        if len(lines) * size * lh <= maxh and all(draw.textlength(x, font=f) <= maxw for x in lines):
            return f, lines, size
        size -= 4
    f = font(game, minsize, weight)
    return f, wrap(draw, text, f, maxw), minsize


def text_layer(text, game, weight, maxw, maxh, start, minsize, color, lh=1.2):
    probe = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    f, lines, size = fit(probe, text, game, weight, maxw, maxh, start, minsize, lh)
    lh_px = int(size * lh)
    img = Image.new('RGBA', (maxw, max(lh_px * len(lines), 1)), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    for i, ln in enumerate(lines):
        x = (maxw - d.textlength(ln, font=f)) / 2
        d.text((x, i * lh_px), ln, font=f, fill=color + (255,))
    return img


def background(style, color):
    if 'bg' in style:
        base = Image.new('RGBA', (W, H), style['bg'] + (255,))
        glow = (255, 255, 255)
        glow_a, shade_a = 0.55, 0.05
    else:
        base = Image.new('RGBA', (W, H), color + (255,))
        glow = (255, 255, 255)
        glow_a, shade_a = 0.22, 0.26
    # Тоглоомын дэлгэцийн адил: баруун дээд буланд гэрэл, зүүн доод буланд сүүдэр.
    g = Image.radial_gradient('L').resize((int(W * 1.9), int(H * 1.2)))
    hi = g.point(lambda v: int(max(0, 255 - v * 1.6) * glow_a))
    lo = g.point(lambda v: int(max(0, 255 - v * 1.6) * shade_a))
    base.paste(Image.new('RGBA', hi.size, glow + (255,)), (int(W * 0.25), -int(H * 0.55)), hi)
    base.paste(Image.new('RGBA', lo.size, (0, 0, 0, 255)), (-int(W * 1.1), int(H * 0.45)), lo)
    return base


def rounded(size, radius, fill):
    img = Image.new('RGBA', size, (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle((0, 0, size[0] - 1, size[1] - 1), radius, fill=fill)
    return img


def card_layer(game, style, color, label, question):
    cw = 900
    inner = cw - 2 * 72
    q = text_layer(question, game, 800, inner, 760, 84, 44, style['card_ink'], lh=1.22)
    lab_font = font(game, 34, 800)
    probe = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    lab_w = int(probe.textlength(label, font=lab_font)) + 56
    ch = 72 + 64 + 48 + q.height + 88
    pad = 70  # зөөлөн сүүдэрт зай
    card = Image.new('RGBA', (cw + 2 * pad, ch + 2 * pad), (0, 0, 0, 0))
    sh = Image.new('RGBA', card.size, (0, 0, 0, 0))
    sh.alpha_composite(rounded((cw, ch), 56, (0, 0, 0, 60 if 'bg' in style else 90)), (pad, pad + 26))
    card.alpha_composite(sh.filter(ImageFilter.GaussianBlur(30)))
    card.alpha_composite(rounded((cw, ch), 56, (255, 255, 255, 255)), (pad, pad))
    acc = style.get('accent', color)
    pill = rounded((lab_w, 64), 32, acc + (34,))
    card.alpha_composite(pill, (pad + (cw - lab_w) // 2, pad + 72))
    d = ImageDraw.Draw(card)
    d.text((pad + (cw - lab_w) // 2 + 28, pad + 72 + 13), label, font=lab_font, fill=acc + (255,))
    card.alpha_composite(q, (pad + 72, pad + 72 + 64 + 48))
    return card


def cta_layer(game, style):
    ink = style['ink_on_bg']
    t1 = text_layer(style['cta'], game, 800, 900, 260, 92, 56, ink, lh=1.15)
    uf = font(game, 54, 800)
    probe = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    uw = int(probe.textlength(style['url'], font=uf)) + 96
    pill = rounded((uw, 116), 58, style['pill_bg'] + (255,))
    ImageDraw.Draw(pill).text((48, 26), style['url'], font=uf, fill=style['pill_ink'] + (255,))
    t2 = text_layer(style['cta2'], game, 600, 900, 80, 46, 36, ink)
    h = t1.height + 56 + pill.height + 44 + t2.height
    img = Image.new('RGBA', (900, h), (0, 0, 0, 0))
    img.alpha_composite(t1, (0, 0))
    img.alpha_composite(pill, ((900 - uw) // 2, t1.height + 56))
    a = t2.getchannel('A').point(lambda v: int(v * 0.78))
    t2.putalpha(a)
    img.alpha_composite(t2, (0, t1.height + 56 + pill.height + 44))
    return img


def ease(x):
    x = max(0.0, min(1.0, x))
    return 1 - (1 - x) ** 3


def with_opacity(layer, op):
    if op >= 0.999:
        return layer
    out = layer.copy()
    out.putalpha(layer.getchannel('A').point(lambda v: int(v * op)))
    return out


class Reel:
    def __init__(self, game, color_hex, label, hook, question, cta=None):
        self.game = game
        self.style = dict(STYLE[game], **({'cta': cta} if cta else {}))
        color = hex_rgb(color_hex) if color_hex else self.style.get('accent', (217, 68, 58))
        self.bg = background(self.style, color)
        ink = self.style['ink_on_bg']
        self.brand = text_layer(self.style['name'], game, 900, 900, 120, 64, 48, ink)
        self.hook = text_layer(hook, game, 800, 900, 620, 108, 64, ink, lh=1.15)
        self.card = card_layer(game, self.style, color, label, question)
        self.cta = cta_layer(game, self.style)

    def frame(self, t):
        img = self.bg.copy()
        img.alpha_composite(self.brand, ((W - self.brand.width) // 2, 190))
        cy = 980  # агуулгын төв (дээд, доод товчнуудаас зайтай)
        # 1. Дэгээ бичвэр: эхний кадраас бүтэн, 0.9 с-ээс бүдгэрч 1.15 с-д алга
        if t < HOOK_END:
            x = max(0.0, min(1.0, (t - (HOOK_END - 0.25)) / 0.25))
            op = 1 - x * x  # эхэндээ удаан бүдгэрнэ: бичвэр уншигдах хугацаа үлдэнэ
            if op > 0:
                img.alpha_composite(with_opacity(self.hook, op),
                                    ((W - self.hook.width) // 2, int(cy - self.hook.height / 2 - (1 - op) * 40)))
        # 2. Асуултын карт: 1.15 с-д орж ирээд 7.9 с хүртэл
        if CARD_IN <= t < 7.95:
            k_in = ease((t - CARD_IN) / 0.4)
            k_out = ease((t - 7.45) / 0.45)
            op = k_in * (1 - k_out)
            dy = (1 - k_in) * 150 - k_out * 80 - (t - CARD_IN) * 6
            if op > 0:
                img.alpha_composite(with_opacity(self.card, op),
                                    ((W - self.card.width) // 2, int(cy - self.card.height / 2 + dy)))
        # 3. Уриалга
        if t >= 7.7:
            k = ease((t - 7.7) / 0.5)
            dy = (1 - k) * 60
            img.alpha_composite(with_opacity(self.cta, k),
                                ((W - self.cta.width) // 2, int(cy - self.cta.height / 2 + dy)))
        return img


# ─────────────── Зурагтай загвар (2026-12-09, CEO «хүн үзэж, хуваалцмаар болго») ───────────────
# Дэвсгэр = шалгагдсан зураг (аажим ойртож гүйнэ), асуултын картын орой дээр муурын стикер суугаад хөдөлнө,
# картын доор «найзаа тэмдэглэ» эсвэл «хариултаа бич» уриа гарна, төгсгөлд бүжиглэх муур + сайтын хаяг.

def cut_white(path, size):
    """Цагаан дэвсгэртэй стикерээс захаас холбогдсон цагааныг арилгана (тоглоомын cutWhite-тай ижил санаа)."""
    im = Image.open(path).convert('RGB')
    im.thumbnail((size, size), Image.LANCZOS)
    w, h = im.size
    if min(sum(im.getpixel(c)) for c in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1))) < 3 * 230:
        return badge(im, size)  # дэвсгэр нь цагаан биш (Twofess-ийн ягаан карт): дугуй тэмдэг болгоно
    pad = Image.new('RGB', (w + 2, h + 2), (255, 255, 255))
    pad.paste(im, (1, 1))
    magic = (255, 0, 254)
    ImageDraw.floodfill(pad, (0, 0), magic, thresh=40)
    mask = Image.eval(pad.convert('RGB'), lambda v: v).crop((1, 1, w + 1, h + 1))
    px = mask.load()
    a = Image.new('L', (w, h), 255)
    ap = a.load()
    for y in range(h):
        for x in range(w):
            if px[x, y] == magic:
                ap[x, y] = 0
    a = a.filter(ImageFilter.MinFilter(3)).filter(ImageFilter.GaussianBlur(0.8))
    out = im.convert('RGBA')
    out.putalpha(a)
    return out


def badge(im, size):
    """Зургийн голыг дугуй тасалж цагаан хүрээтэй тэмдэг (тоглоомын tfBadge-тэй ижил)."""
    d = min(im.size)
    x, y = (im.width - d) // 2, (im.height - d) // 2
    face = im.crop((x, y, x + d, y + d)).resize((size - 24, size - 24), Image.LANCZOS)
    m = Image.new('L', face.size, 0)
    ImageDraw.Draw(m).ellipse((0, 0, face.width - 1, face.height - 1), fill=255)
    out = Image.new('RGBA', (size, size), (0, 0, 0, 0))
    ImageDraw.Draw(out).ellipse((0, 0, size - 1, size - 1), fill=(255, 255, 255, 255))
    out.paste(face, (12, 12), m)
    return out


def shadowed(layer, blur=14, alpha=150, dy=6):
    pad = blur * 2
    out = Image.new('RGBA', (layer.width + 2 * pad, layer.height + 2 * pad), (0, 0, 0, 0))
    sh = Image.new('RGBA', out.size, (0, 0, 0, 0))
    black = Image.new('RGBA', layer.size, (0, 0, 0, 255))
    black.putalpha(layer.getchannel('A').point(lambda v: v * alpha // 255))
    sh.alpha_composite(black, (pad, pad + dy))
    out.alpha_composite(sh.filter(ImageFilter.GaussianBlur(blur)))
    out.alpha_composite(layer, (pad, pad))
    return out


def pill_layer(game, text, bg, ink, size=44, maxw=860):
    probe = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    while size > 30 and probe.textlength(text, font=font(game, size, 800)) + 2 * size > maxw:
        size -= 2  # урт уриа дэлгэцийн захаас гарахгүй
    f = font(game, size, 800)
    w = int(probe.textlength(text, font=f)) + 2 * size
    h = int(size * 2.1)
    img = rounded((w, h), h // 2, bg + (255,))
    ImageDraw.Draw(img).text((size, (h - size) // 2 - size // 10), text, font=f, fill=ink + (255,))
    return img


def vgrad(alpha_top, alpha_mid, alpha_bot):
    """Дээр, доор бараан, дунд нь цайвар зурвас: бичвэр зураг дээр уншигдана."""
    col = Image.new('L', (1, H))
    for y in range(H):
        r = y / (H - 1)
        v = alpha_top + (alpha_mid - alpha_top) * (r / 0.5) if r < 0.5 else alpha_mid + (alpha_bot - alpha_mid) * ((r - 0.5) / 0.5)
        col.putpixel((0, y), int(v))
    g = Image.new('RGBA', (W, H), (12, 8, 20, 255))
    g.putalpha(col.resize((W, H)))
    return g


def draw_lock(d, x, y, s, col):
    d.rounded_rectangle((x, y + s * 0.45, x + s, y + s * 1.15), s * 0.16, fill=col)
    d.arc((x + s * 0.22, y + s * 0.05, x + s * 0.78, y + s * 0.85), 180, 360, fill=col, width=max(6, int(s * 0.16)))
    d.line((x + s * 0.22 + s * 0.08, y + s * 0.45, x + s * 0.22 + s * 0.08, y + s * 0.5), fill=col, width=max(6, int(s * 0.16)))
    d.line((x + s * 0.78 - s * 0.08, y + s * 0.45, x + s * 0.78 - s * 0.08, y + s * 0.5), fill=col, width=max(6, int(s * 0.16)))


def draw_heart(d, x, y, s, col):
    r = s * 0.27
    d.ellipse((x, y, x + 2 * r, y + 2 * r), fill=col)
    d.ellipse((x + s - 2 * r, y, x + s, y + 2 * r), fill=col)
    d.polygon([(x + s * 0.02, y + r * 1.25), (x + s * 0.98, y + r * 1.25), (x + s / 2, y + s * 0.92)], fill=col)


def reveal_layers(game, acc):
    """Twofess-ийн гол санаа: хоёулаа нууцаар хариулна, хоёулаа хариулсны дараа л зэрэг нээгдэнэ.
    Буцаана: (гарчиг, [хаалттай бөмбөлөг ×2], [нээгдсэн бөмбөлөг ×2])."""
    white = (255, 255, 255)
    title = shadowed(text_layer('Хоёулаа нууцаар хариулна', game, 900, 940, 260, 78, 52, white, lh=1.12), 16, 190, 5)
    title2 = shadowed(text_layer('Хоёулаа хариулсны дараа л нээгдэнэ', game, 700, 940, 200, 52, 38, white, lh=1.15), 12, 180, 4)
    bw, bh = 820, 190
    names = ['Чиний хариулт', 'Хайртын чинь хариулт']
    locked, opened = [], []
    for i, nm in enumerate(names):
        for state in (0, 1):
            b = rounded((bw, bh), 48, white + (255,))
            d = ImageDraw.Draw(b)
            d.text((56, 34), nm, font=font(game, 36, 800), fill=acc + (255,))
            if state == 0:
                for j, ln in enumerate((470, 330)):
                    d.rounded_rectangle((56, 100 + j * 40, 56 + ln, 124 + j * 40), 12, fill=(222, 214, 210, 255))
                draw_lock(d, bw - 130, 52, 70, (190, 180, 176, 255))
            else:
                d.text((56, 100), 'Нээгдлээ!', font=font(game, 58, 900), fill=(31, 26, 23, 255))
                draw_heart(d, bw - 140, 56, 84, acc + (255,))
            (locked if state == 0 else opened).append(shadowed(b, 18, 90, 6))
    return title, title2, locked, opened


class PhotoReel:
    """Зурагтай reel. Дэгээ 0–1.15 с, дараа нь карт; Twofess 14 с (нээх хэсэгтэй), Meowfess 12 с. Уриалга сүүлийн 3.3 с."""

    def __init__(self, game, color_hex, label, hook, question, cta=None, bg_path=None, sticker=None,
                 sticker_end=None, ask=None, reveal=False):
        self.game = game
        self.style = dict(STYLE[game], **({'cta': cta} if cta else {}))
        color = hex_rgb(color_hex) if color_hex else self.style.get('accent', (217, 68, 58))
        src = Image.open(bg_path).convert('RGB')
        sc = max(W * 1.12 / src.width, H * 1.12 / src.height)  # 12% илүү: аажим ойртох, гүйх зай
        self.src = src.resize((int(src.width * sc), int(src.height * sc)), Image.LANCZOS)
        self.shade = vgrad(150, 40, 190)
        self.dim = Image.new('RGBA', (W, H), (12, 8, 20, 120))
        white = (255, 255, 255)
        self.brand = shadowed(text_layer(self.style['name'], game, 900, 900, 120, 64, 48, white), 10, 160, 3)
        self.hook = shadowed(text_layer(hook, game, 900, 940, 620, 112, 64, white, lh=1.12), 18, 200, 6)
        self.card = card_layer(game, dict(self.style, bg=(1, 1, 1)), color, label, question)
        self.st = shadowed(cut_white(sticker, 380), 10, 90, 4) if sticker else None
        self.st_end = cut_white(sticker_end, 420) if sticker_end else None
        acc = self.style.get('accent', color)
        self.ask = shadowed(pill_layer(game, ask, (255, 255, 255), acc, 52), 12, 110, 4) if ask else None
        cta_style = dict(self.style, ink_on_bg=white, pill_bg=(255, 255, 255), pill_ink=acc)
        self.cta = shadowed(cta_layer(game, cta_style), 18, 170, 6)
        self._dim_cache = {}
        self.rev = reveal_layers(game, acc) if reveal else None
        # Урт (2026-12-09 CEO «13–15 сек»): Twofess 14 с = асуулт ~6 с + хамтдаа нээх ~4 с + уриалга;
        # Meowfess 12 с (нээх хэсэггүй, карт удаан зогсвол гүйлгэнэ).
        self.secs = 14.0 if reveal else 12.0
        self.card_end = 7.0 if reveal else 9.95
        self.rev_t = 6.85  # нээх хэсэг эхлэх
        self.cta_t = self.secs - 3.3

    def bg_at(self, t):
        k = t / self.secs
        z = 1.0 + 0.08 * k  # аажим ойртоно
        cw, ch = int(W * 1.12 / z), int(H * 1.12 / z)
        cw, ch = min(cw, self.src.width), min(ch, self.src.height)
        x = int((self.src.width - cw) * (0.35 + 0.3 * k))  # зүүнээс баруун тийш бага зэрэг гүйнэ
        y = int((self.src.height - ch) * 0.4)
        return self.src.crop((x, y, x + cw, y + ch)).resize((W, H), Image.BILINEAR).convert('RGBA')

    def dim_layer(self, op):
        q = round(op * 10) / 10
        if q not in self._dim_cache:
            self._dim_cache[q] = with_opacity(self.dim, q)
        return self._dim_cache[q]

    def frame(self, t):
        img = self.bg_at(t)
        img.alpha_composite(self.shade)
        # Карт, уриалгын үед зураг бага зэрэг бараандаж бичвэр тодорно.
        d_in = ease((t - CARD_IN) / 0.5)
        if d_in > 0:
            img.alpha_composite(self.dim_layer(d_in))
        img.alpha_composite(self.brand, ((W - self.brand.width) // 2, 150))
        cy = 960
        if t < HOOK_END:
            x = max(0.0, min(1.0, (t - (HOOK_END - 0.25)) / 0.25))
            op = 1 - x * x
            if op > 0:
                img.alpha_composite(with_opacity(self.hook, op),
                                    ((W - self.hook.width) // 2, int(cy - self.hook.height / 2 - (1 - op) * 40)))
        if CARD_IN <= t < self.card_end:
            k_in = ease((t - CARD_IN) / 0.4)
            k_out = ease((t - (self.card_end - 0.5)) / 0.45)
            op = k_in * (1 - k_out)
            dy = (1 - k_in) * 150 - k_out * 80 - (t - CARD_IN) * 6
            top = int(cy - self.card.height / 2 + dy)
            if op > 0:
                if self.st is not None:
                    # Муур картын баруун дээд булангаас шагайна: 0.25 с хоцорч үсрээд, дараа нь аажим хөдөлнө.
                    k_st = ease((t - CARD_IN - 0.25) / 0.35)
                    bob = math.sin((t - CARD_IN) * 3.2) * 8
                    sx = (W + self.card.width) // 2 - self.st.width - 40
                    sy = top + 90 - int(self.st.height * 0.66 * k_st) + int(bob)
                    if k_st > 0:
                        img.alpha_composite(with_opacity(self.st, op * min(1.0, k_st * 1.5)), (sx, sy))
                img.alpha_composite(with_opacity(self.card, op), ((W - self.card.width) // 2, top))
                if self.ask is not None:
                    k_a = ease((t - 3.0) / 0.4)
                    if k_a > 0:
                        pulse = 1 + 0.035 * math.sin((t - 3.0) * 5) if t > 3.4 else 1
                        a = self.ask if pulse == 1 else self.ask.resize(
                            (int(self.ask.width * pulse), int(self.ask.height * pulse)), Image.BILINEAR)
                        img.alpha_composite(with_opacity(a, op * k_a),
                                            ((W - a.width) // 2, top + self.card.height - 40 + int((1 - k_a) * 40)))
        r0 = self.rev_t
        if self.rev is not None and r0 <= t < self.cta_t + 0.25:
            title, title2, locked, opened = self.rev
            k_in = ease((t - r0) / 0.4)
            k_out = ease((t - (self.cta_t - 0.2)) / 0.45)
            op = k_in * (1 - k_out)
            y0 = 640 + int((1 - k_in) * 60)
            img.alpha_composite(with_opacity(title, op), ((W - title.width) // 2, y0))
            img.alpha_composite(with_opacity(title2, op), ((W - title2.width) // 2, y0 + title.height - 30))
            by = y0 + title.height + title2.height - 20
            for i in range(2):
                k_b = ease((t - r0 - 0.15 - i * 0.45) / 0.35)  # хоёр дахь бөмбөлөг хоцорч орно: хоёр хүн тус тусдаа хариулна
                if k_b <= 0:
                    continue
                opened_now = t >= r0 + 1.9  # хоёулаа ЗЭРЭГ нээгдэнэ
                b = opened[i] if opened_now else locked[i]
                if opened_now and t < r0 + 2.15:
                    sc = 1 + 0.08 * math.sin((t - r0 - 1.9) / 0.25 * math.pi)
                    b = b.resize((int(b.width * sc), int(b.height * sc)), Image.BILINEAR)
                img.alpha_composite(with_opacity(b, op * k_b),
                                    ((W - b.width) // 2, by + i * 215 - (b.height - locked[i].height) // 2 + int((1 - k_b) * 50)))
        if t >= self.cta_t:
            k = ease((t - self.cta_t) / 0.5)
            dy = (1 - k) * 60
            block_top = int(cy - self.cta.height / 2 + dy + 120)
            if self.st_end is not None:
                sw = math.sin((t - self.cta_t) * 6) * 6
                e = self.st_end.rotate(sw, resample=Image.BICUBIC, expand=True)
                img.alpha_composite(with_opacity(e, k), ((W - e.width) // 2, block_top - e.height + 10))
            img.alpha_composite(with_opacity(self.cta, k), ((W - self.cta.width) // 2, block_top))
        return img


def audio_filter(secs):
    return ('[1:a]aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,'
            f'afade=t=in:st=0:d=0.15,afade=t=out:st={secs - 1.2}:d=1.2[a]')


def render_reel(out_mp4, out_jpg, game, color_hex, label, hook, question, cta=None, music=None, photo=None):
    """Видео + нүүр зураг (карт харагдаж байгаа агшин). Алдаа гарвал exception шиднэ.
    music = {'path': файл, 'start': секунд}; файл байхгүй бол чимээгүй угсарна.
    photo = {'bg', 'sticker', 'sticker_end', 'ask'} өгвөл зурагтай загвар (PhotoReel)."""
    if photo and photo.get('bg') and os.path.exists(photo['bg']):
        reel = PhotoReel(game, color_hex, label, hook, question, cta, bg_path=photo['bg'],
                         sticker=photo.get('sticker'), sticker_end=photo.get('sticker_end'), ask=photo.get('ask'),
                         reveal=photo.get('reveal', False))
    else:
        reel = Reel(game, color_hex, label, hook, question, cta)
    secs = getattr(reel, 'secs', SECS)
    cmd = ['ffmpeg', '-y', '-loglevel', 'error',
           '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-']
    if music and os.path.exists(music['path']):
        cmd += ['-ss', f"{music.get('start', 0):.2f}", '-t', str(secs + 1), '-i', music['path'],
                '-filter_complex', audio_filter(secs), '-map', '0:v', '-map', '[a]']
    else:
        cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
    cmd += ['-t', str(secs), '-shortest', '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p',
            '-profile:v', 'high', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', out_mp4]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(int(secs * FPS)):
            p.stdin.write(reel.frame(i / FPS).convert('RGB').tobytes())
    finally:
        p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError('ffmpeg алдаа')
    reel.frame(4.0).convert('RGB').save(out_jpg, 'JPEG', quality=88)


# ─────────────── Зургийн пост (2026-12-09 CEO «манайх гэсэн тэмдэг, бүтээлч байдал») ───────────────
# 1080×1350: дээд зүүн буланд апп-ын лого + нэр, доор нь брэндийн өнгөтэй ярианы бөмбөлөг (асуулт + mention уриа +
# сайтын хаяг), бөмбөлгийн оройгоос муур шагайна. Лого бөмбөлөгтэй тул ярианы бөмбөлөг = брэндийн хэл.
POST_W, POST_H = 1080, 1350
POST_BRAND = {
    'meowfess': {'bg': (255, 197, 46), 'ink': (22, 14, 32), 'sub': (70, 52, 20), 'url_bg': (22, 14, 32), 'url_ink': (255, 255, 255)},
    'twofess': {'bg': (123, 77, 255), 'ink': (255, 255, 255), 'sub': (232, 224, 255), 'url_bg': (255, 255, 255), 'url_ink': (90, 50, 220)},
}


def logo_chip(game, logo_path):
    st = STYLE[game]
    size = 96
    lg = Image.open(logo_path).convert('RGBA').resize((size, size), Image.LANCZOS)
    m = Image.new('L', (size, size), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, size - 1, size - 1), 26, fill=255)
    f = font(game, 46, 900)
    probe = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    w = 14 + size + 20 + int(probe.textlength(st['name'], font=f)) + 34
    chip = rounded((w, size + 28), (size + 28) // 2, (255, 255, 255, 255))
    chip.paste(lg, (14, 14), m)
    ImageDraw.Draw(chip).text((14 + size + 20, 14 + (size - 46) // 2 - 6), st['name'], font=f, fill=(22, 14, 32, 255))
    return shadowed(chip, 14, 120, 5)


def _bubble(game, question, ask, fill, ink, sub, url_bg, url_ink, bw=940, pad=50, tail=50):
    q = text_layer(question, game, 900, bw - 2 * pad, 260, 70, 44, ink, lh=1.14)
    a = text_layer(ask, game, 700, bw - 2 * pad, 80, 36, 28, sub)
    uf = font(game, 36, 800)
    probe = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    url = STYLE[game]['url']
    uw = int(probe.textlength(url, font=uf)) + 60
    pill = rounded((uw, 70), 35, url_bg + (255,))
    ImageDraw.Draw(pill).text((30, 13), url, font=uf, fill=url_ink + (255,))
    bh = pad + q.height + 18 + a.height + 24 + pill.height + pad - 12
    bub = Image.new('RGBA', (bw, bh + tail), (0, 0, 0, 0))
    d = ImageDraw.Draw(bub)
    d.rounded_rectangle((0, 0, bw - 1, bh - 1), 54, fill=fill + (255,))
    d.polygon([(bw * 0.42, bh - 2), (bw * 0.5, bh + tail), (bw * 0.56, bh - 2)], fill=fill + (255,))
    yy = pad
    bub.alpha_composite(q, (pad, yy)); yy += q.height + 18
    bub.alpha_composite(a, (pad, yy)); yy += a.height + 24
    bub.alpha_composite(pill, ((bw - uw) // 2, yy))
    return shadowed(bub, 22, 120, 8)


def _confetti(img, y0, y1, seed):
    import random as _r
    r = _r.Random(seed)
    d = ImageDraw.Draw(img)
    for _ in range(26):
        x, y, s = r.randint(0, POST_W), r.randint(y0, y1), r.randint(8, 18)
        c = r.choice([(255, 255, 255, 170), (244, 80, 70, 170), (255, 190, 210, 190)])
        d.ellipse((x, y, x + s, y + s), fill=c) if r.random() < 0.6 else d.rounded_rectangle((x, y, x + s * 2.4, y + s), s // 2, fill=c)


def compose_post_image(out_jpg, game, photo_path, question, ask, logo_path, sticker_path=None, panel=None):
    """Апп-ын лого + асуултын бөмбөлөг (сүүл нь зураг дээрх хүмүүс рүү заана) + mention уриа + сайтын хаяг.
    Босоо урт (9:16) зурагт хүмүүс доод талд байдаг тул бөмбөлөг зураг ДЭЭР; 3:4, дөрвөлжин зурагт хүмүүсийн
    нүүр дээд хагаст байдаг тул бөмбөлөг брэндийн өнгөтэй дэвсгэр дээр, зураг түүний ДООР эхэлнэ;
    хэвтээ зургийг тасдахгүй бүдгэрүүлсэн дэвсгэр дээр тавина."""
    b = POST_BRAND[game]
    src = Image.open(photo_path).convert('RGB')
    ratio = src.height / src.width
    top = 150
    if panel or (panel is None and 1.0 <= ratio < 1.6):  # 3:4, дөрвөлжин (эсвэл нүүр нь дээд талд байгаа босоо зураг)
        bub = _bubble(game, question, ask, (255, 255, 255), (22, 14, 32), (90, 80, 100), b['bg'], b['ink'])
        img = Image.new('RGBA', (POST_W, POST_H), b['bg'] + (255,))
        _confetti(img, 0, top + bub.height, hash(question) & 0xffff)
        ph_top = top + bub.height - 70
        sc = POST_W / src.width
        ph = src.resize((POST_W, int(src.height * sc)), Image.LANCZOS)
        y = int(ph.height * (0.04 if ratio < 1.6 else 0.3))  # 9:16 зургийн дээд хэсэг ихэвчлэн хана, тэнгэр
        ph = ph.crop((0, y, POST_W, y + POST_H - ph_top)).convert('RGBA')
        m = Image.new('L', ph.size, 0)
        ImageDraw.Draw(m).rounded_rectangle((0, 0, ph.width - 1, ph.height + 60), 60, fill=255)
        img.paste(ph, (0, ph_top), m)
    else:
        bub = _bubble(game, question, ask, b['bg'], b['ink'], b['sub'], b['url_bg'], b['url_ink'])
        if ratio < 1.0:  # хэвтээ
            sc = max(POST_W / src.width, POST_H / src.height)
            bg = src.resize((int(src.width * sc) + 1, int(src.height * sc) + 1), Image.BILINEAR)
            bx, byy = (bg.width - POST_W) // 2, (bg.height - POST_H) // 2
            bg = bg.crop((bx, byy, bx + POST_W, byy + POST_H)).filter(ImageFilter.GaussianBlur(28))
            fg = src.resize((POST_W, int(src.height * POST_W / src.width)), Image.LANCZOS)
            bg.paste(fg, (0, POST_H - fg.height - 40))
            img = bg.convert('RGBA')
        else:  # 9:16
            sc = max(POST_W / src.width, POST_H / src.height)
            im = src.resize((int(src.width * sc + 0.5), int(src.height * sc + 0.5)), Image.LANCZOS)
            x, y = (im.width - POST_W) // 2, int((im.height - POST_H) * 0.75)
            img = im.crop((x, y, x + POST_W, y + POST_H)).convert('RGBA')
    img.alpha_composite(bub, ((POST_W - bub.width) // 2, top))
    if sticker_path:
        st = shadowed(cut_white(sticker_path, 170), 10, 90, 4)
        img.alpha_composite(st, (POST_W - st.width - 4, top - st.height + 66))  # бөмбөлгийн булан дээр, бичвэрээс дээгүүр
    img.alpha_composite(logo_chip(game, logo_path), (14, 8))
    img.convert('RGB').save(out_jpg, 'JPEG', quality=88)


def compose_tip_image(out_jpg, game, topic, title, body, logo_path, sticker_path, cta='Хайртдаа илгээгээд хамтдаа туршаарай'):
    """Хосын зөвлөмжийн пост (2026-12-10): брэндийн дэвсгэр, «Өнөөдрийн зөвлөмж · сэдэв», том гарчиг,
    цагаан картан дээр зөвлөмж, доор нь тэврэлдсэн муурнууд ба сайтын хаяг. Хадгалж, хайртдаа илгээхэд зориулсан."""
    b = POST_BRAND[game]
    img = Image.new('RGBA', (POST_W, POST_H), b['bg'] + (255,))
    conf = Image.new('RGBA', (POST_W, POST_H), (0, 0, 0, 0))
    _confetti(conf, 0, POST_H, hash(title) & 0xffff)
    side = Image.new('L', (POST_W, POST_H), 255)
    ImageDraw.Draw(side).rectangle((70, 150, POST_W - 70, POST_H), fill=0)  # цэг зөвхөн захад: бичвэртэй давхцахгүй
    conf.putalpha(Image.composite(conf.getchannel('A'), Image.new('L', conf.size, 0), side))
    img.alpha_composite(conf)
    img.alpha_composite(logo_chip(game, logo_path), (14, 8))
    y = 190
    tg = text_layer('ӨНӨӨДРИЙН ЗӨВЛӨМЖ · ' + topic.upper(), game, 800, 940, 50, 34, 26, b['sub'])
    img.alpha_composite(tg, ((POST_W - tg.width) // 2, y)); y += tg.height + 18
    tt = text_layer(title, game, 900, 940, 230, 84, 52, b['ink'], lh=1.12)
    img.alpha_composite(tt, ((POST_W - tt.width) // 2, y)); y += tt.height + 40
    # Цагаан карт: зөвлөмжийн бие. Доод талд муур, сайтын хаяг багтах зай үлдээнэ.
    cw, pad = 960, 56
    maxh = POST_H - y - 270 - 2 * pad
    bd = text_layer(body, game, 600, cw - 2 * pad, maxh, 46, 30, (34, 26, 48), lh=1.38)
    card = rounded((cw, bd.height + 2 * pad), 48, (255, 255, 255, 255))
    card.alpha_composite(bd, (pad, pad))
    img.alpha_composite(shadowed(card, 22, 110, 8), ((POST_W - cw) // 2 - 44, y - 44))
    y += card.height + 30
    ct = text_layer(cta, game, 800, 940, 60, 42, 30, b['ink'])
    ctop = y + max(0, (POST_H - 230 - y - ct.height) // 2)
    img.alpha_composite(ct, ((POST_W - ct.width) // 2, ctop))
    st = shadowed(cut_white(sticker_path, 200), 10, 90, 4)
    uf = font(game, 38, 800)
    url = STYLE[game]['url']
    probe = ImageDraw.Draw(Image.new('RGBA', (8, 8)))
    uw = int(probe.textlength(url, font=uf)) + 64
    pill = rounded((uw, 76), 38, b['url_bg'] + (255,))
    ImageDraw.Draw(pill).text((32, 14), url, font=uf, fill=b['url_ink'] + (255,))
    pill = shadowed(pill, 12, 100, 4)
    by = POST_H - 60 - pill.height
    img.alpha_composite(st, (60, POST_H - st.height - 20))
    img.alpha_composite(pill, (POST_W - pill.width - 50, by))
    img.convert('RGB').save(out_jpg, 'JPEG', quality=88)
