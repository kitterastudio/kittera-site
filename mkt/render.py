"""Reels видео угсрагч: 1080×1920, 30 кадр/сек, 10 секунд.

Кадр бүрийг Pillow-оор зурж ffmpeg-д дамжуулна (диск рүү кадр бичихгүй). Кредит, гадны үйлчилгээ хэрэггүй.
Дараалал: 0–1.15 с дэгээ бичвэр (эхний кадраас бүтэн харагдана) · 1.15–7.9 с асуултын карт · 7.7–10 с «тогло» гэсэн уриалга.
Хүн эхний секундэд гүйлгэх эсэхээ шийддэг тул дэгээ аажим гарч ирэхгүй, асуулт ~1.3 секундэд бүтэн харагдана.
Хөгжим: music={'path', 'start'} өгвөл тэр хэсгийг -16 LUFS болгож эхэнд, төгсгөлд намсгана; өгөөгүй бол чимээгүй.
Бичвэр бүгд дэлгэцийн голд: Instagram, Facebook-ийн товчнууд доод 20%, баруун захыг халхалдаг.
"""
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
        'cta': 'Хайртайгаа хамт хариул', 'cta2': 'Үнэгүй · Бүртгэлгүй',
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


AUDIO_FILTER = ('[1:a]aformat=channel_layouts=stereo,loudnorm=I=-16:TP=-1.5:LRA=11,aresample=48000,'
                f'afade=t=in:st=0:d=0.15,afade=t=out:st={SECS - 1.2}:d=1.2[a]')


def render_reel(out_mp4, out_jpg, game, color_hex, label, hook, question, cta=None, music=None):
    """Видео + нүүр зураг (карт харагдаж байгаа агшин). Алдаа гарвал exception шиднэ.
    music = {'path': файл, 'start': секунд}; файл байхгүй бол чимээгүй угсарна."""
    reel = Reel(game, color_hex, label, hook, question, cta)
    cmd = ['ffmpeg', '-y', '-loglevel', 'error',
           '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}', '-r', str(FPS), '-i', '-']
    if music and os.path.exists(music['path']):
        cmd += ['-ss', f"{music.get('start', 0):.2f}", '-t', str(SECS + 1), '-i', music['path'],
                '-filter_complex', AUDIO_FILTER, '-map', '0:v', '-map', '[a]']
    else:
        cmd += ['-f', 'lavfi', '-i', 'anullsrc=channel_layout=stereo:sample_rate=48000']
    cmd += ['-t', str(SECS), '-shortest', '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p',
            '-profile:v', 'high', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', out_mp4]
    p = subprocess.Popen(cmd, stdin=subprocess.PIPE)
    try:
        for i in range(int(SECS * FPS)):
            p.stdin.write(reel.frame(i / FPS).convert('RGB').tobytes())
    finally:
        p.stdin.close()
    if p.wait() != 0:
        raise RuntimeError('ffmpeg алдаа')
    reel.frame(5.0).convert('RGB').save(out_jpg, 'JPEG', quality=88)
