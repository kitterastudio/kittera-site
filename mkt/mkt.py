#!/usr/bin/env python3
"""Kittera · автомат маркетинг (2026-12-08).

  draft    дараагийн 2 хоногийн хоосон цаг бүрд reels-ийн ноорог: сэдэв сонгох → Claude бичвэр → видео
  publish  товлосон цаг болсон, батлагдсан (эсвэл автомат үеийн) постыг Facebook, Instagram-д нийтлэх
  refill   татгалзсан постын цагт 10 минутын дотор шинэ ноорог (30 минутаас ойр, 3 хоногоос хол цагийг нөхөхгүй)
  pull     нийтэлсэн постын хандалт, сэтгэгдлийг татах. Мөн суваг бүрийн БҮХ постыг (гараар оруулсныг ч) олж
           mkt_posts-д meta.source='external' гэж нэмнэ, хандалтыг нь өдөр бүр mkt_metrics-д хадгална
  analyze  сэтгэгдлийг ангилах, сэдэв бүрийн оноо → дараагийн сонголтын жин, 7 хоногийн тайлан
  export   маркетингийн статистикийг JSON-оор stdout-д (сервер tools/kittera-stats-push.sh-аар хаалттай репод хадгална)
  selftest цэвэр функцуудын шалгалт (DB, сүлжээ хэрэггүй)
  sample   жишээ видео /media/sample.mp4 (DB-д бичихгүй)
  polish   python mkt.py polish <id…>: хүлээгдэж буй постын бичвэрийг редактороор засах (hook өөрчлөгдвөл видео дахин угсарна)

Дүрэм:
  · Тоо бодох, сэдэв сонгох нь энгийн код (үнэгүй). AI зөвхөн: бичвэр (Sonnet бичнэ, Opus засна), сэтгэгдэл ангилах (Haiku).
  · Нийтлэхийн өмнө copy_problems илт алдааг барина: тэр үед ноорог автоматаар нийтлэгдэхгүй.
  · Шинэ видеог кредитээр ҮҮСГЭХГҮЙ, render.py-оор угсарна.
  · Сэтгэгдлийн зөвхөн бичвэрийг хадгална (нэр, профайл үгүй).
  · Нууц түлхүүрүүд /opt/games/mkt.env-д (репод БИЧИХГҮЙ).
"""
import datetime as dt
import json
import math
import os
import random
import re
import sys
import subprocess
import time
from array import array

UB = dt.timezone(dt.timedelta(hours=8))
MEDIA = '/media'
MUSIC = os.environ.get('MUSIC_DIR', '/music')  # аудио файл (сервер /opt/games/mkt/music), жагсаалт = music.json
MUSIC_LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'music.json')
PUBLIC_MEDIA = 'https://api.kittera.com/media'
GAME_URL = {'meowfess': 'meowfess.kittera.com', 'twofess': 'twofess.kittera.com'}
SONNET = os.environ.get('MKT_MODEL', 'claude-sonnet-5-5')
HAIKU = os.environ.get('MKT_MODEL_SMALL', 'claude-haiku-5-5')
# Редактор (2026-12-09, CEO «утгагүй муу бичсэн юм гардаг»): Sonnet бичсэнийг нийтлэхээс өмнө хамгийн хүчтэй загвар уншиж засна.
EDITOR = os.environ.get('MKT_MODEL_EDIT', 'claude-opus-5-5')
GRAPH_VER = os.environ.get('FB_GRAPH_VERSION', 'v21.0')
GRAPH = f'https://graph.facebook.com/{GRAPH_VER}'

# Зургийн пост (2026-12-09, CEO «маркетингийн зургуудыг автоматаар нийтэл»): images.json-ийн жагсаалтаас өдөрт нэг
# зураг IMG_HOUR цагт (УБ), тоглоомыг ээлжлэн. Зураг = сервер /media/images/<файл> (гар, хурууг шалгаж сонгосон, 4:5).
# Facebook, Instagram-д л гарна (YouTube зураг авдаггүй). Нэг зургийг нэг л удаа нийтэлнэ.
IMAGES_LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'images.json')
IMG_HOUR = int(os.environ.get('MKT_IMG_HOUR', '10'))  # видео 13:00, 20:00 (per_day 2), зураг 10:00
IMG_CHANNELS = ('facebook', 'instagram')
IMG_SRC = '/media/images-src/'  # эх зураг (≥1600 өндөр); пост бүрийн зураг = /media/images/post-<id>.jpg (лого, асуулттай)
IMG_ASK = {'meowfess': 'Найзаа mention хийгээрэй', 'twofess': 'Найз охин, залуугаа mention хийгээрэй'}
IMG_LOGO = {'meowfess': 'm-logo.png', 'twofess': 't-logo.png'}
# Хүмүүсийн нүүр зургийн дээд талд байгаа босоо (9:16) зураг: бөмбөлгийг зургаас гадна тавина (нүүр халхлахгүй).
IMG_PANEL = {'meowfess-07-gaihsan-4.jpg'}


def compose_image_post(pid, game, file, hook, cta=None):
    """Зурган дээр апп-ын лого, асуулт (hook), mention уриа, сайтын хаяг тавьж /media/images/post-<id>.jpg болгоно."""
    from render import compose_post_image
    out = f'{MEDIA}/images/post-{pid}.jpg'
    compose_post_image(out, game, IMG_SRC + file, hook, cta or IMG_ASK[game], REEL_ART + IMG_LOGO[game],
                       REEL_ART + REEL_STICKER[game][0], panel=True if file in IMG_PANEL else None)
    return f'/media/images/post-{pid}.jpg?v={int(time.time())}'

# Видеоны зурагтай загвар (render.PhotoReel, 2026-12-09 CEO). Файлууд сервер /media/mkt-art/ (эх: brand/zar-2026-12-09,
# гар, хуруу, хүүхэд, логикийн алдааг шалгаж сонгосон, зөвхөн босоо, дөрвөлжин). Пост бүр id-аараа ээлжилнэ.
REEL_ART = '/media/mkt-art/'
REEL_BG = {
    'meowfess': {
        'friends': ['meowfess-03-naiz-ger-1', 'meowfess-03-naiz-ger-2', 'meowfess-03-naiz-ger-3', 'meowfess-07-gaihsan-4'],
        'work': ['meowfess-04-hamt-olon-1', 'meowfess-04-hamt-olon-3', 'meowfess-04-hamt-olon-4'],
        'couple': ['meowfess-05-hos-kafe-1', 'meowfess-05-hos-kafe-2', 'meowfess-05-hos-kafe-4'],
        '*': ['meowfess-03-naiz-ger-1', 'meowfess-03-naiz-ger-2', 'meowfess-03-naiz-ger-3', 'meowfess-07-gaihsan-4'],
    },
    'twofess': {'*': ['twofess-03-buidan-1', 'twofess-05-ogloo-1', 'twofess-07-hariult-1', 'twofess-04-hol-zai-1',
                      'twofess-09-uvliin-alhaa-1', 'twofess-03-buidan-2', 'twofess-05-ogloo-2', 'twofess-07-hariult-2',
                      'twofess-04-hol-zai-2', 'twofess-09-uvliin-alhaa-2', 'twofess-03-buidan-3', 'twofess-05-ogloo-3',
                      'twofess-07-hariult-3', 'twofess-04-hol-zai-3', 'twofess-09-uvliin-alhaa-4', 'twofess-03-buidan-4',
                      'twofess-05-ogloo-4', 'twofess-04-hol-zai-4']},
}
REEL_STICKER = {'meowfess': ('m-cat-phone.jpg', 'm-cat-dance.jpg'), 'twofess': ('t-cats-phone.jpg', 't-cats-hug.jpg')}
# Картын доорх уриа: найзаа заах асуултад «mention хий» (хамгийн их хуваалцагддаг), бусдад сэтгэгдэл бичүүлнэ.
REEL_ASK = {'w': 'Тэр найзаа mention хий', 'n': 'Ийм найзаа mention хий', 'd': 'Найзаа mention хий',
            'q': 'Хариултаа сэтгэгдэлд бич', 'a': 'Аль нь вэ? Сэтгэгдэлд бич'}
REEL_ASK_TWOFESS = 'Найз охин, залуугаа mention хийгээрэй'


def reel_photo(game, deck, kind, pid, cta=None):
    """Постын видеоны зураг, стикер, уриа (цэвэр функц). Зураггүй тоглоом бол None (хуучин загвар)."""
    pools = REEL_BG.get(game)
    if not pools:
        return None
    pool = pools.get(deck) or pools['*']
    st, st_end = REEL_STICKER[game]
    ask = cta or (REEL_ASK_TWOFESS if game == 'twofess' else REEL_ASK.get(kind, REEL_ASK['q']))
    return {'bg': REEL_ART + pool[pid % len(pool)] + '.jpg', 'sticker': REEL_ART + st,
            'sticker_end': REEL_ART + st_end, 'ask': ask, 'reveal': game == 'twofess'}


MEOWFESS_KINDS = {'q': 'Асуулт', 'w': 'Хэн нь вэ?', 'a': 'Аль нь вэ?', 'n': 'Гараа өргө', 'd': 'Даалгавар'}
GAME_ABOUT = {
    'meowfess': 'Meowfess бол найзуудтайгаа нэг утсаар ээлжлэн тоглодог асуулт, даалгаврын тоглоом. '
                'Үнэгүй, бүртгэлгүй, хөтөч дээр шууд тоглоно.',
    'twofess': 'Twofess бол хосуудын өдөр бүрийн асуулт. Хоёулаа нууцаар хариулж, хоёулаа хариулсны дараа л '
               'бие биеийнхээ хариултыг харна. Үнэгүй, бүртгэлгүй.',
}
DEFAULT_HOOK = {
    'meowfess': 'Найзуудаасаа үүнийг асуугаад үз',
    'twofess': 'Хайртаасаа өнөөдөр үүнийг асуу',
}
# Видеоны төгсгөлийн уриалга багц бүрт (үзэгчидтэй таарна).
DECK_CTA = {'friends': 'Найзуудтайгаа тогло', 'work': 'Хамт олонтойгоо тогло', 'couple': 'Хайртайгаа тогло',
            'family': 'Гэр бүлээрээ тогло', 'new': 'Шинэ танилуудтайгаа тогло'}
DASHES = re.compile('[‒–—―−]')

log = lambda *a: print(dt.datetime.now(UB).strftime('%m-%d %H:%M'), *a, flush=True)


# ─────────────────────────── цэвэр функцууд (selftest шалгана) ───────────────────────────

def slot_hours(per_day, post_hour):
    """Өдөрт хэдэн пост → аль цагуудад (УБ). Өглөө 7-оос эрт тавихгүй."""
    if per_day <= 0:
        return []
    offs = {1: [0], 2: [-7, 0], 3: [-10, -5, 0]}[min(per_day, 3)]
    return sorted({max(7, post_hour + o) for o in offs})


def clean_text(s, maxlen):
    """Урт зураасыг таслал болгоно (Kittera-гийн дүрэм), илүү хоосон зайг шахна."""
    s = re.sub(r'[ \t]*' + DASHES.pattern + r'[ \t]*', ', ', s or '')
    s = re.sub(r'[ \t]*,([ \t]*,)+', ',', s)
    s = re.sub(r'[ \t]+', ' ', s).strip().strip('"«»“”')
    return s[:maxlen].strip()


def build_caption(game, caption, hashtags):
    """Сайтын хаяг ЯГ НЭГ удаа, төгсгөлд hashtag (тоглоомын нэр заавал)."""
    url = GAME_URL[game]
    cap = clean_text(caption, 600)
    if url not in cap:
        cap = cap.rstrip('.') + '.\n\nТоглох: ' + url
    tags = []
    for t in hashtags or []:
        t = '#' + re.sub(r'[^0-9A-Za-zА-Яа-яЁёӨөҮү_]', '', str(t).lstrip('#'))
        if len(t) > 2 and t.lower() not in [x.lower() for x in tags]:
            tags.append(t)
    if ('#' + game) not in [x.lower() for x in tags]:
        tags.insert(0, '#' + game)
    return cap + '\n\n' + ' '.join(tags[:5])


def parse_json(text):
    m = re.search(r'\{.*\}|\[.*\]', text or '', re.S)
    if not m:
        raise ValueError('JSON алга')
    return json.loads(m.group(0))


def parse_decks(html):
    """Meowfess-ийн хуудаснаас нээлттэй багцуудыг уншина. Түгжээтэй, насанд хүрэгчдийн багц ОРОХГҮЙ."""
    out = {}
    for m in re.finditer(r"\n\s*(\w+):\{name:'([^']+)', note:'([^']*)', color:'(#[0-9a-fA-F]{6})'([^`]*?)src:`([^`]*)`", html):
        key, name, note, color, flags, src = m.groups()
        if 'lock:true' in flags or 'adult:true' in flags:
            continue
        cards = []
        for line in src.split('\n'):
            line = line.strip()
            mm = re.match(r'^([qwandr])([123]) (.+)$', line)
            if not mm or mm.group(1) not in MEOWFESS_KINDS or mm.group(2) == '3':
                continue
            q = mm.group(3)
            if '{' in q or len(q) > 160:
                continue
            cards.append((mm.group(1), q))
        out[key] = {'name': name, 'note': note, 'color': color, 'cards': cards}
    return out


def post_scores(rows):
    """rows: [{'post_id','theme','views','eng'}]. Пост бүрийн оноо = (үзэлт ба оролцооны хувь) ÷ медиан. 1 = дундаж."""
    if not rows:
        return {}
    def med(xs):
        xs = sorted(xs)
        n = len(xs)
        return (xs[n // 2] if n % 2 else (xs[n // 2 - 1] + xs[n // 2]) / 2) if n else 0
    mv = med([r['views'] for r in rows]) or 1
    rates = [r['eng'] / max(r['views'], 1) for r in rows]
    mr = med(rates) or 1e-6
    out = {}
    for r, rate in zip(rows, rates):
        out[r['post_id']] = 0.5 * min(r['views'] / mv, 3) + 0.5 * min(rate / mr, 3)
    return out


def theme_weights(scores_by_theme, prior_n=3):
    """Цөөн датад хэт итгэхгүйн тулд дундаж руу (1) татна. Жин = оноо², 0.3–3 хооронд."""
    out = {}
    for th, scores in scores_by_theme.items():
        s = (sum(scores) + prior_n * 1.0) / (len(scores) + prior_n)
        out[th] = (round(s, 3), round(max(0.3, min(3.0, s * s)), 3), len(scores))
    return out


# Улирлын онцлох сэдэв (2026-12-09, үнэгүй маркетингийн төлөвлөгөө): тухайн хугацаанд сэдвийн жинг үржүүлнэ.
# (сэдвийн угтвар, эхлэх сар-өдөр, дуусах сар-өдөр, үржвэр). Жингийн шинжилгээ (analyze) дарж бичихгүй, ноорог үүсгэхэд л үйлчилнэ.
SEASONS = [
    ('meowfess:work:', (12, 10), (12, 31), 4.0),   # оны төгсгөлийн ажлын үдэшлэг
    ('meowfess:couple:', (2, 1), (2, 14), 3.0),    # Валентин
    ('twofess:', (2, 1), (2, 14), 3.0),
]


def season_boost(key, day):
    md = (day.month, day.day)
    for pre, a, b, m in SEASONS:
        if key.startswith(pre) and a <= md <= b:
            return m
    return 1.0


def pick_theme(themes, last_theme=None, explore=0.2, rnd=random):
    """themes: [(key, weight)]. 20% санамсаргүй (шинэ сэдэв турших), бусад нь жингээр. Өмнөхийг давтахгүй."""
    pool = [t for t in themes if t[0] != last_theme] or themes
    if not pool:
        return None
    if rnd.random() < explore:
        return rnd.choice(pool)[0]
    total = sum(max(w, 0.01) for _, w in pool)
    x = rnd.random() * total
    for k, w in pool:
        x -= max(w, 0.01)
        if x <= 0:
            return k
    return pool[-1][0]


# ─────────────────────────── DB, гадны дуудлага ───────────────────────────

def db():
    import psycopg
    from psycopg.rows import dict_row
    return psycopg.connect(host=os.environ.get('PGHOST', 'db'), dbname='games', user='games',
                           password=os.environ['PGPASSWORD'], autocommit=True, row_factory=dict_row)


def claude(model, system, user, schema, effort='low'):
    """Хариуг JSON schema-гаар хязгаарлана (structured outputs). Бодолт токены хэсгийг иддэг тул max_tokens өндөр,
    харин effort 'low' нь бодолтыг богино байлгана. Татгалзвал ижил ангиллын өөр загвар руу шилжинэ (fallbacks)."""
    import anthropic
    client = anthropic.Anthropic(max_retries=2, timeout=180)
    r = client.beta.messages.create(
        model=model, max_tokens=16000, system=system,
        messages=[{'role': 'user', 'content': user}],
        output_config={'effort': effort, 'format': {'type': 'json_schema', 'schema': schema}},
        betas=['server-side-fallback-2026-07-01'], extra_body={'fallbacks': 'default'})
    if r.stop_reason == 'refusal':
        raise RuntimeError('Claude татгалзав')
    if r.stop_reason == 'max_tokens':
        raise RuntimeError('Claude хариу таслагдав')
    text = next((b.text for b in r.content if b.type == 'text'), '')
    u = getattr(r, 'usage', None)
    if u is not None:
        log('AI', model, 'токен', getattr(u, 'input_tokens', 0), '+', getattr(u, 'output_tokens', 0))
    return json.loads(text)


COPY_SCHEMA = {
    'type': 'object',
    'properties': {
        'hook': {'type': 'string'},
        'cta': {'type': 'string'},
        'caption': {'type': 'string'},
        'hashtags': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['hook', 'cta', 'caption', 'hashtags'],
    'additionalProperties': False,
}


CHANNELS = ('facebook', 'instagram', 'youtube')


def fb_tokens(game=None, env=None):
    """Тоглоом бүр өөрийн сувагтай (2026-12-09, CEO «тоглоом бүр бие даасан маркетингтай»).
    TWOFESS_FB_PAGE_ID + TWOFESS_FB_PAGE_TOKEN (+ TWOFESS_IG_USER_ID) байвал тэр тоглоомын пост Facebook, Instagram-д
    өөрийн хуудаст; TWOFESS_YT_REFRESH_TOKEN байвал YouTube-д өөрийн сувагт (Google апп нь Kittera-гийнх хэвээр).
    Байхгүй бол Kittera-гийн сувагт. own = аль суваг тоглоомын өөрийнх (дагагчийг тусад нь тоолно)."""
    env = os.environ if env is None else env
    tk = {
        'page': env.get('FB_PAGE_ID', ''), 'token': env.get('FB_PAGE_TOKEN', ''),
        'ig': env.get('IG_USER_ID', ''),
        # YouTube: Kittera-гийн Google Cloud апп (OAuth client) + @kitterastudio сувгийн refresh token.
        'yt_id': env.get('YT_CLIENT_ID', ''), 'yt_secret': env.get('YT_CLIENT_SECRET', ''),
        'yt_refresh': env.get('YT_REFRESH_TOKEN', ''),
        'own': {c: False for c in CHANNELS},
    }
    g = (game or '').upper()
    if g and env.get(g + '_FB_PAGE_ID') and env.get(g + '_FB_PAGE_TOKEN'):
        tk.update(page=env[g + '_FB_PAGE_ID'], token=env[g + '_FB_PAGE_TOKEN'], ig=env.get(g + '_IG_USER_ID', ''))
        tk['own'].update(facebook=True, instagram=True)
    if g and env.get(g + '_YT_REFRESH_TOKEN'):
        tk['yt_refresh'] = env[g + '_YT_REFRESH_TOKEN']
        tk['own']['youtube'] = True
    return tk


def channel_ready(ch, tk):
    if ch == 'youtube':
        return bool(tk['yt_id'] and tk['yt_secret'] and tk['yt_refresh'])
    return bool(tk['token'] and (tk['page'] if ch == 'facebook' else tk['ig'] if ch == 'instagram' else False))


# ─────────────────────────── draft ───────────────────────────

WRITER_SYSTEM = """Чи Kittera тоглоомын студийн сошиал постыг бичнэ. Уншигч нь 18–35 насны монгол залуус.
Дүрэм:
- Монгол хүн өөрөө ярьдаг шиг, байгалийн ярианы хэлээр бич. Англиас орчуулсан мэт бүтэц хэрэглэхгүй.
- Урт зураас (— эсвэл –) ХЭЗЭЭ Ч хэрэглэхгүй. Таслал, цэг, «·» хэрэглэнэ.
- «хуучин хайрт» биш «EX» (EX-тэйгээ, EX-ээ).
- Асуултын хариуг бичихгүй, тоглоомын дүрмийг урт тайлбарлахгүй. Байхгүй боломж, үнэ, хямдрал зохиохгүй. AI гэж дурдахгүй.
- hook: видеоны эхний 2 секундэд том үсгээр гарна. 7-оос цөөн үг, үзэгчид өөрт нь шууд хандсан асуулт эсвэл сорил («Чи юу гэж хариулах вэ?», «Найзууд чинь чамайг сонгох уу?» гэх мэт). Emoji, hashtag, хашилтгүй.
- cta: видео, зураг дээр том гарах уриа, 6-аас цөөн үг, цэг, emoji-гүй. Гурван үйлдлийн НЭГИЙГ асуултын утгаар сонго:
  · mention: асуулт тодорхой хүн рүү заадаг бол («хэн нь вэ», «ийм найз», «хамгийн … хүн»). Жишээ: «Тэр найзаа mention хийгээрэй».
  · сэтгэгдэл: хүн бүр өөрийн хариулттай нээлттэй асуулт бол. Жишээ: «Хариултаа сэтгэгдэлд бичээрэй».
  · илгээх: асуултыг өөр хүнээс асуух ёстой бол (хайрт, найз, ээжээсээ асуух). Жишээ: «Хайртдаа илгээгээд асуугаарай», «Найздаа илгээгээд хариуг нь хар».
  Асуулттай логикоор уялдсан байна: «Чи … уу?» гэж үзэгчээс өөрөөс нь асуусан бол найзаа mention хийлгэхгүй. Сүүлийн постуудын уриаг давтахгүй, гурван үйлдлийг ээлжлэн хэрэглэ.
- caption: эхний өгүүлбэр нь cta-тай ИЖИЛ үйлдлийг өөр үгээр урина (ижил хэллэгийг давтахгүй). Дараа нь 1–2 богино өгүүлбэр, сайтын хаягийг нэг удаа бичээд үнэгүй, бүртгэлгүй гэдгийг хэл. Хамгийн ихдээ 1 emoji. Hashtag caption-д бичихгүй.
- hashtags: 3–5, жижиг үсгээр.
Зөвхөн JSON буцаа: {"hook": "...", "caption": "...", "hashtags": ["#...", "..."]}"""


def clean_cta(s):
    """Уриа: цэг, emoji, хашилтгүй, 45 тэмдэгтээс богино; хоосон эсвэл илт алдаатай бол '' (тогтмол уриа орно)."""
    s = re.sub(r'[\U0001F300-\U0001FAFF\u2600-\u27BF«»"“”]', '', clean_text(s or '', 60)).strip().rstrip('.!').strip()
    if not s or len(s) > 45 or copy_problems(s, ''):
        return ''
    return s


def write_copy(game, audience, kind_name, question, recent_hooks, recent_ctas=()):
    user = (f"Тоглоом: {GAME_ABOUT[game]}\nСайт: {GAME_URL[game]}\nЭнэ постын үзэгчид: {audience}\n"
            f"Картын төрөл: {kind_name}\nВидеон дээр гарах карт: «{question}»\n"
            f"Сүүлийн hook-ууд (давтахгүй): {'; '.join(recent_hooks[:10]) or 'алга'}\n"
            f"Сүүлийн уриа (давтахгүй): {'; '.join(recent_ctas[:6]) or 'алга'}")
    data = claude(SONNET, WRITER_SYSTEM, user, COPY_SCHEMA)
    data, edited = polish_copy(game, f'Видеон дээр гарах карт: «{question}»\nЭнэ постын үзэгчид: {audience}', data)
    hook = clean_text(data.get('hook', ''), 70)
    if len(hook) < 4:
        hook = DEFAULT_HOOK[game]
    return hook, build_caption(game, data.get('caption', ''), data.get('hashtags', [])), edited, clean_cta(data.get('cta'))


def fallback_copy(game, audience):
    cap = (f'{audience} хамт байхдаа нэг утсаар тоглоорой.' if game == 'meowfess'
           else 'Өдөр бүр нэг асуулт, хоёулаа хариулсны дараа л харна.')
    return DEFAULT_HOOK[game], build_caption(game, cap + ' ' + GAME_URL[game] + ' · Үнэгүй, бүртгэлгүй.', [])


def load_sources(con):
    import requests
    src = {}
    try:
        html = requests.get('https://meowfess.kittera.com/', timeout=30).text
        src['meowfess'] = parse_decks(html)
    except Exception as e:
        log('meowfess хуудас уншигдсангүй:', e)
    try:
        # {n} = хайртынх нь нэр (апп тавина). Олон нийтийн reels-д «хайрт чинь».
        rows = con.execute("select pos, regexp_replace(regexp_replace(q, '^[{]n[}]', 'Хайрт чинь'), '[{]n[}]', 'хайрт чинь', 'g') as q "
                           "from tf_questions order by pos").fetchall()
        src['twofess'] = {'daily': {'name': 'Хосууд', 'note': 'хосууд', 'color': '#d9443a',
                                    'cards': [('q', r['q']) for r in rows]}}
    except Exception as e:
        log('twofess асуулт уншигдсангүй:', e)
    return src


def ensure_themes(con, src):
    for game, decks in src.items():
        for dk, d in decks.items():
            kinds = {}
            for k, _ in d['cards']:
                kinds[k] = kinds.get(k, 0) + 1
            for k, n in kinds.items():
                if n < 3:
                    continue
                key = f'{game}:{dk}:{k}'
                label = (f"{d['name']} · {MEOWFESS_KINDS.get(k, k)}" if game == 'meowfess'
                         else 'Twofess · Өдрийн асуулт')
                con.execute('insert into mkt_themes (key, game, deck, kind, label) values (%s,%s,%s,%s,%s) '
                            'on conflict (key) do nothing', (key, game, dk, k, label))


def is_image(p):
    return ((p.get('meta') or {}).get('kind') == 'image')


def pick_image(items, used, games, last_game=None):
    """images.json-оос ашиглаагүй зураг: өмнөх постын тоглоомоос өөр тоглоомыг түрүүлж (ээлжлэн), дарааллаар нь."""
    free = [i for i in items if i['file'] not in used and i['game'] in games]
    if not free:
        return None
    other = [i for i in free if i['game'] != last_game]
    return (other or free)[0]


IMAGE_WRITER = """Зураг дээр юу байгааг тайлбарласан бичвэр өгнө. Түүнд тохирох сошиал постын бичвэр бич.
- hook: зураг дээр ТОМ гарах асуулт, 7-оос цөөн үг, үзэгчид шууд хандсан асуулт (асуултын тэмдэгтэй).
- caption: эхний өгүүлбэр нь зурган дээрх мөчийг үзэгчдийн амьдралтай холбож, cta-тай ИЖИЛ үйлдлийг өөр үгээр урина.
  Дараа нь 1-2 богино өгүүлбэр, сайтын хаягийг нэг удаа бичээд үнэгүй, бүртгэлгүй гэдгийг хэл. Хамгийн ихдээ 1 emoji.
- hashtags: 3-5, жижиг үсгээр."""


def write_image_copy(game, scene, recent_hooks, recent_ctas=()):
    data = claude(SONNET, WRITER_SYSTEM + '\n\n' + IMAGE_WRITER, f"Тоглоом: {game} ({GAME_ABOUT[game]})\nСайт: {GAME_URL[game]}\n"
                  f"Зураг: {scene}\nСүүлийн hook-ууд (давтахгүй): {'; '.join(recent_hooks[:10]) or 'алга'}\n"
                  f"Сүүлийн уриа (давтахгүй): {'; '.join(recent_ctas[:6]) or 'алга'}", COPY_SCHEMA)
    data, edited = polish_copy(game, f'Зураг: {scene}', data)
    hook = clean_text(data.get('hook', ''), 70) or DEFAULT_HOOK[game]
    return hook, build_caption(game, data.get('caption', ''), data.get('hashtags', [])), edited, clean_cta(data.get('cta'))


# ─────────────────────────── редактор, бичвэрийн шалгалт ───────────────────────────
# 2026-12-09, CEO: постод утгагүй, орчуулсан мэт, нөхцөл буруу өгүүлбэр гарч байсан («Хайртаа чинь…», «#алinьвэ»).
# Хоёр давхар хамгаалалт: ① бичигчийн (Sonnet) гаргасныг редактор (Opus) уншиж засна; ② нийтлэхийн өмнө энгийн код
# (copy_problems) илт алдааг барина: тэр үед ноорог АВТОМАТААР нийтлэгдэхгүй, удирдлагад улаанаар анхааруулна.

EDIT_SCHEMA = {
    'type': 'object',
    'properties': {
        'hook': {'type': 'string'},
        'cta': {'type': 'string'},
        'caption': {'type': 'string'},
        'hashtags': {'type': 'array', 'items': {'type': 'string'}},
        'changes': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['hook', 'cta', 'caption', 'hashtags', 'changes'],
    'additionalProperties': False,
}

EDITOR_SYSTEM = """Чи монгол хэлний туршлагатай редактор. Kittera тоглоомын студийн сошиал постын бичвэрийг нийтлэхээс өмнө уншиж засна.
Уншигч нь 18–35 насны монгол залуус.

Юуг засах:
- Монгол хүн найздаа утсаар ярихдаа хэлэхгүй өгүүлбэр: англиас орчуулсан мэт бүтэц, номын хэллэг, утгагүй эсвэл бүрхэг өгүүлбэр.
- Буруу нөхцөл, давхар эзэмшил («Хайртаа чинь» биш «Хайрт чинь»), дутуу үг, давхардсан үг, зөв бичгийн алдаа.
- Hook нь картын асуулттай (эсвэл зурагтай) утгаар холбогдож, үзэгчид шууд хандсан асуулт эсвэл сорил байна.
- cta (видео, зураг дээр гарах уриа): асуулттай логикоор уялдсан эсэхийг шалга. Үзэгчээс өөрөөс нь асуусан бол «найзаа mention хий» биш
  «Хариултаа сэтгэгдэлд бичээрэй» эсвэл «… илгээгээд асуугаарай». Асуулт хүн рүү заадаг бол mention. 6-аас цөөн үг, цэггүй, байгалийн ярианы хэлээр.
  Жишээ: «Найздаа илгээгээд асуу хариулт» → «Найздаа илгээгээд асуугаарай»; «Сэтгэгдэлдээ хариулт бич» → «Хариултаа сэтгэгдэлд бичээрэй».
- Hashtag: нэг бүр нь зөвхөн кирилл эсвэл зөвхөн латин үсэгтэй, утгатай, зайгүй үг. Утгагүй эсвэл үсэг холилдсоныг засах эсвэл хасах.

Юуг хадгалах:
- Зөв, байгалийн бичвэрийг БҮҮ өөрчил. Санаа, бүтэц (эхний өгүүлбэрийн урилга, сайтын хаяг, «үнэгүй, бүртгэлгүй»), emoji-г хадгал.
- Шинэ мэдээлэл, үнэ, боломж бүү нэм. Урт зураас (— –) бүү хэрэглэ.
- Twofess, Meowfess, Kittera-г латинаар, араас нь нөхцөл залгалгүй бич. «EX», «EX-тэйгээ» хэвээр.
- Монгол үг байхад харь үг бүү оруул: «коммент» биш «сэтгэгдэл», «лайк» биш «таалагдсан». «mention хийгээрэй» хэвээр.
- Hook 7-оос цөөн үг, emoji, hashtag, хашилтгүй. Картын асуултыг үгчлэн бүү давт: карт видеон дээр тусдаа гарна.

Жишээ (буруу → зөв):
- «Хайртаа чинь юу гэж бодож байна?» → «Хайрт чинь юу гэж хариулах бол?»
- «Шинэ танилтай хоёр хоёрхон картаар л яриа эхэлчихнэ.» → «Шинэ танилтайгаа хоёрхон асуултад хариулахад л яриа эхэлчихнэ.»
- «Нэг утсаа ээлжлээд өнгөрүүлэхэд арга хэмжээ илүү сэтгэл татна.» → «Нэг утсыг гараас гарт дамжуулаад тоглоход л арга хэмжээ хөгжилтэй болно.»
- «Баг доторх хамгийн сайн санаа гаргагчийг хамтдаа сонгоод үз, инээд хөөр дэлгэрнэ.» → «Багтаа хамгийн олон санаа гаргадаг хүн хэн бэ, хамтдаа сонгоод үз.»
- «Сайхан сэтгэлээр ном авчихаад тавиур дээр тоос болгосон хүн» → «Ном аваад уншаагүй, тавиур дээр нь тоос сууж байгаа хүн»
- «#алinьвэ» → хасна (латин, кирилл холилдсон).

changes: юуг яагаад зассан тухай богино жагсаалт. Засах зүйлгүй бол хоосон, бичвэрийг яг хэвээр нь буцаа."""


def polish_copy(game, context, data):
    """Бичигчийн гаргасныг редактор уншиж засна. Буцаах: (hook/caption/hashtags, засагдсан эсэх).
    Редактор унавал бичигчийнх хэвээр: нийтлэхийн өмнөх copy_problems хамгаална."""
    src = {'hook': data.get('hook', ''), 'cta': data.get('cta', ''), 'caption': data.get('caption', ''),
           'hashtags': list(data.get('hashtags') or [])}
    try:
        out = claude(EDITOR, EDITOR_SYSTEM, f'Тоглоом: {GAME_ABOUT[game]}\n{context}\n\nБичвэр:\n'
                     + json.dumps(src, ensure_ascii=False), EDIT_SCHEMA, effort='medium')
    except Exception as e:
        log('редактор ажилласангүй, бичигчийнх хэвээр:', e)
        return src, False
    new = {'hook': (out.get('hook') or '').strip() or src['hook'], 'cta': (out.get('cta') or '').strip() or src['cta'],
           'caption': (out.get('caption') or '').strip() or src['caption'],
           'hashtags': out.get('hashtags') or src['hashtags']}
    if out.get('changes'):
        log('редактор зассан:', '; '.join(out['changes'])[:400])
    return new, new != src


CYR = 'А-Яа-яЁёӨөҮү'
# Харилцааны нэр + өөрийн нөхцөл + «чинь/минь/тань» = давхар эзэмшил («Хайртаа чинь»). «удаа чинь» зөв тул зөвхөн эдгээр үгэнд.
OWN_TWICE = re.compile(r'\b(?:хайрт|найз|ээж|аав|хань|нөхөр|эхнэр|охин|хүү|хүүхэд|ах|эгч|дүү|хамтрагч|хос)\w*(?:аа|ээ|оо|өө)'
                       r'\s+(?:чинь|минь|тань)\b', re.I)


def copy_problems(hook, caption):
    """Нийтлэхийн өмнө илт алдааг энгийн дүрмээр барина (AI биш). Хоосон жагсаалт = асуудалгүй."""
    text = (hook or '') + '\n' + (caption or '')
    why = []
    for raw in text.split():
        w = raw.strip('.,!?:;«»"“”()…#·')
        if 'kittera.com' in w or w.startswith('http'):
            continue
        if not (re.search('[A-Za-z]', w) and re.search('[' + CYR + ']', w)):
            continue
        if re.fullmatch(r'(?i)ex-[' + CYR + ']+', w):
            continue
        if re.match(r'(?i)(twofess|meowfess|kittera)', w):
            why.append(f'брэндийн нэрийн ард нөхцөл залгасан: «{w}»')
        else:
            why.append(f'латин, кирилл үсэг холилдсон: «{w}»')
    if DASHES.search(text):
        why.append('урт зураас')
    why += [f'давхар эзэмшил: «{m.group(0)}»' for m in OWN_TWICE.finditer(text)]
    if text.count('«') != text.count('»'):
        why.append('хашилт дутуу')
    return list(dict.fromkeys(why))


def split_caption(caption):
    """build_caption-ийн урвуу: (бичвэр, төгсгөлийн hashtag-ууд)."""
    parts = (caption or '').rsplit('\n\n', 1)
    if len(parts) == 2 and parts[1].strip() and all(t.startswith('#') for t in parts[1].split()):
        return parts[0], parts[1].split()
    return caption or '', []


def cmd_polish():
    """python mkt.py polish 10 12 — хүлээгдэж буй постын hook, бичвэрийг редактороор засна, hook өөрчлөгдвөл видеог дахин угсарна."""
    con = db()
    src = load_sources(con)
    for pid in sys.argv[2:]:
        p = con.execute("select * from mkt_posts where id = %s and status in ('draft','approved')", (int(pid),)).fetchone()
        if not p:
            log('засах пост алга', pid)
            continue
        if p['card_kind'] in ('tipvid', 'upload'):  # видеон дээрх асуулт бэлэн файлд шингэсэн: бичвэр засвал видеотой зөрнө
            log('зөвлөмжийн бичлэгийг засахгүй', pid)
            continue
        body, tags = split_caption(p['caption'])
        ctx = ('Зураг: ' if is_image(p) else 'Видеон дээр гарах карт: ') + '«' + (p['card'] or '') + '»'
        data, edited = polish_copy(p['game'], ctx, {'hook': p['hook'], 'caption': body, 'hashtags': tags})
        if not edited:
            log('засах зүйлгүй', pid)
            continue
        hook = clean_text(data['hook'], 70) or p['hook']
        caption = build_caption(p['game'], data['caption'], data['hashtags'])
        con.execute("update mkt_posts set hook = %s, caption = %s, meta = coalesce(meta, '{}'::jsonb) || %s::jsonb where id = %s",
                    (hook, caption, json.dumps({'copy_edit': True}), p['id']))
        log('зассан', pid, p['hook'], '→', hook)
        if hook != p['hook'] and not is_image(p):
            render_post(con, src, dict(p, hook=hook))
            log('дахин угсрав', pid)


TIP_CTA = 'Хайртдаа илгээгээд хамтдаа туршаарай'


def tip_for_day(con, day):
    """Twofess-ийн апп тэр өдөр харуулдаг зөвлөмж (index.html renderTips: dnum(өдөр) % тоо, live, n-ээр эрэмбэлсэн).
    Сошиалын пост апп дээрх «Өнөөдрийн зөвлөмж»-тэй ИЖИЛ байна: постоос орсон хүн яг тэрийг апп дээрээ харна."""
    try:
        rows = con.execute('select n, topic, t, b from tf_tips where live order by n').fetchall()
    except Exception as e:
        log('зөвлөмж уншигдсангүй', e)
        return None
    if not rows:
        return None
    return rows[(day - dt.date(1970, 1, 1)).days % len(rows)]


def draft_tip(con, g, t):
    """Twofess-ийн өдрийн зургийн пост = хосын зөвлөмж (2026-12-10 CEO «өдөр бүр нэгийг»)."""
    tip = tip_for_day(con, t.astimezone(UB).date())
    if not tip:
        return False
    theme = g + ':tip'
    con.execute("insert into mkt_themes (key, game, label, active) values (%s, %s, %s, false) on conflict (key) do nothing",
                (theme, g, 'Twofess · Хосын зөвлөмж'))
    caption = (f"💡 {tip['t']}\n\n{tip['b']}\n\n{TIP_CTA} 💜\n"
               f"Twofess апп дээр өдөр бүр нэг шинэ зөвлөмж гардаг: {GAME_URL[g]}")
    cover = compose_tip_post(t.astimezone(UB).strftime('%Y%m%d'), g, tip)  # зураг бүтэхгүй бол пост үүсэхгүй
    pid = con.execute(
        'insert into mkt_posts (theme, game, card, card_kind, hook, caption, cover, scheduled_at, meta) '
        "values (%s,%s,%s,'image',%s,%s,%s,%s,%s) returning id",
        (theme, g, tip['topic'], tip['t'], caption, cover, t,
         json.dumps({'kind': 'image', 'tip': tip['n'], 'cta': TIP_CTA}))).fetchone()['id']
    log('зөвлөмжийн ноорог', pid, tip['n'], t.astimezone(UB).strftime('%m-%d %H:%M'))
    return True


def compose_tip_post(day, game, tip):
    from render import compose_tip_image
    out = f'/media/images/tip-{day}.jpg'
    compose_tip_image(out, game, tip['topic'], tip['t'], tip['b'], REEL_ART + IMG_LOGO[game], REEL_ART + REEL_STICKER[game][1], TIP_CTA)
    return f'/media/images/tip-{day}.jpg?v={int(time.time())}'


TIPVID_LIST = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'tipvideos.json')
# CEO 2026-12-13: хоёр төрлийн маркетинг, нэг суваг нэг төрөл. Жүжигчид (Номин, Билгүүн) = Twofess-ийн суваг, муур = Meowfess-ийн суваг.
# Тиймээс муурын зөвлөмжийн бичлэг Twofess-ийн 10:00-д ГАРАХГҮЙ (Meowfess-д багцаар, meta.batch='meowfess-tips-en').
TIPVID_TWOFESS = False
TIPVID_CTA = 'One question a day for the two of you'  # бичлэгийн төгсгөлийн уриа (CEO 2026-12-13: англи)


def tipvid_next(items, used, exists):
    """Дараалал дахь нийтлэгдээгүй ЭХНИЙ бичлэг. Файл нь серверт хараахан ороогүй бол 'wait' (дарааллаа алгасахгүй),
    бүгд ашиглагдсан бол None (хуучин зургийн зөвлөмж үргэлжилнэ)."""
    for it in sorted(items, key=lambda x: x['no']):
        if it['no'] in used:
            continue
        return it if exists(it['file']) else 'wait'
    return None


def draft_tip_video(con, g, t):
    """Twofess-ийн 10:00 = хосын зөвлөмжийн бичлэг, 1-рээс дарааллаар өдөрт нэг (2026-12-11 CEO «эхнээс нь өдөр бүр
    10 цагаас, өмнөх зөвлөмжүүдийн оронд»). Татгалзсан бичлэг ч ашигласанд тооцогдоно (дахин санал болгохгүй).
    Буцаана: True = пост үүссэн эсвэл файл хүлээж байна (зургийн зөвлөмж ГАРАХГҮЙ), False = бүх бичлэг дууссан."""
    try:
        items = json.load(open(TIPVID_LIST))['videos']
    except Exception as e:
        log('tipvideos.json уншигдсангүй', e)
        return False
    used = {int(r['n']) for r in con.execute("select meta->>'tipvid' n from mkt_posts where meta ? 'tipvid'").fetchall()}
    it = tipvid_next(items, used, lambda f: os.path.exists(f'{MEDIA}/tipvid/{f}'))
    if it is None:
        return False
    if it == 'wait':
        log('зөвлөмжийн дараагийн бичлэг серверт ороогүй, хүлээж байна', t.astimezone(UB).strftime('%m-%d'))
        return True
    theme = g + ':tip:video'
    con.execute("insert into mkt_themes (key, game, label, active) values (%s, %s, %s, false) on conflict (key) do nothing",
                (theme, g, 'Twofess · Зөвлөмжийн бичлэг'))
    if it.get('caption'):  # англи бэлэн тайлбар (hashtag-тай): build_caption монгол «Тоглох:» нэмдэг тул шууд
        caption = it['caption']
    else:
        caption = build_caption(g, f"{it['hook']}\n\n💡 {it['title']}\n{it['body']}\n\n{TIPVID_CTA} 💜\nTwofess: {GAME_URL[g]}",
                                ['couples', 'relationshiptips'])
    base = '/media/tipvid/' + it['file']
    v = int(time.time())
    pid = con.execute(
        'insert into mkt_posts (theme, game, card, card_kind, hook, caption, cover, video, scheduled_at, meta) '
        "values (%s,%s,%s,'tipvid',%s,%s,%s,%s,%s,%s) returning id",
        (theme, g, it['title'], it['hook'], caption, base[:-4] + f'.jpg?v={v}', base + f'?v={v}', t,
         json.dumps({'kind': 'tipvid', 'tipvid': it['no'], 'tip': it['tip'], 'cta': TIPVID_CTA,
                     'music': 'Love in the Air · Ahjay Stelino'}))).fetchone()['id']
    log('зөвлөмжийн бичлэгийн ноорог', pid, it['no'], t.astimezone(UB).strftime('%m-%d %H:%M'))
    return True


def load_images():
    try:
        return json.load(open(IMAGES_LIST))['images']
    except Exception as e:
        log('images.json уншигдсангүй', e)
        return None


def slot_busy(con, t, g):
    """Тэр цагт тэр апп-ын татгалзаагүй пост аль хэдийн байна уу (давхар ноорог үүсгэхгүй)."""
    return con.execute("select 1 from mkt_posts where scheduled_at = %s and game = %s and status <> 'rejected'",
                       (t, g)).fetchone() is not None


def draft_image_slot(con, items, g, t, allow_tip=True):
    """Нэг цагт нэг апп-ын зургийн пост. Twofess: хосын зөвлөмж (allow_tip), бүтэхгүй бол ердийн зураг."""
    if g == 'twofess' and allow_tip:  # Twofess 10:00: зөвлөмжийн бичлэг; дууссан бол зургийн зөвлөмж; бүтэхгүй бол ердийн зураг
        try:
            if TIPVID_TWOFESS and draft_tip_video(con, g, t):
                return True
        except Exception as e:
            log('зөвлөмжийн бичлэгийн пост бүтсэнгүй', e)
        try:
            if draft_tip(con, g, t):
                return True
        except Exception as e:
            log('зөвлөмжийн пост бүтсэнгүй', e)
    used = {r['f'] for r in con.execute("select meta->>'image' f from mkt_posts where meta->>'kind' = 'image'").fetchall()}
    it = pick_image(items, used, [g])
    if not it:
        log('нийтлэх зураг дууссан (images.json)', g)
        return False
    theme = it['game'] + ':image'
    con.execute("insert into mkt_themes (key, game, label, active) values (%s, %s, %s, false) on conflict (key) do nothing",
                (theme, it['game'], it['game'].capitalize() + ' · Зураг'))
    recent = [r['hook'] for r in con.execute('select hook from mkt_posts order by id desc limit 10').fetchall()]
    try:
        hook, caption, _, cta = write_image_copy(it['game'], it['scene'], recent, recent_ctas(con))
    except Exception as e:
        log('зургийн бичвэр бичигдсэнгүй, бэлэн загвар:', e)
        hook, caption = fallback_copy(it['game'], '')
        cta = ''
    pid = con.execute(
        'insert into mkt_posts (theme, game, card, card_kind, hook, caption, cover, scheduled_at, meta) '
        "values (%s,%s,%s,'image',%s,%s,%s,%s,%s) returning id",
        (theme, it['game'], it['scene'], hook, caption, '/media/images/' + it['file'], t,
         json.dumps({'kind': 'image', 'image': it['file'], 'cta': cta or None}))).fetchone()['id']
    try:
        con.execute('update mkt_posts set cover = %s where id = %s', (compose_image_post(pid, it['game'], it['file'], hook, cta), pid))
    except Exception as e:  # логотой зураг бүтэхгүй бол цэвэр зургаар нь нийтэлнэ
        log('зургийн загвар бүтсэнгүй', pid, e)
    log('зургийн ноорог', pid, it['file'], t.astimezone(UB).strftime('%m-%d %H:%M'))
    return True


def draft_images(con, st, now):
    """Ирэх 3 өдрийн IMG_HOUR цагт зургийн пост (хоосон байвал)."""
    items = load_images()
    if items is None:
        return
    games = [g for g in st['games'] if g in GAME_URL]
    today = now.astimezone(UB).date()
    for d in range(3):
        day = today + dt.timedelta(days=d)
        t = dt.datetime(day.year, day.month, day.day, IMG_HOUR, tzinfo=UB)
        if t <= now + dt.timedelta(hours=1):
            continue
        for g in games:  # апп бүрд өдөрт нэг зураг
            if not slot_busy(con, t, g):
                draft_image_slot(con, items, g, t)


def draft_video(con, src, t, g):
    """Нэг цагт нэг апп-ын видео ноорог. Буцаах: 'made' | 'failed' | 'notheme'."""
    themes = [(r['key'], float(r['weight']) * season_boost(r['key'], t.astimezone(UB).date())) for r in con.execute(
        'select key, weight from mkt_themes where active and game = %s', (g,)).fetchall()
        if r['key'].split(':')[1] in src.get(g, {})]
    last = con.execute("select theme from mkt_posts where card_kind not in ('image','tipvid','upload') and game = %s and scheduled_at < %s "
                       "order by scheduled_at desc limit 1", (g, t)).fetchone()
    th = pick_theme(themes, last['theme'] if last else None)
    if not th:
        log('сэдэв алга')
        return 'notheme'
    game, dk, kind = th.split(':')
    deck = src[game][dk]
    used = {r['card'] for r in con.execute('select card from mkt_posts order by id desc limit 300').fetchall()}
    cards = [q for k, q in deck['cards'] if k == kind and q not in used] or [q for k, q in deck['cards'] if k == kind]
    question = random.choice(cards)
    kind_name = MEOWFESS_KINDS.get(kind, 'Асуулт') if game == 'meowfess' else 'Өдрийн асуулт'
    audience = deck['note'] or deck['name']
    recent = [r['hook'] for r in con.execute('select hook from mkt_posts order by id desc limit 10').fetchall()]
    try:
        hook, caption, edited, cta = write_copy(game, audience, kind_name, question, recent, recent_ctas(con))
        via = 'claude+edit' if edited else 'claude'
    except Exception as e:
        log('бичвэр бичигдсэнгүй, бэлэн загвар:', e)
        hook, caption = fallback_copy(game, audience)
        via, cta = 'fallback', ''
    row = con.execute(
        'insert into mkt_posts (theme, game, card, card_kind, hook, caption, scheduled_at, meta) '
        'values (%s,%s,%s,%s,%s,%s,%s,%s) returning id',
        (th, game, question, kind, hook, caption, t, json.dumps({'copy': via, 'deck': dk, 'cta': cta or None}))).fetchone()
    pid = row['id']
    try:
        render_post(con, src, {'id': pid, 'theme': th, 'game': game, 'hook': hook, 'card': question, 'cta': cta})
    except Exception as e:
        con.execute("update mkt_posts set status = 'failed', error = %s where id = %s", (f'видео: {e}'[:400], pid))
        log('видео угсрагдсангүй', pid, e)
        return 'failed'
    con.execute('update mkt_themes set posts = posts + 1 where key = %s', (th,))
    log('ноорог', pid, th, t.astimezone(UB).strftime('%m-%d %H:%M'), hook)
    return 'made'


def draft_sources(con, st):
    src = load_sources(con)
    src = {g: v for g, v in src.items() if g in st['games']}
    if not src:
        log('асуултын эх сурвалж алга')
        return None
    ensure_themes(con, src)
    return src


def cmd_draft():
    con = db()
    st = con.execute('select * from mkt_settings where id = 1').fetchone()
    if st['paused']:
        log('түр зогссон')
        return
    src = draft_sources(con, st)
    if not src:
        return
    now = dt.datetime.now(dt.timezone.utc)
    draft_images(con, st, now)
    today = now.astimezone(UB).date()
    slots = []
    for d in range(3):
        day = today + dt.timedelta(days=d)
        for h in slot_hours(st['per_day'], st['post_hour']):
            t = dt.datetime(day.year, day.month, day.day, h, tzinfo=UB)
            if t > now + dt.timedelta(hours=1):
                # Апп бүр өөрийн сувагтай тул цаг бүрд тоглоом бүрээс нэг видео (2026-12-10 CEO «апп бүр дээр»).
                slots += [(t, g) for g in src]
    made = 0
    for t, g in slots:
        if made >= 12 or slot_busy(con, t, g):
            continue
        r = draft_video(con, src, t, g)
        if r == 'notheme':
            return
        made += r == 'made'
    log('шинэ ноорог', made)


# Татгалзсан постын оронд шинэ ноорог (2026-12-10, CEO «татгалзмагц дараагийн санал гарах»). Өмнө нь хоосон цагийг зөвхөн
# өглөөний draft (09:05) нөхдөг тул өнөөдрийн постыг татгалзвал тэр цаг хоосон өнгөрдөг байв. cron 10 минут тутам
# (draft-ын түгжээтэй хамт, давхар ноорог үүсгэхгүй). Татгалзсан цаг REFILL_LEAD-ээс холгүй бол нөхөхгүй (бэлдэж амжихгүй).
REFILL_LEAD = dt.timedelta(minutes=30)
REFILL_MAX = 4  # нэг удаад


def refill_slots(rejected, busy, now, video_hours, img_hour, lead=REFILL_LEAD):
    """rejected = [(scheduled_at, game, card_kind, meta)], busy = {(scheduled_at, game)} татгалзаагүй пост бүхий цаг.
    Буцаах: [(scheduled_at, game, 'video'|'image', allow_tip)] цагаар өсөхөөр, давхаргүй. Тохиргоонд байхгүй болсон цаг
    (өдөрт видеоны тоог цөөрүүлсэн г.м.), 3 өдрөөс хойш, хэт ойрын цагийг нөхөхгүй. Зөвлөмжийг татгалзсан бол ердийн зураг."""
    out, seen, tipped = [], set(), set()
    for t, g, kind, meta in rejected:
        if (meta or {}).get('tip'):
            tipped.add((t, g))
    for t, g, kind, meta in sorted(rejected, key=lambda r: r[0]):
        key = (t, g)
        if key in seen or key in busy or t <= now + lead or t > now + dt.timedelta(days=3):
            continue
        h, m = t.astimezone(UB).hour, t.astimezone(UB).minute
        img = kind == 'image'
        if m or (img and h != img_hour) or (not img and h not in video_hours):
            continue
        seen.add(key)
        out.append((t, g, 'image' if img else 'video', key not in tipped))
    return out


PEAK_DEFAULT = (9, 13, 21)  # УБ: АНУ орой, Европ өглөө, Европ орой (өгөгдөл хүрэлцэхгүй үед)


def peak_hours(stats, n=3, gap=4, min_posts=6, default=PEAK_DEFAULT):
    """stats = [(УБ цаг, үзэлт)] нийтэлсэн постуудаар. Дунджаар хамгийн их үзэлттэй n цагийг (хоорондоо gap+ цаг, CEO 2026-12-17 «4 цагийн дүрэм») сонгоно.
    Цаг бүрт 2+ пост, нийт min_posts+ байхгүй бол default. (CEO 2026-12-16 «оргил цагаар нь аналитика харж байгаад»)"""
    if len(stats) < min_posts:
        return sorted(default)
    by = {}
    for h, v in stats:
        by.setdefault(h, []).append(v)
    rank = sorted((h for h, vs in by.items() if len(vs) >= 2), key=lambda h: (-sum(by[h]) / len(by[h]), h))
    got = []
    for h in rank:
        if all(min(abs(h - g), 24 - abs(h - g)) >= gap for g in got):
            got.append(h)
        if len(got) == n:
            break
    for h in default:  # дутуу бол үндсэн цагаар нөхнө
        if len(got) < n and all(min(abs(h - g), 24 - abs(h - g)) >= gap for g in got):
            got.append(h)
    return sorted(got)


MIN_GAP = dt.timedelta(hours=4)  # CEO 2026-12-17 «4 цагийн дүрэм»: нэг сувагт хоёр пост 4+ цагийн зайтай


def peak_slots(hours, now, busy, k, lead=dt.timedelta(minutes=30), gap=MIN_GAP):
    """now-оос lead-ээс хойшхи k ширхэг УБ цаг (өдөр бүр hours). busy ба сонгосон цагаас gap-аас ойр цагийг алгасна."""
    out, day, taken = [], now.astimezone(UB).date(), set(busy)
    for _ in range(60):
        if len(out) >= k:
            break
        for h in hours:
            t = dt.datetime(day.year, day.month, day.day, h, tzinfo=UB)
            if t > now + lead and len(out) < k and all(abs(t - b) >= gap for b in taken):
                out.append(t)
                taken.add(t)
        day += dt.timedelta(days=1)
    return out


def retime_auto(con):
    """meta.auto_time = 'true' батлагдсан постуудыг тухайн тоглоомын сувгийн оргил цагт дахин байрлуулна (өдөрт 3)."""
    now = dt.datetime.now(dt.timezone.utc)
    games = [r['game'] for r in con.execute("select distinct game from mkt_posts where status = 'approved' "
                                            "and meta->>'auto_time' = 'true' and scheduled_at > now()").fetchall()]
    for g in games:
        q = ("select extract(hour from p.published_at at time zone 'Asia/Ulaanbaatar')::int as h, coalesce(sum(m.views), 0) as v "
             "from mkt_posts p join lateral (select distinct on (channel) * from mkt_metrics where post_id = p.id "
             "order by channel, day desc) m on true where p.status = 'published' and p.published_at > now() - interval '60 days' {} "
             "group by p.id, h")
        stats = [(r['h'], float(r['v'])) for r in con.execute(q.format('and p.game = %s'), (g,)).fetchall()]
        if len(stats) < 6:  # өөрийн сувгийн өгөгдөл бага: Kittera-ийн бүх суваг
            stats = [(r['h'], float(r['v'])) for r in con.execute(q.format('')).fetchall()]
        hours = peak_hours(stats)
        posts = con.execute("select id, scheduled_at from mkt_posts where game = %s and status = 'approved' "
                            "and meta->>'auto_time' = 'true' and scheduled_at > now() + interval '30 minutes' "
                            "order by scheduled_at, id", (g,)).fetchall()
        ids = [p['id'] for p in posts]
        busy = {r['scheduled_at'] for r in con.execute(
            "select scheduled_at from mkt_posts where game = %s and status <> 'rejected' and scheduled_at > now() - interval '4 hours' "
            "and not (id = any(%s))", (g, ids)).fetchall()}
        for p, t in zip(posts, peak_slots(hours, now, busy, len(posts))):
            if p['scheduled_at'] != t:
                con.execute('update mkt_posts set scheduled_at = %s where id = %s', (t, p['id']))
                log('оргил цаг', g, p['id'], t.astimezone(UB).strftime('%m-%d %H:%M'), hours)


def cmd_refill():
    con = db()
    retime_auto(con)
    st = con.execute('select * from mkt_settings where id = 1').fetchone()
    if st['paused']:
        return
    now = dt.datetime.now(dt.timezone.utc)
    rej = con.execute("select scheduled_at, game, card_kind, meta from mkt_posts where status = 'rejected' "
                      "and scheduled_at > %s and scheduled_at <= %s", (now + REFILL_LEAD, now + dt.timedelta(days=3))).fetchall()
    if not rej:
        return  # ихэнх үед энд дуусна: ачаалал 1 асуулга
    busy = {(r['scheduled_at'], r['game']) for r in con.execute(
        "select scheduled_at, game from mkt_posts where status <> 'rejected' and scheduled_at > %s", (now,)).fetchall()}
    todo = refill_slots([(r['scheduled_at'], r['game'], r['card_kind'], r['meta']) for r in rej], busy, now,
                        set(slot_hours(st['per_day'], st['post_hour'])), IMG_HOUR)
    todo = [x for x in todo if x[1] in st['games']][:REFILL_MAX]
    if not todo:
        return
    src = draft_sources(con, st) if any(x[2] == 'video' for x in todo) else {}
    items = load_images() if any(x[2] == 'image' for x in todo) else []
    for t, g, kind, allow_tip in todo:
        if slot_busy(con, t, g):
            continue
        if kind == 'image':
            if items is not None:
                draft_image_slot(con, items, g, t, allow_tip)
        elif src and g in src:
            draft_video(con, src, t, g)
        log('татгалзсаны оронд', g, t.astimezone(UB).strftime('%m-%d %H:%M'), kind)


def best_window(levels, n, lo=0):
    """levels = блок бүрийн дууны хүч. n блок урттай хамгийн чанга хэсгийн эхлэх индекс (lo-оос хойш).
    Хөгжмийн оршил ихэвчлэн нам тул 10 секундэд хамгийн «амьд» хэсгийг сонгоно."""
    if len(levels) < n + lo:
        return 0
    cur = sum(levels[lo:lo + n])
    best, at = cur, lo
    for i in range(lo + 1, len(levels) - n + 1):
        cur += levels[i + n - 1] - levels[i - 1]
        if cur > best:
            best, at = cur, i
    return at


def music_start(path, length=10.0, block=0.5):
    """Дууны файлаас length секундын хамгийн чанга хэсгийн эхлэлийг (секунд) олно. Төгсгөлийн 2 с-ийг алгасна."""
    raw = subprocess.run(['ffmpeg', '-v', 'error', '-i', path, '-ac', '1', '-ar', '8000', '-f', 's16le', '-'],
                         capture_output=True, check=True).stdout
    pcm = array('h')
    pcm.frombytes(raw[:len(raw) // 2 * 2])
    step = int(8000 * block)
    levels = [sum(abs(v) for v in pcm[i:i + step]) / step for i in range(0, len(pcm) - step + 1, step)]
    levels = levels[:max(0, len(levels) - int(2 / block))]
    return best_window(levels, int(length / block), lo=int(2 / block)) * block


def music_tracks(game):
    """music.json-оос тухайн тоглоомын, серверт файл нь байгаа аянууд."""
    try:
        tracks = json.load(open(MUSIC_LIST))['tracks']
    except (OSError, ValueError, KeyError):
        return []
    return [dict(t, path=f"{MUSIC}/{t['game']}/{t['id']}.mp3") for t in tracks
            if t.get('game') == game and os.path.exists(f"{MUSIC}/{t['game']}/{t['id']}.mp3")]


def pick_music(tracks, pid):
    """Пост бүрт ээлжлэн өөр ая (дугаараар тогтмол: дахин угсрахад ижил ая)."""
    return sorted(tracks, key=lambda t: t['id'])[pid % len(tracks)] if tracks else None


def render_post(con, src, p):
    """Постын видеог одоогийн hook, карт, багцын өнгөөр (дахин) угсарна. Хөгжим = music.json-оос ээлжлэн."""
    from render import render_reel
    if p.get('card_kind') in ('tipvid', 'upload'):
        raise ValueError('зөвлөмжийн бичлэг серверт угсрагддаггүй (бэлэн файл)')
    _, dk, kind = p['theme'].split(':')
    deck = src[p['game']][dk]
    kind_name = MEOWFESS_KINDS.get(kind, 'Асуулт') if p['game'] == 'meowfess' else 'Өдрийн асуулт'
    label = (deck['name'] + ' · ' + kind_name).upper() if p['game'] == 'meowfess' else 'ӨНӨӨДРИЙН АСУУЛТ'
    track = pick_music(music_tracks(p['game']), p['id'])
    music = None
    if track:
        try:
            music = {'path': track['path'], 'start': music_start(track['path'])}
        except Exception as e:  # хөгжим уншигдахгүй бол чимээгүй угсарна, видео бүтэлгүйтэхгүй
            log('хөгжим уншигдсангүй', track['path'], e)
    os.makedirs(f'{MEDIA}/reels', exist_ok=True)
    render_reel(f"{MEDIA}/reels/{p['id']}.mp4", f"{MEDIA}/reels/{p['id']}.jpg", p['game'], deck['color'], label,
                p['hook'], p['card'], DECK_CTA.get(dk) if p['game'] == 'meowfess' else None, music,
                photo=reel_photo(p['game'], dk, kind, p['id'], p.get('cta') or (p.get('meta') or {}).get('cta')))
    v = int(time.time())  # ?v= = дахин угсарсны дараа хөтөч хуучин видеог кэшээс харуулахгүй
    meta = {'music': f"{track['name']} · {track['artist']}" if music else None,
            'music_id': track['id'] if music else None}
    con.execute('update mkt_posts set video = %s, cover = %s, meta = coalesce(meta, \'{}\'::jsonb) || %s::jsonb '
                'where id = %s',
                (f"/media/reels/{p['id']}.mp4?v={v}", f"/media/reels/{p['id']}.jpg?v={v}", json.dumps(meta), p['id']))


def media_path(url):
    """/media/reels/5.mp4?v=123 → /media/reels/5.mp4 (контейнер доторх файл)."""
    return (url or '').split('?')[0]


def cmd_music_fetch():
    """python mkt.py music-fetch — music.json-ийн дутуу аяыг Mixkit-ээс татна (сервер дахин босгоход)."""
    import requests
    for t in json.load(open(MUSIC_LIST))['tracks']:
        path = f"{MUSIC}/{t['game']}/{t['id']}.mp3"
        if os.path.exists(path):
            continue
        os.makedirs(os.path.dirname(path), exist_ok=True)
        r = requests.get(f"https://assets.mixkit.co/music/{t['id']}/{t['id']}.mp3", timeout=60,
                         headers={'User-Agent': 'Mozilla/5.0'})
        r.raise_for_status()
        open(path, 'wb').write(r.content)
        log('ая татав', path)


def recent_ctas(con):
    return [r['c'] for r in con.execute("select meta->>'cta' c from mkt_posts where meta->>'cta' is not null "
                                        "order by id desc limit 6").fetchall()]


CTA_ONLY_SCHEMA = {'type': 'object', 'properties': {'cta': {'type': 'string'}}, 'required': ['cta'], 'additionalProperties': False}


def cmd_recta():
    """python mkt.py recta — нийтлэгдээгүй постуудад асуулттай уялдсан уриа бичээд видео, зургийг дахин угсарна."""
    con = db()
    src = load_sources(con)
    rule = WRITER_SYSTEM.split('- cta:')[1].split('- caption:')[0]
    for p in con.execute("select * from mkt_posts where status in ('draft','approved') and not (meta ? 'tip') "
                         "order by scheduled_at").fetchall():  # зөвлөмжийн пост тогтмол уриатай
        img = p['card_kind'] == 'image'
        ctx = (f"Зураг: {p['card']}\nЗураг дээрх асуулт: {p['hook']}" if img
               else f"Видеоны эхэнд гарах hook: {p['hook']}\nВидеон дээрх карт: «{p['card']}»")
        out = claude(EDITOR, 'Сошиал постын видео, зураг дээр гарах уриаг (cta) бич. Дүрэм:\n- cta:' + rule +
                     'Зөвхөн JSON: {"cta": "..."}', f"Тоглоом: {GAME_ABOUT[p['game']]}\n{ctx}\n"
                     f"Сүүлийн уриа (давтахгүй): {'; '.join(recent_ctas(con)) or 'алга'}", CTA_ONLY_SCHEMA, effort='medium')
        cta = clean_cta(out.get('cta'))
        if not cta:
            continue
        con.execute("update mkt_posts set meta = coalesce(meta,'{}'::jsonb) || %s::jsonb where id = %s",
                    (json.dumps({'cta': cta}), p['id']))
        p = con.execute('select * from mkt_posts where id = %s', (p['id'],)).fetchone()
        if img:
            con.execute('update mkt_posts set cover = %s where id = %s',
                        (compose_image_post(p['id'], p['game'], p['meta']['image'], p['hook'], cta), p['id']))
        else:
            render_post(con, src, p)
        log('уриа', p['id'], p['game'], '|', p['hook'], '→', cta)


def cmd_reimage():
    """python mkt.py reimage — нийтлэгдээгүй зургийн постуудын зургийг лого, асуулттай загвараар дахин хийнэ."""
    con = db()
    for p in con.execute("select * from mkt_posts where card_kind = 'image' and status in ('draft','approved') and meta ? 'image'").fetchall():
        con.execute('update mkt_posts set cover = %s where id = %s',
                    (compose_image_post(p['id'], p['game'], p['meta']['image'], p['hook'], p['meta'].get('cta')), p['id']))
        log('зураг шинэчлэв', p['id'])


def cmd_rerender():
    """python mkt.py rerender 4 5 6 — ноорог, батлагдсан постын видеог дахин угсарна."""
    con = db()
    src = load_sources(con)
    for pid in sys.argv[2:]:
        p = con.execute("select * from mkt_posts where id = %s and status in ('draft','approved')", (int(pid),)).fetchone()
        if p:
            render_post(con, src, p)
            log('дахин угсрав', pid)


# ─────────────────────────── publish ───────────────────────────

def graph(method, path, tk, **params):
    import requests
    params['access_token'] = tk['token']
    url = path if path.startswith('http') else f'{GRAPH}/{path}'
    r = requests.request(method, url, params=params, timeout=90)
    try:
        js = r.json()
    except Exception:
        js = {}
    if r.status_code >= 400 or 'error' in js:
        msg = (js.get('error') or {}).get('message') or r.text[:200]
        raise RuntimeError(f'Facebook {r.status_code}: {msg}')
    return js


def channel_caption(game, caption, ch):
    """Холбоосонд суваг (?s=facebook): тоглоом хаанаас ирснийг тоолно (Meowfess, Twofess хоёулаа ?s / utm_source уншина).
    2026-12-09 хүртэл Meowfess-т ?src= гэж бичдэг байсан, тоглоом түүнийг уншдаггүй байв."""
    url = GAME_URL[game]
    if url not in caption:
        return caption
    return caption.replace(url, f'https://{url}/?s={ch}', 1)


class PublishError(RuntimeError):
    """Нийтлэх алдаа + аль хэдийн үүссэн байж болох медиагийн id (Facebook reel-ийн video_id), дахин оролдохдоо шалгана."""

    def __init__(self, msg, vid=None):
        super().__init__(msg)
        self.vid = vid


def publish_facebook(p, tk):
    import requests
    page = tk['page']
    if is_image(p):
        r = graph('POST', f'{page}/photos', tk, url=PUBLIC_MEDIA + media_path(p['cover'])[len('/media'):],
                  caption=channel_caption(p['game'], p['caption'], 'facebook'))
        pid = r.get('post_id') or r['id']
        url = ''
        try:
            url = graph('GET', pid, tk, fields='permalink_url').get('permalink_url', '')
        except Exception:
            pass
        return {'id': r['id'], 'post': pid, 'url': url}
    st = graph('POST', f'{page}/video_reels', tk, upload_phase='start')
    vid = st['video_id']
    try:
        r = requests.post(st.get('upload_url') or f'https://rupload.facebook.com/video-upload/{GRAPH_VER}/{vid}',
                          headers={'Authorization': f"OAuth {tk['token']}", 'file_url': PUBLIC_MEDIA + p['video'][len('/media'):]},
                          timeout=180)
        if r.status_code >= 400:
            raise RuntimeError(f'Facebook upload {r.status_code}: {r.text[:200]}')
        graph('POST', f'{page}/video_reels', tk, upload_phase='finish', video_id=vid, video_state='PUBLISHED',
              description=channel_caption(p['game'], p['caption'], 'facebook'))
    except Exception as e:
        raise PublishError(str(e), vid) from e
    url = ''
    for _ in range(6):
        try:
            url = graph('GET', vid, tk, fields='permalink_url').get('permalink_url', '')
        except Exception:
            url = ''
        if url:
            break
        time.sleep(10)
    if url and url.startswith('/'):
        url = 'https://www.facebook.com' + url
    return {'id': vid, 'url': url}


def publish_instagram(p, tk):
    ig = tk['ig']
    if is_image(p):
        cid = graph('POST', f'{ig}/media', tk, image_url=PUBLIC_MEDIA + media_path(p['cover'])[len('/media'):],
                    caption=channel_caption(p['game'], p['caption'], 'instagram'))['id']
        for _ in range(12):
            s = graph('GET', cid, tk, fields='status_code').get('status_code')
            if s in ('FINISHED', None):
                break
            if s in ('ERROR', 'EXPIRED'):
                raise RuntimeError(f'Instagram боловсруулалт: {s}')
            time.sleep(5)
        mid = graph('POST', f'{ig}/media_publish', tk, creation_id=cid)['id']
        return {'id': mid, 'url': graph('GET', mid, tk, fields='permalink').get('permalink', '')}
    c = graph('POST', f'{ig}/media', tk, media_type='REELS', share_to_feed='true',
              video_url=PUBLIC_MEDIA + p['video'][len('/media'):],
              cover_url=PUBLIC_MEDIA + (p['cover'] or '')[len('/media'):] if p.get('cover') else None,
              caption=channel_caption(p['game'], p['caption'], 'instagram'))
    cid = c['id']
    for _ in range(40):
        s = graph('GET', cid, tk, fields='status_code').get('status_code')
        if s == 'FINISHED':
            break
        if s in ('ERROR', 'EXPIRED'):
            raise RuntimeError(f'Instagram боловсруулалт: {s}')
        time.sleep(10)
    else:
        raise RuntimeError('Instagram боловсруулалт удаан')
    m = graph('POST', f'{ig}/media_publish', tk, creation_id=cid)
    mid = m['id']
    url = graph('GET', mid, tk, fields='permalink').get('permalink', '')
    return {'id': mid, 'url': url}


_YT_ACCESS = {}


def yt_access(tk):
    """Refresh token-оос 1 цагийн access token (процесс дотор нэг удаа)."""
    import requests
    c = _YT_ACCESS.get(tk['yt_refresh'])  # суваг бүр өөрийн refresh token, токен нь тусдаа
    if c and c['exp'] > time.time() + 60:
        return c['tok']
    r = requests.post('https://oauth2.googleapis.com/token', data={
        'client_id': tk['yt_id'], 'client_secret': tk['yt_secret'],
        'refresh_token': tk['yt_refresh'], 'grant_type': 'refresh_token'}, timeout=30)
    js = r.json() if r.content else {}
    if r.status_code >= 400 or 'access_token' not in js:
        raise RuntimeError(f"YouTube токен {r.status_code}: {js.get('error_description') or js.get('error') or r.text[:150]}")
    _YT_ACCESS[tk['yt_refresh']] = {'tok': js['access_token'], 'exp': time.time() + int(js.get('expires_in', 3600))}
    return js['access_token']


def yt_api(method, path, tk, **kw):
    import requests
    r = requests.request(method, 'https://www.googleapis.com/' + path,
                         headers={'Authorization': 'Bearer ' + yt_access(tk), **kw.pop('headers', {})}, timeout=120, **kw)
    if r.status_code >= 400:
        try:
            msg = r.json()['error']['message']
        except Exception:
            msg = r.text[:200]
        raise RuntimeError(f'YouTube {r.status_code}: {msg}')
    return r


def yt_title(hook, game, brand=None, lang='mn'):
    """Shorts-ийн гарчиг: дэгээ бичвэр + брэнд (100 тэмдэгт хүртэл). brand = бичлэг дээрх брэнд (meta.brand; Meowfess-д тавьсан
    Twofess-ийн зөвлөмж г.м.). Англи гарчигт асуултын тэмдэг үлдэнэ."""
    name = brand or {'meowfess': 'Meowfess', 'twofess': 'Twofess'}.get(game, 'Kittera')
    t = clean_text(hook, 80)
    t = t.rstrip('.!') if lang == 'en' else t.rstrip('.!?')
    return f'{t} · {name} #shorts'[:100]


def publish_youtube(p, tk):
    """YouTube Shorts: босоо, 3 минутаас богино видео өөрөө Shorts болно. Нийтэд нээлттэй, хүүхдэд зориулаагүй.
    Категори 24 = Entertainment (өмнө 20 = Gaming байсан нь хосын бичлэгийг буруу үзэгчид рүү чиглүүлж байв, 2026-12-18)."""
    pm = p.get('meta') or {}
    lang = pm.get('lang') or 'mn'  # англи бичлэг (meta.lang = 'en') монгол гэж бүртгэгдэхгүй
    meta = {
        'snippet': {'title': yt_title(p['hook'], p['game'], pm.get('brand'), lang),
                    'description': channel_caption(p['game'], p['caption'], 'youtube')[:4900],
                    'categoryId': '24', 'defaultLanguage': lang, 'defaultAudioLanguage': lang},
        # AI-аар хийсэн бичлэгт (бэлэн бичлэг, Dreamina) YouTube-ийн «altered or synthetic» тэмдгийг үнэнээр тавина (2026-12-18).
        'status': {'privacyStatus': 'public', 'selfDeclaredMadeForKids': False,
                   'containsSyntheticMedia': p.get('card_kind') == 'upload' or bool(pm.get('ai'))},
    }
    data = open(media_path(p['video']), 'rb').read()  # /media/reels/<id>.mp4 (контейнерт ижил замаар)
    start = yt_api('POST', 'upload/youtube/v3/videos?uploadType=resumable&part=snippet,status', tk,
                   headers={'Content-Type': 'application/json; charset=UTF-8', 'X-Upload-Content-Type': 'video/mp4',
                            'X-Upload-Content-Length': str(len(data))}, data=json.dumps(meta))
    up = yt_api('PUT', start.headers['Location'].split('https://www.googleapis.com/', 1)[1], tk,
                headers={'Content-Type': 'video/mp4'}, data=data).json()
    vid = up['id']
    return {'id': vid, 'url': f'https://youtube.com/shorts/{vid}'}


PUBLISHERS = {'facebook': publish_facebook, 'instagram': publish_instagram, 'youtube': publish_youtube}


COPY_ERR = 'Бичвэрт алдаа, автоматаар нийтлэгдэхгүй (засаад эсвэл өөрөө баталвал гарна): '


def post_channels(enabled, p, ready):
    """Пост аль сувагт гарах: идэвхтэй + холбогдсон суваг, зураг бол зөвхөн IMG_CHANNELS, meta.channels заасан бол зөвхөн тэдгээр
    (жишээ: Meowfess-д YouTube байхгүй тул Kittera-гийн YouTube руу явуулахгүй)."""
    only = (p.get('meta') or {}).get('channels')
    return [c for c in enabled if ready(c) and (c in IMG_CHANNELS or not is_image(p)) and (not only or c in only)]


UPLOADS = MEDIA + '/uploads'

# Кадрын хугацаа (2026-12-25, CEO «дундаасаа гацаатай юм шиг»): Dreamina-гийн mp4 = 24 кадр/с, гэхдээ кадрууд 50, 33 мс-ээр ээлжилдэг
# (60 Гц-ийн тор). Кадр давхардаагүй ч Facebook, Instagram хөрвүүлэхдээ дунд хэсэгт нь кадр давхардуулж байв. Тиймээс жигд болгож явуулна.
FPS_STD = (24, 25, 30, 50, 60, 24000 / 1001, 30000 / 1001, 60000 / 1001)
FPS_ARG = {24000 / 1001: '24000/1001', 30000 / 1001: '30000/1001', 60000 / 1001: '60000/1001'}
FRAME_TOL = 0.003  # секунд; үүнээс бага зөрүү = цагийн нэгжийн бутархай (жишээ 1/1000), жигд гэж үзнэ


def frame_times(path):
    """Дүрсний кадр бүрийн цаг (секунд, эрэмбэлсэн). Кадрыг задлахгүй тул хурдан."""
    out = subprocess.run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'packet=pts_time', '-of', 'csv=p=0', path],
                         check=True, capture_output=True, text=True, timeout=120).stdout
    ts = []
    for x in out.split():
        try:
            ts.append(float(x.strip(',')))
        except ValueError:  # N/A
            pass
    return sorted(ts)


def even_plan(ts):
    """Кадрын цагуудаас: None = аль хэдийн жигд | ('retime', fps) = кадр бүрийг үлдээж тэгш зайтай тавина |
    ('fps', fps) = жинхэнэ хувьсах хурдтай (утасны бичлэг, алгассан кадр): тогтмол хурд руу хөрвүүлнэ, дуутай зөрөхгүй."""
    if len(ts) < 3:
        return None
    gaps = [b - a for a, b in zip(ts, ts[1:])]
    if max(gaps) - min(gaps) <= FRAME_TOL:
        return None

    def off(f):  # тэгш зайтай тавихад кадр анхны цагаасаа хамгийн ихдээ хэдэн секунд хөдлөх вэ
        return max(abs(t - ts[0] - i / f) for i, t in enumerate(ts))

    fps = min(FPS_STD, key=lambda f: round(off(f), 2))  # ойролцоо бол бүхэл тоо (жагсаалтын эхнийх)
    if off(fps) <= 0.06 and max(gaps) < 1.6 / fps:
        return 'retime', fps
    mid = sorted(gaps)[len(gaps) // 2]
    norm = [g for g in gaps if 0 < g <= 1.6 * mid] or [1 / 30]
    rate = len(norm) / sum(norm)
    while rate < 23:  # 12, 15 кадр/с: үржүүлбэл кадр жигд давтагдана
        rate *= 2
    return 'fps', min(FPS_STD, key=lambda f: round(abs(f - rate), 1))


def media_secs(path):
    """(дүрсний урт, дууны урт эсвэл None) секундээр."""
    out = subprocess.run(['ffprobe', '-v', 'error', '-show_entries', 'stream=codec_type,duration', '-of', 'json', path],
                         check=True, capture_output=True, text=True, timeout=120).stdout
    d = {}
    for x in json.loads(out).get('streams') or []:
        d.setdefault(x.get('codec_type'), float(x.get('duration') or 0))
    return d.get('video', 0), d.get('audio')


def encode_video(src, out, plan=None, trim=None, crf=21, timeout=900):
    """H.264 + AAC mp4, өргөн 1080 хүртэл. plan = even_plan-ы хариу, trim = секунд."""
    vf, rate = "scale='min(1080,iw)':-2", []
    if plan:
        how, fps = plan
        arg = FPS_ARG.get(fps, str(fps))
        # STARTPTS: дүрс дуунаас хожуу эхэлдэг файлд зөрүү нь хэвээр үлдэнэ
        vf = (f'settb=AVTB,setpts=STARTPTS+N/({arg})/TB,' if how == 'retime' else f'fps={arg},') + vf
        rate = ['-r', arg]
    cut = ['-t', str(float(trim))] if trim else []
    subprocess.run(['ffmpeg', '-v', 'error', '-y', '-i', src, *cut, '-c:v', 'libx264', '-preset', 'veryfast', '-crf', str(crf),
                    '-pix_fmt', 'yuv420p', '-vf', vf, *rate, '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart', out],
                   check=True, timeout=timeout)


def even_check(src_ts, src_secs, out, plan):
    """Жигдрүүлсэн файл бүрэн эсэх. Буруу бол алдаа шиднэ (эх файл хэвээр ашиглагдана)."""
    ts = frame_times(out)
    if len(ts) < 3 or even_plan(ts):
        raise RuntimeError('жигд болсонгүй')
    late = max(0, src_ts[0])  # дүрс дуунаас хожуу эхэлдэг бол эхний кадраар нөхөгдөнө
    if plan[0] == 'retime' and not 0 <= len(ts) - len(src_ts) <= math.ceil(late * plan[1]):
        raise RuntimeError(f'кадрын тоо зөрсөн: {len(src_ts)} → {len(ts)}')
    (v0, a0), (v1, a1) = src_secs, media_secs(out)
    if abs(v1 - v0 - late) > 0.2 or (a0 is None) != (a1 is None) or (a0 and abs(a1 - a0) > 0.2):
        raise RuntimeError(f'урт зөрсөн: дүрс {v0} → {v1}, дуу {a0} → {a1}')


def even_file(src):
    """Жигд бол None. Үгүй бол <нэр>-cfr.mp4 үүсгэж, шалгаад, замыг нь буцаана. Эх файлыг хөндөхгүй."""
    ts = frame_times(src)
    plan = even_plan(ts)
    if not plan:
        return None
    out = os.path.splitext(src)[0] + '-cfr.mp4'
    tmp = f'{out[:-4]}.{os.getpid()}.tmp.mp4'
    try:
        encode_video(src, tmp, plan, crf=18, timeout=300)  # дахин шахаж буй тул чанарыг өндөр барина
        even_check(ts, media_secs(src), tmp, plan)
        os.replace(tmp, out)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return out


def even_post(con, p):
    """Нийтлэхийн яг өмнө: кадрын хугацаа жигд биш видеог НЭГ удаа жигдрүүлж, постын video-г шинэ файл руу заана.
    Юу ч унасан пост зогсохгүй: эх файлаараа гарна. meta.cfr: 'try' (эхэлсэн), 'ok', эсвэл 'fail: …'; байвал дахин оролдохгүй."""
    try:
        path = media_path(p.get('video'))
        if is_image(p) or not path or (p.get('meta') or {}).get('cfr') or not even_plan(frame_times(path)):
            return
        # Тэмдгийг ЭХЭЛЖ тавина: процесс дундаа үхвэл дараагийн удаа шууд эхээрээ гарна, зэрэг ажилласан хоёр publish хоёулаа хөрвүүлэхгүй.
        if not con.execute("update mkt_posts set meta = coalesce(meta, '{}'::jsonb) || '{\"cfr\": \"try\"}'::jsonb "
                           "where id = %s and coalesce(meta->>'cfr', '') = '' returning id", (p['id'],)).fetchone():
            return
        try:
            out, note = even_file(path), 'ok'
        except Exception as e:
            out, note = None, ('fail: ' + str(e))[:200]
        url = f'{out}?v={int(time.time())}' if out else p['video']
        con.execute('update mkt_posts set video = %s, meta = meta || %s::jsonb where id = %s and video = %s',
                    (url, json.dumps({'cfr': note}), p['id'], p['video']))
        p['video'] = url
        log('кадр жигдрүүлэв' if out else 'кадр жигдрүүлж чадсангүй, эхээр нь гарна', p['id'], note)
    except Exception as e:
        log('кадр шалгаж чадсангүй, эхээр нь гарна', p.get('id'), e)


def materialize_uploads(con):
    """Удирдлагаас утаснаас оруулсан видео (2026-12-15, CEO «хянаад батлаад хуваарьт оруулах»).
    Хэсгүүд DB-д (mkt_upload_chunks) ирнэ → /media/uploads/<id>.mp4 болгон H.264 руу хөрвүүлж, нүүр зураг гаргана.
    Дуустал пост video = null тул нийтлэгдэхгүй. Хэсгүүдийг дараа нь устгана.
    2026-12-18: эсвэл source_url-аас (Dreamina холбоос) татна; meta.trim байвал тэр секундээр таслана."""
    import requests
    rows = con.execute("select p.id, (p.meta->>'upload_id')::bigint uid, p.meta->>'trim' trim, u.source_url from mkt_posts p "
                       "left join mkt_uploads u on u.id = (p.meta->>'upload_id')::bigint "
                       "where p.meta->>'upload_pending' = 'true' order by p.id limit 6").fetchall()
    for r in rows:
        os.makedirs(UPLOADS, exist_ok=True)
        raw, out, cov = f"{UPLOADS}/{r['id']}.src", f"{UPLOADS}/{r['id']}.mp4", f"{UPLOADS}/{r['id']}.jpg"
        try:
            with open(raw, 'wb') as f:
                if r['source_url']:
                    # Холбоосоор оруулсан (mkt_admin_upload_url, зөвхөн *.capcut.com): видеог татна, 300 MB хүртэл.
                    with requests.get(r['source_url'], stream=True, timeout=120,
                                      headers={'User-Agent': 'Mozilla/5.0'}) as resp:
                        resp.raise_for_status()
                        got = 0
                        for part in resp.iter_content(1 << 20):
                            got += len(part)
                            if got > 300 * 1024 * 1024:
                                raise ValueError('300 MB-аас том')
                            f.write(part)
                for c in con.execute('select data from mkt_upload_chunks where upload_id = %s order by seq', (r['uid'],)):
                    f.write(c['data'])
            try:
                plan = even_plan(frame_times(raw))  # жигд биш кадрын хугацаа → тогтмол хурд (2026-12-25)
            except Exception as e:
                plan = None
                log('кадрын хугацаа уншигдсангүй', r['id'], e)
            encode_video(raw, out, plan, r['trim'])
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-ss', '1', '-i', out, '-frames:v', '1', cov], check=True, timeout=120)
            v = int(time.time())
            con.execute("update mkt_posts set video = %s, cover = %s, error = null, meta = meta - 'upload_pending' where id = %s",
                        (f"/media/uploads/{r['id']}.mp4?v={v}", f"/media/uploads/{r['id']}.jpg?v={v}", r['id']))
            con.execute('delete from mkt_upload_chunks where upload_id = %s', (r['uid'],))
            log('оруулсан видео бэлэн', r['id'])
        except Exception as e:
            con.execute("update mkt_posts set error = %s, meta = meta - 'upload_pending' where id = %s",
                        (('Видеог хөрвүүлж чадсангүй: ' + str(e))[:400], r['id']))
            log('оруулсан видео алдаа', r['id'], e)
        finally:
            if os.path.exists(raw):
                os.remove(raw)


FB_RETRY_TRIES = 3  # анхны оролдлого орно


def fb_reel_match(items, desc, since):
    """Хуудасны reel-үүдээс ижил бичвэртэй, товлосон цагаас (10 минутын өмнөөс) хойш үүссэнийг олно."""
    want = (desc or '').strip()
    for v in items or []:
        try:
            made = dt.datetime.fromisoformat((v.get('created_time') or '').replace('+0000', '+00:00'))
        except ValueError:
            continue
        if (v.get('description') or '').strip() == want and made >= since - dt.timedelta(minutes=10):
            return v
    return None


def fb_find_reel(p, tk, vid=None):
    """Facebook алдаа буцаасан ч reel үүссэн эсэх (2026-12-18: «First snow with you» FB 500, IG, YouTube гарсан).
    Буцаах: {'id', 'url'} олдсон | 'wait' боловсруулж байна | None алга (дахин нийтэлж болно). Шалгаж чадахгүй бол алдаа шиднэ."""
    if vid:
        js = graph('GET', vid, tk, fields='status,permalink_url')
        stt = js.get('status') or {}
        pub = (stt.get('publishing_phase') or {}).get('status')
        if stt.get('video_status') == 'ready' and pub == 'complete':
            url = js.get('permalink_url') or ''
            return {'id': vid, 'url': ('https://www.facebook.com' + url) if url.startswith('/') else url}
        if stt.get('video_status') == 'processing':
            return 'wait'
    js = graph('GET', f"{tk['page']}/video_reels", tk, fields='id,description,permalink_url,created_time', limit=25)
    v = fb_reel_match(js.get('data'), channel_caption(p['game'], p['caption'], 'facebook'), p['scheduled_at'])
    if v:
        url = v.get('permalink_url') or ''
        return {'id': v['id'], 'url': ('https://www.facebook.com' + url) if url.startswith('/') else url}
    return None


def retry_facebook(con, paused):
    """Facebook-д унасан постыг дахин оролдоно (10 минут тутам, товлосон цагаас 3 цагийн дотор, нийт 3 оролдлого).
    Эхлээд reel аль хэдийн үүссэн эсэхийг шалгана: давхар пост гаргахгүй. Шалгаж чадаагүй бол дахин нийтлэхгүй, дараа нь оролдоно."""
    rows = con.execute("select * from mkt_posts where status in ('published', 'failed') and channels ? 'facebook' "
                       "and channels->'facebook' ? 'err' and not channels->'facebook' ? 'id' "
                       "and scheduled_at > now() - interval '3 hours' order by scheduled_at").fetchall()
    for p in rows:
        if is_image(p) or (paused and (p.get('meta') or {}).get('while_paused') != 'true'):
            continue
        res = dict(p['channels'] or {})
        fb = res.get('facebook') or {}
        tries = int(fb.get('tries') or 1)
        if tries >= FB_RETRY_TRIES:
            continue
        tk = fb_tokens(p['game'])
        if not channel_ready('facebook', tk):
            continue
        try:
            got = fb_find_reel(p, tk, fb.get('vid'))
        except Exception as e:
            log('facebook шалгаж чадсангүй', p['id'], e)
            continue
        if got == 'wait':
            continue
        if got:
            res['facebook'] = {**got, 'at': dt.datetime.now(dt.timezone.utc).isoformat(), 'found': True}
            log('facebook-д аль хэдийн гарсан байв', p['id'], got.get('url', ''))
        else:
            try:
                res['facebook'] = publish_facebook(p, tk)
                res['facebook']['at'] = dt.datetime.now(dt.timezone.utc).isoformat()
                log('facebook дахин нийтлэв', p['id'], res['facebook'].get('url', ''))
            except Exception as e:
                res['facebook'] = {'err': str(e)[:300], 'tries': tries + 1, **({'vid': e.vid} if getattr(e, 'vid', None) else {})}
                log('facebook дахин нийтлэгдсэнгүй', p['id'], e)
        ok = any((v or {}).get('id') for v in res.values())
        con.execute('update mkt_posts set status = %s, channels = %s, published_at = case when %s then coalesce(published_at, now()) end, '
                    'error = %s where id = %s',
                    ('published' if ok else 'failed', json.dumps(res), ok,
                     None if ok else '; '.join(f"{k}: {v.get('err')}" for k, v in res.items() if v.get('err'))[:400], p['id']))


def cmd_publish():
    con = db()
    materialize_uploads(con)
    st = con.execute('select * from mkt_settings where id = 1').fetchone()
    tk0 = fb_tokens()
    ready = {c: channel_ready(c, tk0) for c in CHANNELS}
    if ready != {k: st['ready'].get(k) for k in ready}:
        con.execute('update mkt_settings set ready = %s where id = 1', (json.dumps(ready),))
    # Бичвэрийн шалгалт (copy_problems): ноорогт алдаа байвал удирдлагад улаанаар харагдана, засагдмагц арилна.
    for d in con.execute("select id, hook, caption, error from mkt_posts where status = 'draft'").fetchall():
        why = copy_problems(d['hook'], d['caption'])
        msg = (COPY_ERR + '; '.join(why))[:400] if why else None
        if msg != d['error'] and (msg or (d['error'] or '').startswith(COPY_ERR)):
            con.execute('update mkt_posts set error = %s where id = %s', (msg, d['id']))
    # Түр зогссон (paused) үед ч CEO чатаар баталсан багц (status 'approved' + meta.while_paused) товлосон цагтаа гарна
    # (2026-12-13: Meowfess-д англи зөвлөмжийн 30 бичлэг, өдөрт 3). Ноорог, нөхөлт, бусад пост зогссон хэвээр.
    paused = bool(st['paused'])
    if not any(channel_ready(c, fb_tokens(g)) for g in [None, *GAME_URL] for c in st['channels']):
        return  # Суваг холбогдоогүй: ноорог үүссээр, нийтлэх юм алга.
    now = dt.datetime.now(dt.timezone.utc)
    auto = not paused and st['auto_from'] is not None and now >= st['auto_from']
    due = con.execute("select * from mkt_posts where status in ('draft','approved') and (video is not null or meta->>'kind' = 'image') "
                      "and scheduled_at <= now() and scheduled_at > now() - interval '3 hours' "
                      "and coalesce(meta->>'hold', '') = '' "  # 2026-12-18: зөвхөн Twofess, бусдыг hold-оор зогсоосон
                      "and (not %s or (status = 'approved' and meta->>'while_paused' = 'true')) order by scheduled_at",
                      (paused,)).fetchall()
    for p in due:
        if p['status'] == 'draft':
            if not auto or p['card_kind'] in ('tipvid', 'upload'):  # CEO-гийн оруулсан видео зөвхөн батлагдаж гарна
            # зөвлөмжийн бичлэгийг CEO өөрөө аятай нь гараар нийтэлнэ (2026-12-11)
                continue
            if copy_problems(p['hook'], p['caption']):  # хүн шалгаагүй ноорог алдаатай бол нийтлэхгүй (өөрөө баталбал гарна)
                log('бичвэрт алдаа, автоматаар нийтлэхгүй', p['id'])
                continue
            con.execute("update mkt_posts set status = 'approved', decided_at = now(), decided_by = 'auto' "
                        "where id = %s and status = 'draft'", (p['id'],))
        even_post(con, p)  # 'publishing' болгохоос ӨМНӨ: дундаа тасарвал пост гацахгүй, дараагийн ажиллагаанд гарна
        got = con.execute("update mkt_posts set status = 'publishing' where id = %s and status = 'approved' returning id",
                          (p['id'],)).fetchone()
        if not got:
            continue
        tk = fb_tokens(p['game'])  # тоглоомын өөрийн суваг, байхгүй бол Kittera-гийнх
        chans = post_channels(st['channels'], p, lambda c: channel_ready(c, tk))
        res, ok = dict(p['channels'] or {}), 0
        for ch in chans:
            if (res.get(ch) or {}).get('id'):
                ok += 1
                continue
            try:
                res[ch] = PUBLISHERS[ch](p, tk)
                res[ch]['at'] = dt.datetime.now(dt.timezone.utc).isoformat()
                ok += 1
                log('нийтлэв', p['id'], ch, res[ch].get('url', ''))
            except Exception as e:
                res[ch] = {'err': str(e)[:300], 'tries': 1, **({'vid': e.vid} if getattr(e, 'vid', None) else {})}
                log('нийтлэгдсэнгүй', p['id'], ch, e)
        con.execute('update mkt_posts set status = %s, channels = %s, published_at = case when %s then now() else null end, '
                    'error = %s where id = %s',
                    ('published' if ok else 'failed', json.dumps(res), bool(ok),
                     None if ok else '; '.join(f"{k}: {v.get('err')}" for k, v in res.items() if v.get('err'))[:400], p['id']))
    if 'facebook' in st['channels']:
        retry_facebook(con, paused)


# ─────────────────────────── pull ───────────────────────────

FB_METRICS = ['blue_reels_play_count', 'post_impressions_unique', 'post_video_avg_time_watched']
IG_METRICS = ['views', 'reach', 'likes', 'comments', 'shares', 'saved', 'ig_reels_avg_watch_time']


def insight_values(js):
    out = {}
    for d in js.get('data', []):
        vals = d.get('values') or [{}]
        v = vals[-1].get('value') if vals else d.get('total_value', {}).get('value')
        if v is None and 'total_value' in d:
            v = d['total_value'].get('value')
        if isinstance(v, (int, float)):
            out[d.get('name')] = v
    return out


def pull_facebook(con, p, vid, tk):
    m = {}
    for name in FB_METRICS:  # нэг бүрчлэн: Meta нэрийг сольдог, нэг нь унахад бусад нь ирнэ
        try:
            m.update(insight_values(graph('GET', f'{vid}/video_insights', tk, metric=name)))
        except Exception:
            pass
    info = {}
    try:
        info = graph('GET', vid, tk, fields='likes.summary(true).limit(0),comments.summary(true).limit(0)')
    except Exception:
        pass
    row = dict(views=m.get('blue_reels_play_count'), reach=m.get('post_impressions_unique'),
               likes=((info.get('likes') or {}).get('summary') or {}).get('total_count'),
               comments=((info.get('comments') or {}).get('summary') or {}).get('total_count'),
               shares=None, saves=None,
               avg_watch_s=(m['post_video_avg_time_watched'] / 1000.0) if m.get('post_video_avg_time_watched') else None)
    save_metrics(con, p['id'], 'facebook', row)
    try:
        cs = graph('GET', f'{vid}/comments', tk, fields='id,message,created_time', limit=100).get('data', [])
        for c in cs:
            if c.get('message'):
                con.execute('insert into mkt_comments (id, post_id, channel, created_at, text) values (%s,%s,%s,%s,%s) '
                            'on conflict (id) do nothing', ('facebook:' + c['id'], p['id'], 'facebook',
                                                            c.get('created_time'), c['message'][:2000]))
    except Exception:
        pass


def pull_instagram(con, p, mid, tk):
    m = {}
    for name in IG_METRICS:
        try:
            m.update(insight_values(graph('GET', f'{mid}/insights', tk, metric=name)))
        except Exception:
            pass
    row = dict(views=m.get('views'), reach=m.get('reach'), likes=m.get('likes'), comments=m.get('comments'),
               shares=m.get('shares'), saves=m.get('saved'),
               avg_watch_s=(m['ig_reels_avg_watch_time'] / 1000.0) if m.get('ig_reels_avg_watch_time') else None)
    save_metrics(con, p['id'], 'instagram', row)
    try:
        cs = graph('GET', f'{mid}/comments', tk, fields='id,text,timestamp', limit=100).get('data', [])
        for c in cs:
            if c.get('text'):
                con.execute('insert into mkt_comments (id, post_id, channel, created_at, text) values (%s,%s,%s,%s,%s) '
                            'on conflict (id) do nothing', ('instagram:' + c['id'], p['id'], 'instagram',
                                                            c.get('timestamp'), c['text'][:2000]))
    except Exception:
        pass


def yt_status(item):
    """YouTube видеоны төлөв нэг үгээр: ok, missing (устсан/олдохгүй), private, unlisted, rejected:<шалтгаан>, kids, age, region:<улс>,
    failed:<шалтгаан>, эсвэл бусад uploadStatus (uploaded = боловсруулж байна)."""
    if not item or not item.get('id'):
        return 'missing'
    s = item.get('status') or {}
    up = s.get('uploadStatus') or ''
    if up == 'rejected':
        return 'rejected:' + (s.get('rejectionReason') or '?')
    if up == 'failed':
        return 'failed:' + (s.get('failureReason') or '?')
    if up and up != 'processed':
        return up
    if s.get('privacyStatus') and s['privacyStatus'] != 'public':
        return s['privacyStatus']
    # 2026-12-20: хүүхдийн, насны хязгаартай, бүс нутгаар хаагдсан бичлэг Shorts-ийн урсгалд бараг гардаггүй.
    cd = item.get('contentDetails') or {}
    if s.get('madeForKids'):
        return 'kids'
    if (cd.get('contentRating') or {}).get('ytRating') == 'ytAgeRestricted':
        return 'age'
    if (cd.get('regionRestriction') or {}).get('blocked'):
        return 'region:' + ','.join(cd['regionRestriction']['blocked'][:5])
    return 'ok'


def pull_youtube(con, p, vid, tk):
    js = yt_api('GET', 'youtube/v3/videos', tk, params={'part': 'statistics,status,contentDetails', 'id': vid}).json()
    item = (js.get('items') or [{}])[0]
    st = item.get('statistics') or {}
    # 2026-12-18: @twofessapp-ийн Shorts 0 үзэлттэй байсан тул YouTube-ийн төлвийг (устсан, хаагдсан, боловсруулалт, нууц)
    # постын channels.youtube.status-д хадгална. Нийтийн статистикт гарч, шалтгааныг серверт нэвтрэхгүйгээр харна.
    yst = yt_status(item)
    con.execute("update mkt_posts set channels = jsonb_set(channels, '{youtube,status}', to_jsonb(%s::text)) "
                "where id = %s and channels ? 'youtube' and coalesce(channels->'youtube'->>'status', '') is distinct from %s",
                (yst, p['id'], yst))
    num = lambda k: int(st[k]) if st.get(k) not in (None, '') else None
    save_metrics(con, p['id'], 'youtube', dict(views=num('viewCount'), reach=None, likes=num('likeCount'),
                                                comments=num('commentCount'), shares=None, saves=None, avg_watch_s=None))
    try:
        cs = yt_api('GET', 'youtube/v3/commentThreads', tk,
                    params={'part': 'snippet', 'videoId': vid, 'maxResults': 100, 'textFormat': 'plainText'}).json()
        for c in cs.get('items', []):
            s = ((c.get('snippet') or {}).get('topLevelComment') or {}).get('snippet') or {}
            if s.get('textOriginal'):
                con.execute('insert into mkt_comments (id, post_id, channel, created_at, text) values (%s,%s,%s,%s,%s) '
                            'on conflict (id) do nothing', ('youtube:' + c['id'], p['id'], 'youtube',
                                                            s.get('publishedAt'), s['textOriginal'][:2000]))
    except Exception:
        pass


def save_metrics(con, pid, ch, row):
    if all(v is None for v in row.values()):
        return
    day = dt.datetime.now(UB).date()
    con.execute('insert into mkt_metrics (post_id, channel, day, views, reach, likes, comments, shares, saves, avg_watch_s) '
                'values (%(p)s,%(c)s,%(d)s,%(views)s,%(reach)s,%(likes)s,%(comments)s,%(shares)s,%(saves)s,%(avg_watch_s)s) '
                'on conflict (post_id, channel, day) do update set views = excluded.views, reach = excluded.reach, '
                'likes = excluded.likes, comments = excluded.comments, shares = excluded.shares, saves = excluded.saves, '
                'avg_watch_s = excluded.avg_watch_s, fetched_at = now()',
                dict(row, p=pid, c=ch, d=day))


def pull_followers(con, tk, prefix='', only=CHANNELS):
    """Суваг бүрийн дагагчийн тоо, өдөрт нэг мөр (УБ-ийн өдөр). 7 хоногийн тайлан, удирдлагын «Сувгууд» өсөлтийг эндээс бодно."""
    day = dt.datetime.now(UB).date()
    got = {}
    try:
        if 'facebook' in only and channel_ready('facebook', tk):
            js = graph('GET', tk['page'], tk, fields='followers_count,fan_count')
            got['facebook'] = js.get('followers_count') or js.get('fan_count')
    except Exception as e:
        log('дагагч татаж чадсангүй', 'facebook', e)
    try:
        if 'instagram' in only and channel_ready('instagram', tk):
            got['instagram'] = graph('GET', tk['ig'], tk, fields='followers_count').get('followers_count')
    except Exception as e:
        log('дагагч татаж чадсангүй', 'instagram', e)
    try:
        if 'youtube' in only and channel_ready('youtube', tk):
            it = (yt_api('GET', 'youtube/v3/channels', tk, params={'part': 'statistics', 'mine': 'true'}).json().get('items') or [{}])[0]
            st = it.get('statistics') or {}
            got['youtube'] = None if st.get('hiddenSubscriberCount') else st.get('subscriberCount')
    except Exception as e:
        log('дагагч татаж чадсангүй', 'youtube', e)
    for ch, n in got.items():
        if n is None or str(n) == '':
            continue
        con.execute('insert into mkt_followers (day, channel, n) values (%s,%s,%s) '
                    'on conflict (day, channel) do update set n = excluded.n, at = now()', (day, prefix + ch, int(n)))


def followers_delta(rows, days=7):
    """rows = [(day, channel, n)]. Суваг бүрт: одоо, өсөлт (days хоногийн өмнөх/хамгийн эртний мөрөөс). Мөр нэг бол өсөлт None."""
    by = {}
    for d, ch, n in sorted(rows):
        by.setdefault(ch, []).append((d, n))
    out = {}
    for ch, xs in by.items():
        last_d, last_n = xs[-1]
        base = [x for x in xs if (last_d - x[0]).days >= days]
        ref = base[-1] if base else xs[0]
        out[ch] = (last_n, None if ref[0] == last_d else last_n - ref[1])
    return out



# Гадны пост (2026-12-17, CEO «шалгадаг систем аль хэдийн байх ёстой»): Twofess-ийн Instagram-д гараар оруулсан reel 67.5K
# үзэлт авсан ч самбар хараагүй, учир нь pull зөвхөн манай сервер нийтэлсэн постыг уншдаг байв. Одоо суваг бүрийн сүүлийн
# EXT_LIMIT постыг API-аас жагсааж, мэдэгдэхгүй байгааг нь mkt_posts-д (status published, meta.source external) нэмнэ.
# Дараа нь ердийн pull давталт хандалтыг нь mkt_metrics-д өдөр бүр хадгална (тэр нь өдөр тутмын агшин зураг).
EXT_LIMIT = 50
EXT_DAYS = 365  # гадны постын хандалтыг ийм хугацаанд шинэчилнэ


def ext_items(ch, js):
    """Платформын жагсаалтын JSON → [{'id','url','at','text'}]. Цэвэр функц (selftest)."""
    out = []
    for it in js.get('data') or js.get('items') or []:
        if ch == 'instagram':
            out.append(dict(id=it.get('id'), url=it.get('permalink'), at=it.get('timestamp'), text=it.get('caption') or ''))
        elif ch == 'facebook':
            u = it.get('permalink_url') or ''
            if u and not u.startswith('http'):
                u = 'https://www.facebook.com' + u
            out.append(dict(id=it.get('id'), url=u or None, at=it.get('created_time'),
                            text=it.get('description') or it.get('title') or ''))
        elif ch == 'youtube':
            sn = it.get('snippet') or {}
            vid = (it.get('contentDetails') or {}).get('videoId') or (sn.get('resourceId') or {}).get('videoId')
            out.append(dict(id=vid, url=f'https://youtube.com/shorts/{vid}' if vid else None,
                            at=(it.get('contentDetails') or {}).get('videoPublishedAt') or sn.get('publishedAt'),
                            text=sn.get('title') or ''))
    return [x for x in out if x['id'] and x['at']]


def ext_hook(text, n=120):
    """Самбарт харагдах нэр: тайлбарын эхний хоосон биш мөр."""
    for line in (text or '').splitlines():
        line = line.strip()
        if line:
            return line[:n]
    return '(тайлбаргүй)'


def list_external(ch, tk):
    if ch == 'instagram':
        return ext_items(ch, graph('GET', f"{tk['ig']}/media", tk, limit=EXT_LIMIT,
                                   fields='id,caption,permalink,timestamp,media_product_type'))
    if ch == 'facebook':  # Reels ба энгийн видео тусдаа жагсаалттай: хоёуланг нь, давхардлыг хасна
        seen, out = set(), []
        for edge in ('video_reels', 'videos'):
            try:
                js = graph('GET', f"{tk['page']}/{edge}", tk, limit=EXT_LIMIT,
                           fields='id,description,title,permalink_url,created_time')
            except Exception as e:
                log('гадны пост', 'facebook', edge, e)
                continue
            for x in ext_items(ch, js):
                if x['id'] not in seen:
                    seen.add(x['id'])
                    out.append(x)
        return out
    up = ((yt_api('GET', 'youtube/v3/channels', tk, params={'part': 'contentDetails', 'mine': 'true'}).json().get('items')
           or [{}])[0].get('contentDetails') or {}).get('relatedPlaylists', {}).get('uploads')
    if not up:
        return []
    return ext_items(ch, yt_api('GET', 'youtube/v3/playlistItems', tk, params={
        'part': 'snippet,contentDetails', 'playlistId': up, 'maxResults': EXT_LIMIT}).json())


def discover_external(con, acct, tk, only):
    """acct = 'kittera' эсвэл тоглоом (өөрийн суваг). Мэдэгдэхгүй постыг нэмнэ, шинээр нэмсэн тоог буцаана."""
    theme = acct + ':external'
    con.execute('insert into mkt_themes (key, game, label, active) values (%s,%s,%s,false) on conflict (key) do nothing',
                (theme, acct, (acct.capitalize()) + ' · Гараар оруулсан'))
    n = 0
    for ch in only:
        if not channel_ready(ch, tk):
            continue
        try:
            items = list_external(ch, tk)
        except Exception as e:
            log('гадны пост жагсааж чадсангүй', acct, ch, e)
            continue
        for it in items:
            if con.execute("select 1 from mkt_posts where channels->%s->>'id' = %s or meta->>'ext' = %s limit 1",
                           (ch, it['id'], ch + ':' + it['id'])).fetchone():
                continue
            hook = ext_hook(it['text'])
            con.execute("insert into mkt_posts (theme, game, card, card_kind, hook, caption, status, scheduled_at, decided_by, "
                        "published_at, channels, meta) values (%s,%s,'','external',%s,%s,'published',%s,'external',%s,%s,%s)",
                        (theme, acct, hook, it['text'][:4000] or hook, it['at'], it['at'],
                         json.dumps({ch: {'id': it['id'], 'url': it['url'], 'at': it['at']}}),
                         json.dumps({'source': 'external', 'ext': ch + ':' + it['id']})))
            n += 1
    return n


def cmd_pull():
    con = db()
    if not any(channel_ready(c, fb_tokens(g)) for g in [None, *GAME_URL] for c in CHANNELS):
        return
    pull_followers(con, fb_tokens())
    for g in GAME_URL:  # тоглоомын өөрийн суваг: mkt_followers.channel = 'twofess:facebook'
        gt = fb_tokens(g)
        if any(gt['own'].values()):
            pull_followers(con, gt, prefix=g + ':', only=[c for c in CHANNELS if gt['own'][c]])
    # Гадны пост: Kittera-гийн суваг + тоглоом бүрийн өөрийн суваг (өөрийнх биш бол Kittera-гийнхтай ижил данс).
    found = discover_external(con, 'kittera', fb_tokens(), CHANNELS)
    for g in GAME_URL:
        gt = fb_tokens(g)
        found += discover_external(con, g, gt, [c for c in CHANNELS if gt['own'][c]])
    if found:
        log('гадны пост олдов', found)
    pullers = {'facebook': pull_facebook, 'instagram': pull_instagram, 'youtube': pull_youtube}
    posts = con.execute("select * from mkt_posts where status = 'published' and (published_at > now() - interval '30 days' "
                        "or (meta->>'source' = 'external' and published_at > now() - %s * interval '1 day'))", (EXT_DAYS,)).fetchall()
    for p in posts:
        ch = p['channels'] or {}
        tk = fb_tokens(p['game'])
        for name, fn in pullers.items():
            if (ch.get(name) or {}).get('id') and channel_ready(name, tk):
                try:
                    fn(con, p, ch[name]['id'], tk)
                except Exception as e:
                    log('хандалт татаж чадсангүй', p['id'], name, e)
    log('хандалт татав', len(posts))


# ─────────────────────────── analyze ───────────────────────────

CLASSIFY_SYSTEM = """Монгол сошиал сэтгэгдлийг ангил. Ангилал: question (асуулт), praise (магтаал, таалагдсан),
complaint (гомдол, алдаа), idea (санаа, хүсэлт), spam (зар, хамаагүй холбоос), other (бусад, найзаа тэмдэглэсэн г.м.).
Оролтын дарааллаар, сэтгэгдэл бүрд нэг ангилал."""
CATS = {'question', 'praise', 'complaint', 'idea', 'spam', 'other'}
CLASSIFY_SCHEMA = {
    'type': 'object',
    'properties': {'cats': {'type': 'array', 'items': {'type': 'string', 'enum': sorted(CATS)}}},
    'required': ['cats'],
    'additionalProperties': False,
}


def classify_comments(con):
    rows = con.execute('select id, text from mkt_comments where category is null order by created_at limit 50').fetchall()
    if not rows:
        return 0
    try:
        cats = claude(HAIKU, CLASSIFY_SYSTEM,
                      '\n'.join(f'{i + 1}. {r["text"][:300]}' for i, r in enumerate(rows)), CLASSIFY_SCHEMA).get('cats', [])
    except Exception as e:
        log('сэтгэгдэл ангилагдсангүй:', e)
        return 0
    for r, c in zip(rows, cats if isinstance(cats, list) else []):
        c = c if c in CATS else 'other'
        con.execute('update mkt_comments set category = %s, analyzed_at = now() where id = %s', (c, r['id']))
    return len(rows)


def cmd_analyze():
    con = db()
    n = classify_comments(con)
    # Пост бүрийн сүүлийн хандалт (суваг бүрийн хамгийн сүүлийн өдөр), нийтэлснээс 24+ цаг өнгөрсөн.
    rows = con.execute("""
        select p.id as post_id, p.theme,
               coalesce(sum(m.views), 0) as views,
               coalesce(sum(coalesce(m.likes,0) + 2*coalesce(m.comments,0) + 3*coalesce(m.shares,0) + 2*coalesce(m.saves,0)), 0) as eng
          from mkt_posts p
          join lateral (select distinct on (channel) * from mkt_metrics where post_id = p.id order by channel, day desc) m on true
         where p.status = 'published' and p.published_at < now() - interval '24 hours'
           and p.published_at > now() - interval '60 days'
         group by p.id, p.theme""").fetchall()
    rows = [dict(r, views=float(r['views']), eng=float(r['eng'])) for r in rows]
    sc = post_scores(rows)
    by_theme = {}
    for r in rows:
        by_theme.setdefault(r['theme'], []).append(sc[r['post_id']])
    for th, (score, weight, nposts) in theme_weights(by_theme).items():
        con.execute('update mkt_themes set score = %s, weight = %s, updated_at = now() where key = %s', (score, weight, th))
    log('шинжилгээ: сэтгэгдэл', n, 'пост', len(rows), 'сэдэв', len(by_theme))
    weekly_report(con, rows, sc)


# Гараар vs автомат (2026-12-18, CEO «миний гараар оруулсан нь илүү, чиний оруулсан муу явна, юунд байна»):
# нийт үзэлтээр харьцуулбал хуучин пост давуутай, нэг вирал пост бүгдийг хазайлгана. Тиймээс суваг бүрт ИЖИЛ насан дахь
# үзэлтийг (нийтэлснээс хойших өдрийн эцсийн агшин зураг, УБ-ийн өдөр) хэлбэр тус бүрээр МЕДИАНААР харьцуулна.
FMT_NAMES = {'external': 'гараар', 'upload': 'бэлэн бичлэг (автомат)', 'tipvid': 'зөвлөмжийн бичлэг', 'image': 'зураг'}


def post_format(card_kind, meta=None):
    if (meta or {}).get('source') == 'external' or card_kind == 'external':
        return 'external'
    return card_kind if card_kind in FMT_NAMES else 'card'  # card = серверийн угсарсан асуултын бичлэг


def source_compare(posts, metrics, day_n=1):
    """Цэвэр функц (selftest). posts: [{id, game, card_kind, published_at, meta}], metrics: [{post_id, channel, day, views}].
    Буцаана: [{game, channel, fmt, n, med}] — нийтэлсний дараах day_n-дэх өдрийн эцсийн үзэлтийн медиан (тэр өдрийн агшин зураг
    байгаа постууд л тоологдоно, тиймээс шинэ ба хуучин пост шударга харьцуулагдана)."""
    by = {}
    for m in metrics:
        by[(m['post_id'], m['channel'])] = by.get((m['post_id'], m['channel']), {})
        by[(m['post_id'], m['channel'])][str(m['day'])] = m['views']
    groups = {}
    for p in posts:
        pub = p['published_at']
        if not hasattr(pub, 'astimezone'):
            continue
        target = str(pub.astimezone(UB).date() + dt.timedelta(days=day_n))
        fmt = post_format(p.get('card_kind'), p.get('meta'))
        for (pid, ch), ser in by.items():
            if pid != p['id'] or ser.get(target) is None:
                continue
            groups.setdefault((p['game'], ch, fmt), []).append(int(ser[target]))
    out = []
    for (g, ch, fmt), xs in sorted(groups.items()):
        xs = sorted(xs)
        k = len(xs)
        med = xs[k // 2] if k % 2 else (xs[k // 2 - 1] + xs[k // 2]) / 2
        out.append({'game': g, 'channel': ch, 'fmt': fmt, 'n': k, 'med': med})
    return out


def compare_lines(rows, min_n=2):
    """source_compare → тайлангийн мөр: тоглоом+суваг бүрт хэлбэрүүдийг медианаар эрэмбэлнэ (min_n-ээс цөөн пост хасагдана)."""
    by = {}
    for r in rows:
        if r['n'] >= min_n:
            by.setdefault((r['game'], r['channel']), []).append(r)
    lines = []
    for (g, ch), rs in sorted(by.items()):
        if len(rs) < 2:
            continue
        rs.sort(key=lambda r: -r['med'])
        lines.append(f"{g.capitalize()} {ch}: " + ', '.join(
            f"{FMT_NAMES.get(r['fmt'], 'асуултын бичлэг')} {int(r['med'])} ({r['n']})" for r in rs) + '.')
    return lines


def weekly_report(con, rows, sc):
    if not con.execute("select 1 from mkt_posts where status = 'published' limit 1").fetchone():
        return  # нийтэлсэн пост алга бол тайлан утгагүй
    last = con.execute('select created_at from mkt_reports order by id desc limit 1').fetchone()
    if last and last['created_at'] > dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=6, hours=20):
        return
    to = dt.datetime.now(UB).date()
    fr = to - dt.timedelta(days=7)
    week = con.execute("""
        select p.id, p.hook, p.theme,
               coalesce((select sum(views) from (select distinct on (channel) views from mkt_metrics
                          where post_id = p.id order by channel, day desc) z), 0) as views
          from mkt_posts p where p.status = 'published' and p.published_at >= %s order by views desc""",
                       (dt.datetime(fr.year, fr.month, fr.day, tzinfo=UB),)).fetchall()
    cats = {r['category']: r['n'] for r in con.execute(
        "select category, count(*) n from mkt_comments where created_at >= now() - interval '7 days' group by category").fetchall()}
    plays = {}
    try:
        for r in con.execute("""select src, count(*) n from helchih_plays where kind = 'start' and not is_test
                                 and created_at >= now() - interval '7 days' and src in ('facebook','instagram','tiktok')
                                 group by src""").fetchall():
            plays[r['src']] = r['n']
    except Exception:
        pass
    tfsrc = {}
    try:
        for r in con.execute("""select m.src, count(*) n from tf_members m join tf_couples c on c.id = m.couple_id
                                 where not c.is_test and m.created_at >= now() - interval '7 days' group by m.src""").fetchall():
            tfsrc[r['src'] or ''] = r['n']
    except Exception:
        pass
    fl = followers_delta([(r['day'], r['channel'], r['n']) for r in con.execute(
        "select day, channel, n from mkt_followers where day >= current_date - 40").fetchall()])
    themes = con.execute("select label, score, posts from mkt_themes where score is not null and key not like '%%:external' "
                         "order by score desc").fetchall()
    lines = [f'{len(week)} пост нийтлэгдэж, нийт {int(sum(float(w["views"]) for w in week))} удаа үзэгдсэн.']
    if week:
        lines.append(f'Хамгийн их үзэгдсэн: «{week[0]["hook"]}» ({int(float(week[0]["views"]))}).')
    if themes:
        lines.append(f'Хамгийн сайн сэдэв: {themes[0]["label"]}. Хамгийн сул: {themes[-1]["label"]}.')
    if plays:
        lines.append('Сошиалаас Meowfess тоглосон: ' + ', '.join(f'{k} {v}' for k, v in plays.items()) + '.')
    chn = {'facebook': 'Facebook', 'instagram': 'Instagram', 'youtube': 'YouTube', 'tiktok': 'TikTok', 'messenger': 'Messenger',
           'google': 'Google', 'kittera': 'kittera.com', 'direct': 'шууд', 'other': 'бусад', '': 'тодорхойгүй'}
    if fl:
        lines.append('Дагагч: ' + ', '.join(f"{chn.get(k, k)} {n}" + (f" ({d:+d})" if d else '') for k, (n, d) in sorted(fl.items())) + '.')
    if tfsrc:
        lines.append(f'Twofess-д {sum(tfsrc.values())} хүн бүртгүүлсэн: ' +
                     ', '.join(f'{chn.get(k, k)} {v}' for k, v in sorted(tfsrc.items(), key=lambda x: -x[1])) + '.')
    cmp_rows = source_compare(
        con.execute("select id, game, card_kind, published_at, meta from mkt_posts where status = 'published' "
                    "and published_at > now() - interval '28 days'").fetchall(),
        con.execute("select post_id, channel, day, views from mkt_metrics where day > current_date - 30").fetchall())
    cmp = compare_lines(cmp_rows)
    if cmp:
        lines.append('Дараагийн өдрийн үзэлт (медиан, постын тоо), 4 долоо хоног: ' + ' '.join(cmp))
    if cats:
        names = {'question': 'асуулт', 'praise': 'магтаал', 'complaint': 'гомдол', 'idea': 'санаа', 'spam': 'спам', 'other': 'бусад'}
        lines.append('Сэтгэгдэл: ' + ', '.join(f'{names.get(k, k or "ангилаагүй")} {v}' for k, v in cats.items()) + '.')
    con.execute('insert into mkt_reports (period_from, period_to, summary, data) values (%s,%s,%s,%s)',
                (fr, to, ' '.join(lines), json.dumps({'posts': len(week), 'plays': plays, 'comments': cats, 'twofess_src': tfsrc,
                                                          'followers': {k: {'n': n, 'd': d} for k, (n, d) in fl.items()},
                                                          'compare': cmp_rows}, default=str)))
    log('7 хоногийн тайлан')



# ─────────────────────────── export ───────────────────────────
# 2026-12-17 (CEO «Windsor хэрэггүй»): серверийн статистикийг эндээс уншиж шинжлэхийн тулд. Хост дээрх
# tools/kittera-stats-push.sh цаг тутам `mkt.py export`-ийг ажиллуулж, гаралтыг хаалттай kitterastudio/kittera-stats
# репод stats/latest.json болгон push хийнэ. Нийтэд ил: /media-д БИЧИХГҮЙ (api.kittera.com/media нээлттэй).
# Зөвхөн нийтэд аль хэдийн харагддаг тоо, постын дэгээ бичвэр, холбоос. Токен, сэтгэгдэл, хувийн мэдээлэл ОРОХГҮЙ.
# `monthly` (2026-12-19): сарын маркетингийн төлөвлөгөөг үүлэн Claude серверт нэвтрэхгүй бичихэд. Зөвхөн ТОО (сар, эх сурвалж,
# ангиллаар), сэдвийн оноо, 7 хоногийн тайлангийн дүгнэлт. Сэтгэгдлийн бичвэр, нэр, төхөөрөмж ОРОХГҮЙ. Асуулга бүр тусдаа:
# нэг нь унавал `{'error': …}` болж бусад нь хэвээр гарна.
# Гаралт тогтмол (цаг тамгагүй, эрэмбэлсэн) тул өгөгдөл өөрчлөгдөөгүй бол commit гарахгүй.

def export_doc(posts, metrics, followers):
    """Цэвэр функц (selftest). posts: mkt_posts мөр, metrics: mkt_metrics мөр, followers: mkt_followers мөр."""
    num = lambda v: None if v is None else (float(v) if isinstance(v, float) or hasattr(v, 'as_tuple') else v)
    by_post = {}
    for m in metrics:
        by_post.setdefault(m['post_id'], []).append(m)
    out_posts = []
    for p in posts:
        ms = sorted(by_post.get(p['id'], []), key=lambda m: (m['channel'], str(m['day'])))
        latest = {}
        for m in ms:
            latest[m['channel']] = m
        chans = {}
        for ch, info in sorted((p.get('channels') or {}).items()):
            m = latest.get(ch) or {}
            chans[ch] = {'url': (info or {}).get('url'), 'day': str(m['day']) if m.get('day') else None,
                         **{k: num(m.get(k)) for k in ('views', 'reach', 'likes', 'comments', 'shares', 'saves', 'avg_watch_s')}}
        out_posts.append({
            'id': p['id'], 'game': p['game'], 'hook': p['hook'], 'kind': p.get('card_kind'),
            'external': (p.get('meta') or {}).get('source') == 'external',
            'published_at': p['published_at'].isoformat() if hasattr(p['published_at'], 'isoformat') else p['published_at'],
            'views': sum(int(c['views'] or 0) for c in chans.values()), 'channels': chans})
    out_posts.sort(key=lambda x: (-x['views'], str(x['published_at']), x['id']))
    daily = [{'post_id': m['post_id'], 'channel': m['channel'], 'day': str(m['day']),
              **{k: num(m.get(k)) for k in ('views', 'reach', 'likes', 'comments', 'shares', 'saves')}}
             for m in sorted(metrics, key=lambda m: (str(m['day']), m['post_id'], m['channel']))]
    fol = [{'day': str(f['day']), 'channel': f['channel'], 'n': f['n']}
           for f in sorted(followers, key=lambda f: (str(f['day']), f['channel']))]
    last = max((str(m['day']) for m in metrics), default=None)
    return {'last_day': last, 'posts': out_posts, 'daily': daily, 'followers': fol}


UB_MONTH = "to_char({} at time zone 'Asia/Ulaanbaatar', 'YYYY-MM')"
MONTHLY_SQL = {
    'twofess_signups': f"select {UB_MONTH.format('m.created_at')} as month, coalesce(nullif(m.src, ''), 'unknown') as src, "
                       "count(*)::int as n from tf_members m join tf_couples c on c.id = m.couple_id "
                       "where not c.is_test and m.created_at > now() - interval '120 days' group by 1, 2",
    'twofess_couples': f"select {UB_MONTH.format('c.created_at')} as month, count(*)::int as created, "
                       "count(*) filter (where (select count(*) from tf_members m where m.couple_id = c.id) >= 2)::int as paired "
                       "from tf_couples c where not c.is_test and c.created_at > now() - interval '120 days' group by 1",
    'twofess_active': f"select {UB_MONTH.format('a.created_at')} as month, count(distinct a.couple_id)::int as couples, "
                      "count(*)::int as answers from tf_answers a join tf_couples c on c.id = a.couple_id "
                      "where not c.is_test and a.created_at > now() - interval '120 days' group by 1",
    'meowfess_plays': f"select {UB_MONTH.format('created_at')} as month, coalesce(nullif(src, ''), 'unknown') as src, "
                      "count(*)::int as n from helchih_plays where kind = 'start' and not is_test "
                      "and created_at > now() - interval '120 days' group by 1, 2",
    'comments': f"select {UB_MONTH.format('created_at')} as month, channel, coalesce(category, 'unsorted') as category, "
                "count(*)::int as n from mkt_comments where created_at > now() - interval '120 days' group by 1, 2, 3",
    'themes': 'select key, game, label, posts, score, weight, active from mkt_themes',
    'reports': 'select period_from, period_to, summary from mkt_reports order by id desc limit 8',
}


def export_monthly(res):
    """Цэвэр функц (selftest). res: {нэр: мөрийн жагсаалт эсвэл Exception}. Гаралт тогтмол эрэмбэтэй (commit давхардахгүй)."""
    def val(v):
        if v is None or isinstance(v, (bool, int, str)):
            return v
        if isinstance(v, float) or hasattr(v, 'as_tuple'):
            return round(float(v), 4)
        return str(v)
    out = {}
    for k in sorted(res):
        rows = res[k]
        if isinstance(rows, Exception):
            out[k] = {'error': str(rows).strip().splitlines()[0][:200] if str(rows).strip() else type(rows).__name__}
            continue
        clean = [{c: val(r[c]) for c in sorted(r)} for r in rows]
        out[k] = sorted(clean, key=lambda r: json.dumps(r, ensure_ascii=False, sort_keys=True))
    return out


def cmd_export():
    con = db()
    posts = con.execute("select id, game, hook, card_kind, published_at, channels, meta from mkt_posts "
                        "where status = 'published' and published_at > now() - interval '365 days'").fetchall()
    ids = [p['id'] for p in posts]
    metrics = con.execute("select post_id, channel, day, views, reach, likes, comments, shares, saves, avg_watch_s "
                          "from mkt_metrics where post_id = any(%s) and day > current_date - 90", (ids,)).fetchall()
    followers = con.execute('select day, channel, n from mkt_followers where day > current_date - 90').fetchall()
    res = {}
    for k, q in MONTHLY_SQL.items():
        try:
            res[k] = con.execute(q).fetchall()
        except Exception as e:          # autocommit: нэг асуулга унахад холболт хэвээр
            res[k] = e
    doc = export_doc(posts, metrics, followers)
    doc['monthly'] = export_monthly(res)
    sys.stdout.write(json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True) + '\n')


# ─────────────────────────── selftest, sample ───────────────────────────

def selftest_frames():
    """Кадр жигдрүүлэлт. Эхний хэсэг цэвэр тоо, дараагийнх нь ffmpeg байвал бодит жижиг файлаар."""
    import shutil
    import tempfile
    pull = [0.0]
    for i in range(360):  # Dreamina: 768, 512 / 15360
        pull.append(pull[-1] + (768 if i % 2 == 0 else 512) / 15360)
    assert even_plan(pull) == ('retime', 24)
    slip = pull[:200] + [t - 512 / 15360 / 2 for t in pull[200:]]  # дундаа хагас алхам гулссан ч кадр бүр үлдэнэ
    assert even_plan(slip) == ('retime', 24), even_plan(slip)
    for f in FPS_STD:
        assert even_plan([round(i / f, 3) for i in range(300)]) is None, f  # мс-ээр бутархайлсан жигд файлыг хөндөхгүй
    assert even_plan([0, 1]) is None and even_plan([]) is None
    phone = [i / 30 for i in range(300) if i not in (50, 51, 120)]  # утас кадр алгассан: дуутай зөрүүлэхгүй
    assert even_plan(phone) == ('fps', 30), even_plan(phone)
    assert even_plan([i / 15 + (0.01 if i % 7 == 0 else 0) for i in range(100)]) == ('fps', 30)
    if not (shutil.which('ffmpeg') and shutil.which('ffprobe')):
        print('ffmpeg алга: файлын шалгалт алгасав')
        return
    d = tempfile.mkdtemp()
    try:
        def make(name, vf, secs=3, audio=True):
            f = f'{d}/{name}.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', f'testsrc2=s=180x320:r=24:d={secs}',
                            *(['-f', 'lavfi', '-i', f'sine=d={secs}'] if audio else []), '-vf', vf, '-fps_mode', 'passthrough',
                            '-enc_time_base', '1/15360', '-video_track_timescale', '15360', '-c:v', 'libx264', '-preset', 'ultrafast', f],
                           check=True, timeout=120)
            return f
        judder = 'settb=1/15360,setpts=floor(N/2)*1280+mod(N\\,2)*768'
        src = make('a', judder)
        ts = frame_times(src)
        assert len(ts) == 72 and {round((b - a) * 15360) for a, b in zip(ts, ts[1:])} == {768, 512}, ts[:5]
        before = open(src, 'rb').read()
        out = even_file(src)
        assert out == f'{d}/a-cfr.mp4' and len(frame_times(out)) == 72 and even_plan(frame_times(out)) is None
        assert open(src, 'rb').read() == before and sorted(os.listdir(d)) == ['a-cfr.mp4', 'a.mp4']  # эх хэвээр, түр файл үлдэхгүй
        assert even_file(out) is None  # хоёр дахь удаа хөндөхгүй
        assert even_file(make('mute', judder, audio=False)) == f'{d}/mute-cfr.mp4'
        assert len(frame_times(even_file(make('late', judder + '+1536')))) == 75  # дүрс 0.1 с хожуу: дуутай зөрүү хэвээр
        encode_video(src, f'{d}/t.mp4', even_plan(ts), '2')  # таслалт (meta.trim)
        assert len(frame_times(f'{d}/t.mp4')) == 48 and even_plan(frame_times(f'{d}/t.mp4')) is None
        assert all(abs(x - 2) < 0.1 for x in media_secs(f'{d}/t.mp4')), media_secs(f'{d}/t.mp4')

        class Con:  # even_post-ийн DB: тэмдэг авсан эсэх, эцсийн video
            def __init__(self, free=True):
                self.free, self.set = free, None

            def execute(self, q, a):
                if 'returning id' not in q:
                    self.set = a
                return self

            def fetchone(self):
                return {'id': 1} if self.free else None
        url = src + '?v=1'
        con, p = Con(), {'id': 1, 'video': url, 'meta': {}}
        even_post(con, p)
        assert media_path(p['video']) == out and con.set[0] == p['video'] and json.loads(con.set[1]) == {'cfr': 'ok'}, (p, con.set)
        for con, p in ((Con(False), {'id': 1, 'video': url, 'meta': {}}),            # өөр ажиллагаа авсан
                       (Con(), {'id': 1, 'video': url, 'meta': {'cfr': 'try'}}),      # өмнө нь дундаа тасарсан
                       (Con(), {'id': 1, 'video': out, 'meta': None}),                # жигд
                       (Con(), {'id': 1, 'video': f'{d}/no.mp4', 'meta': {}}),        # файл алга
                       (None, {'id': 1, 'video': url, 'meta': {}})):                  # DB унасан
            was = p['video']
            even_post(con, p)
            assert p['video'] == was and not (con and con.set)
        real = globals()['encode_video']
        try:
            def broken(*a, **k):
                raise RuntimeError('дууссан')
            globals()['encode_video'] = broken
            con, p = Con(), {'id': 1, 'video': url, 'meta': {}}
            even_post(con, p)
            assert p['video'] == url and json.loads(con.set[1])['cfr'].startswith('fail'), con.set  # эхээрээ гарна
        finally:
            globals()['encode_video'] = real
    finally:
        shutil.rmtree(d, ignore_errors=True)


def cmd_selftest():
    t0 = dt.datetime(2026, 12, 18, 5, 0, tzinfo=dt.timezone.utc)
    from decimal import Decimal
    em = export_monthly({'b': [{'month': '2026-12', 'src': 'tiktok', 'n': 2}, {'month': '2026-11', 'src': 'direct', 'n': 5}],
                         'a': [{'key': 'k', 'score': Decimal('1.23456'), 'period_from': dt.date(2026, 12, 1), 'active': True}],
                         'c': RuntimeError('relation "x" does not exist\nLINE 1')})
    assert list(em) == ['a', 'b', 'c']
    assert em['a'] == [{'active': True, 'key': 'k', 'period_from': '2026-12-01', 'score': 1.2346}]
    assert [r['month'] for r in em['b']] == ['2026-11', '2026-12']
    assert em['c'] == {'error': 'relation "x" does not exist'}
    assert json.dumps(em) and set(MONTHLY_SQL) >= {'twofess_signups', 'meowfess_plays', 'comments'}
    assert not any('text' in q.split(' from ')[0] for q in MONTHLY_SQL.values()), 'сэтгэгдлийн бичвэр гаргахгүй'
    reels = [{'id': '1', 'description': 'First snow ❄️ #Twofess', 'created_time': '2026-12-18T05:01:05+0000'},
             {'id': '2', 'description': 'Other', 'created_time': '2026-12-18T05:02:00+0000'}]
    assert fb_reel_match(reels, ' First snow ❄️ #Twofess ', t0)['id'] == '1'
    assert fb_reel_match(reels, 'First snow ❄️ #Twofess', t0 + dt.timedelta(hours=1)) is None  # хуучин ижил бичвэр тоологдохгүй
    assert fb_reel_match([{'id': '3', 'description': 'x', 'created_time': 'bad'}], 'x', t0) is None
    assert fb_reel_match(None, 'x', t0) is None
    assert getattr(PublishError('x', '9'), 'vid') == '9'
    assert yt_status({}) == 'missing' and yt_status({'id': 'x', 'status': {'uploadStatus': 'processed', 'privacyStatus': 'public'}}) == 'ok'
    assert yt_status({'id': 'x', 'status': {'uploadStatus': 'rejected', 'rejectionReason': 'duplicate'}}) == 'rejected:duplicate'
    assert yt_status({'id': 'x', 'status': {'uploadStatus': 'processed', 'privacyStatus': 'private'}}) == 'private'
    assert yt_status({'id': 'x', 'status': {'uploadStatus': 'processed', 'privacyStatus': 'public', 'madeForKids': True}}) == 'kids'
    assert yt_status({'id': 'x', 'status': {'privacyStatus': 'public'}, 'contentDetails': {'regionRestriction': {'blocked': ['US']}}}) == 'region:US'
    assert slot_hours(1, 20) == [20]
    assert slot_hours(2, 20) == [13, 20]
    assert slot_hours(3, 9) == [7, 9]
    assert slot_hours(0, 20) == []
    n0 = dt.datetime(2026, 12, 10, 4, 0, tzinfo=dt.timezone.utc)  # УБ 12:00
    ub = lambda d, h: dt.datetime(2026, 12, d, h, tzinfo=UB)
    rj = [(ub(10, 20), 'twofess', 'q', {}), (ub(10, 20), 'twofess', 'q', {}), (ub(10, 12), 'meowfess', 'q', {}),
          (ub(11, 10), 'twofess', 'image', {'tip': 5}), (ub(11, 13), 'meowfess', 'q', {}), (ub(11, 16), 'meowfess', 'q', {}),
          (ub(14, 20), 'twofess', 'q', {}), (ub(10, 13), 'twofess', 'q', {})]
    rf = refill_slots(rj, {(ub(11, 13), 'meowfess')}, n0, {13, 20}, 10)
    assert rf == [(ub(10, 13), 'twofess', 'video', True), (ub(10, 20), 'twofess', 'video', True),
                  (ub(11, 10), 'twofess', 'image', False)], rf  # ойрхон/өнгөрсөн, эзэлсэн, хуваарьт байхгүй, 3 хоногоос хойш хасагдана
    assert refill_slots([(ub(10, 12) + dt.timedelta(minutes=29), 'twofess', 'q', {})], set(), n0, {12}, 10) == []
    assert clean_text('Сайн — байна – уу', 100) == 'Сайн, байна, уу'
    c = build_caption('meowfess', 'Найзуудаа шалга', ['#тоглоом', 'найзууд', '#тоглоом'])
    assert c.count('meowfess.kittera.com') == 1 and '#meowfess' in c and c.count('#тоглоом') == 1, c
    c2 = build_caption('twofess', 'Тогло twofess.kittera.com', ['#twofess'])
    assert c2.count('twofess.kittera.com') == 1
    assert channel_caption('twofess', c2, 'instagram').count('https://twofess.kittera.com/?s=instagram') == 1
    assert channel_caption('meowfess', 'бичвэр', 'facebook') == 'бичвэр'
    d0 = dt.date(2026, 12, 1)
    fd = followers_delta([(d0, 'facebook', 10), (d0 + dt.timedelta(days=3), 'facebook', 12), (d0 + dt.timedelta(days=8), 'facebook', 20), (d0, 'youtube', 5)])
    assert fd == {'facebook': (20, 10), 'youtube': (5, None)}, fd
    assert '—' not in build_caption('meowfess', 'А — Б', [])
    html = ("\n friends:{name:'Найзууд', note:'Үдэшлэг', color:'#ea6a12', src:`\nq1 Сайн уу?\nw1 Хэн нь {B}?\nq3 Халуун?\n`"
            "\n hot:{name:'Халуун 18+', note:'x', color:'#d63b3b', adult:true, lock:true, count:9, src:`\nq1 Нууц?\n`")
    d = parse_decks(html)
    assert list(d) == ['friends'] and d['friends']['cards'] == [('q', 'Сайн уу?')], d
    rows = [{'post_id': 1, 'theme': 'a', 'views': 100, 'eng': 10}, {'post_id': 2, 'theme': 'a', 'views': 300, 'eng': 30},
            {'post_id': 3, 'theme': 'b', 'views': 50, 'eng': 1}]
    s = post_scores(rows)
    assert s[2] > s[1] > s[3], s
    assert reel_photo('twofess', 'x', 'q', 3)['ask'] == REEL_ASK_TWOFESS
    assert reel_photo('twofess', 'x', 'q', 3, 'Хайртдаа илгээгээд асуугаарай')['ask'] == 'Хайртдаа илгээгээд асуугаарай'
    assert clean_cta('«Хариултаа сэтгэгдэлд бичээрэй.» 💬') == 'Хариултаа сэтгэгдэлд бичээрэй'
    assert clean_cta('') == '' and clean_cta('а' * 60) == ''
    rp = reel_photo('meowfess', 'work', 'w', 4)
    assert rp['bg'].endswith('meowfess-04-hamt-olon-3.jpg') and 'mention' in rp['ask']
    assert reel_photo('meowfess', 'family', 'q', 0)['bg'].endswith('naiz-ger-1.jpg')
    assert reel_photo('nope', 'x', 'q', 1) is None
    imgs = [{'file': 'a.jpg', 'game': 'meowfess'}, {'file': 'b.jpg', 'game': 'twofess'}, {'file': 'c.jpg', 'game': 'meowfess'}]
    assert pick_image(imgs, set(), ['meowfess', 'twofess'], 'meowfess')['file'] == 'b.jpg'
    assert pick_image(imgs, {'b.jpg'}, ['meowfess', 'twofess'], 'meowfess')['file'] == 'a.jpg'
    assert pick_image(imgs, {'a.jpg', 'b.jpg', 'c.jpg'}, ['meowfess', 'twofess']) is None
    assert pick_image(imgs, set(), ['twofess'])['file'] == 'b.jpg'
    assert is_image({'meta': {'kind': 'image'}}) and not is_image({'meta': {}})
    tv = [{'no': 2, 'file': 'b'}, {'no': 1, 'file': 'a'}, {'no': 3, 'file': 'c'}]
    assert tipvid_next(tv, set(), lambda f: True)['no'] == 1
    assert tipvid_next(tv, {1}, lambda f: f != 'b') == 'wait'  # дарааллаа алгасахгүй
    assert tipvid_next(tv, {1, 2}, lambda f: True)['no'] == 3 and tipvid_next(tv, {1, 2, 3}, lambda f: True) is None
    assert not is_image({'meta': {'kind': 'tipvid'}})
    assert yt_title('When your partner says “Look!”, what do you do?', 'meowfess', 'Twofess', 'en') == \
        'When your partner says “Look!”, what do you do? · Twofess #shorts'
    assert yt_title('Чи юу хийдэг вэ?', 'meowfess') == 'Чи юу хийдэг вэ · Meowfess #shorts'
    allc = ['facebook', 'instagram', 'youtube']
    assert post_channels(allc, {'meta': {'channels': ['facebook', 'instagram']}}, lambda c: True) == ['facebook', 'instagram']
    assert post_channels(allc, {'meta': {}}, lambda c: c != 'youtube') == ['facebook', 'instagram']
    assert post_channels(allc, {'meta': {'kind': 'image'}}, lambda c: True) == [c for c in allc if c in IMG_CHANNELS]
    assert season_boost('meowfess:work:q', dt.date(2026, 12, 20)) == 4.0
    assert season_boost('meowfess:work:q', dt.date(2026, 11, 20)) == 1.0
    assert season_boost('twofess:daily:q', dt.date(2027, 2, 14)) == 3.0
    assert season_boost('meowfess:friends:q', dt.date(2026, 12, 20)) == 1.0
    w = theme_weights({'a': [s[1], s[2]], 'b': [s[3]]})
    assert w['a'][1] > w['b'][1] and 0.3 <= w['b'][1] <= 3, w
    r = random.Random(1)
    picks = [pick_theme([('a', 3), ('b', 0.3)], None, 0.0, r) for _ in range(400)]
    assert picks.count('a') > picks.count('b') * 4, picks.count('a')
    assert pick_theme([('a', 1), ('b', 1)], 'a', 0.0, r) == 'b'
    assert parse_json('```json\n{"hook": "x"}\n```') == {'hook': 'x'}
    t = yt_title('Хүүхэдтэйгээ үлгэр зохиоё!', 'meowfess')
    assert t == 'Хүүхэдтэйгээ үлгэр зохиоё · Meowfess #shorts' and len(t) <= 100, t
    assert len(yt_title('ү' * 300, 'twofess')) <= 100
    # Статистик экспорт: суваг бүрийн сүүлийн өдрийн тоо, нийт үзэлтээр эрэмбэ
    d1, d2 = dt.date(2026, 12, 16), dt.date(2026, 12, 17)
    ex = export_doc([{'id': 1, 'game': 'twofess', 'hook': 'a', 'card_kind': 'external', 'published_at': dt.datetime(2026, 12, 15, tzinfo=UB),
                      'channels': {'instagram': {'id': 'x', 'url': 'u'}}, 'meta': {'source': 'external'}},
                     {'id': 2, 'game': 'meowfess', 'hook': 'b', 'card_kind': None, 'published_at': dt.datetime(2026, 12, 16, tzinfo=UB),
                      'channels': {'facebook': {'id': 'y'}}, 'meta': {}}],
                    [{'post_id': 1, 'channel': 'instagram', 'day': d1, 'views': 60000}, {'post_id': 1, 'channel': 'instagram', 'day': d2, 'views': 67500},
                     {'post_id': 2, 'channel': 'facebook', 'day': d2, 'views': 10}], [{'day': d2, 'channel': 'twofess:instagram', 'n': 5}])
    assert [p['id'] for p in ex['posts']] == [1, 2] and ex['posts'][0]['views'] == 67500 and ex['posts'][0]['external'], ex
    assert ex['posts'][0]['channels']['instagram']['day'] == '2026-12-17' and len(ex['daily']) == 3 and ex['last_day'] == '2026-12-17', ex
    json.dumps(ex)
    # Гадны пост: платформын JSON → нэг хэлбэр
    ig = ext_items('instagram', {'data': [{'id': '1', 'permalink': 'https://www.instagram.com/reel/x/', 'timestamp': '2026-12-16T10:00:00+0000',
                                            'caption': 'Plum ба Toast\n#twofess'}, {'id': '2'}]})
    assert ig == [{'id': '1', 'url': 'https://www.instagram.com/reel/x/', 'at': '2026-12-16T10:00:00+0000', 'text': 'Plum ба Toast\n#twofess'}], ig
    fbx = ext_items('facebook', {'data': [{'id': '9', 'permalink_url': '/reel/9/', 'created_time': '2026-12-16T10:00:00+0000'}]})
    assert fbx[0]['url'] == 'https://www.facebook.com/reel/9/' and fbx[0]['text'] == '', fbx
    ytx = ext_items('youtube', {'items': [{'snippet': {'title': 'Hi', 'publishedAt': 'a'}, 'contentDetails': {'videoId': 'v1', 'videoPublishedAt': 'b'}}]})
    assert ytx == [{'id': 'v1', 'url': 'https://youtube.com/shorts/v1', 'at': 'b', 'text': 'Hi'}], ytx
    assert ext_hook('\n  Эхний мөр  \nхоёр') == 'Эхний мөр' and ext_hook('') == '(тайлбаргүй)'
    tk = {'token': '', 'page': '', 'ig': '', 'yt_id': 'a', 'yt_secret': 'b', 'yt_refresh': 'c'}
    assert channel_ready('youtube', tk) and not channel_ready('facebook', tk) and set(PUBLISHERS) == set(CHANNELS)
    ev = {'FB_PAGE_ID': 'k', 'FB_PAGE_TOKEN': 'kt', 'IG_USER_ID': 'ki', 'YT_CLIENT_ID': 'a', 'YT_CLIENT_SECRET': 'b',
          'YT_REFRESH_TOKEN': 'kr', 'TWOFESS_FB_PAGE_ID': 't', 'TWOFESS_FB_PAGE_TOKEN': 'tt', 'TWOFESS_IG_USER_ID': 'ti',
          'TWOFESS_YT_REFRESH_TOKEN': 'tr'}
    a, b, k = fb_tokens('twofess', ev), fb_tokens('meowfess', ev), fb_tokens(None, ev)
    assert (a['page'], a['token'], a['ig'], a['yt_refresh'], a['yt_id']) == ('t', 'tt', 'ti', 'tr', 'a') and all(a['own'].values()), a
    assert (b['page'], b['ig'], b['yt_refresh']) == ('k', 'ki', 'kr') and not any(b['own'].values()) and k['page'] == 'k'
    ev2 = dict(ev, TWOFESS_FB_PAGE_TOKEN='')
    a2 = fb_tokens('twofess', ev2)  # хуудасны токенгүй бол Facebook, Instagram Kittera-д, YouTube өөрийнх
    assert a2['page'] == 'k' and a2['ig'] == 'ki' and a2['yt_refresh'] == 'tr' and a2['own'] == {'facebook': False, 'instagram': False, 'youtube': True}
    assert best_window([1, 1, 1, 5, 5, 1, 1], 2) == 3 and best_window([1, 2], 5) == 0
    assert best_window([9, 9, 1, 1, 4, 4], 2, lo=2) == 4
    tr = [{'id': 7}, {'id': 3}, {'id': 5}]
    assert [pick_music(tr, i)['id'] for i in range(4)] == [3, 5, 7, 3] and pick_music([], 1) is None
    assert media_path('/media/reels/5.mp4?v=9') == '/media/reels/5.mp4' and media_path(None) == ''
    ml = json.load(open(MUSIC_LIST))['tracks']
    assert ml and all(t['game'] in ('meowfess', 'twofess') and isinstance(t['id'], int) and t['name'] for t in ml)
    assert copy_problems('Чи аль талд зогсох вэ?', 'Мессеж бичих үү. meowfess.kittera.com · Үнэгүй.\n\n#meowfess #алinьвэ') \
        == ['латин, кирилл үсэг холилдсон: «алinьвэ»']
    assert copy_problems('Хайртаа чинь юу гэж бодож байна?', 'x') == ['давхар эзэмшил: «Хайртаа чинь»']
    assert copy_problems('Найзуудаа минь сонго', 'x') and copy_problems('h', 'Твофесс — тогло') == ['урт зураас']
    assert copy_problems('EX-тэйгээ уулзвал?', 'Twofess аппад https://twofess.kittera.com/?s=facebook «асуулт» 🐈 #twofess') == []
    assert copy_problems('h', 'ингэж инээж байсан удаа чинь хэзээ вэ, хоёулаа минь') == []
    assert copy_problems('h', 'Twofess-ийн асуулт') == ['брэндийн нэрийн ард нөхцөл залгасан: «Twofess-ийн»']
    assert copy_problems('h', '«нээгээгүй хашилт') == ['хашилт дутуу']
    sc = build_caption('meowfess', 'Тогло', ['#a1'])
    assert split_caption(sc) == ('Тогло.\n\nТоглох: meowfess.kittera.com', ['#meowfess', '#a1']), split_caption(sc)
    assert split_caption('ганц мөр') == ('ганц мөр', [])
    assert build_caption('meowfess', *split_caption(sc)) == sc
    assert '#алinьвэ' not in EDITOR_SYSTEM.split('Жишээ')[0] and 'claude-opus' in EDITOR
    assert peak_hours([]) == [9, 13, 21]
    pk = [(20, 900), (20, 1100), (8, 500), (8, 700), (21, 2000), (21, 1800), (14, 300), (14, 350)]
    assert peak_hours(pk) == [8, 14, 21], peak_hours(pk)  # 20 нь 21-тэй ойр тул алгасна
    assert peak_hours([(9, 9), (9, 9), (12, 8), (12, 8), (13, 7), (13, 7)] * 2) == [9, 13, 21]  # 12 нь 9-өөс 3 цаг: алгасна
    nw = dt.datetime(2026, 12, 16, 2, 0, tzinfo=dt.timezone.utc)  # УБ 10:00
    sl = peak_slots([9, 13, 21], nw, {dt.datetime(2026, 12, 16, 13, tzinfo=UB)}, 3)
    assert [x.strftime('%d %H') for x in sl] == ['16 21', '17 09', '17 13'], sl
    sl = peak_slots([9, 13, 21], nw, {dt.datetime(2026, 12, 16, 19, tzinfo=UB)}, 2)  # 19:00-ийн пост: 21:00 хэт ойр
    assert [x.strftime('%d %H') for x in sl] == ['16 13', '17 09'], sl
    # Гараар vs автомат: ижил насан дахь (дараагийн өдрийн) үзэлтийн медиан, вирал хуучин пост хазайлгахгүй
    t0 = dt.datetime(2026, 12, 15, 9, tzinfo=UB)
    cp = [{'id': 1, 'game': 'twofess', 'card_kind': 'external', 'published_at': t0, 'meta': {'source': 'external'}},
          {'id': 2, 'game': 'twofess', 'card_kind': 'external', 'published_at': t0, 'meta': {'source': 'external'}},
          {'id': 3, 'game': 'twofess', 'card_kind': 'upload', 'published_at': t0, 'meta': {}},
          {'id': 4, 'game': 'twofess', 'card_kind': 'upload', 'published_at': t0, 'meta': {}},
          {'id': 5, 'game': 'twofess', 'card_kind': None, 'published_at': t0, 'meta': {}}]
    dd = lambda d: dt.date(2026, 12, d)
    cm = [{'post_id': 1, 'channel': 'instagram', 'day': dd(16), 'views': 900}, {'post_id': 1, 'channel': 'instagram', 'day': dd(18), 'views': 45000},
          {'post_id': 2, 'channel': 'instagram', 'day': dd(16), 'views': 500}, {'post_id': 3, 'channel': 'instagram', 'day': dd(16), 'views': 3000},
          {'post_id': 4, 'channel': 'instagram', 'day': dd(16), 'views': 1700}, {'post_id': 5, 'channel': 'instagram', 'day': dd(17), 'views': 50}]
    sc_ = source_compare(cp, cm)
    assert {(r['fmt'], r['n'], r['med']) for r in sc_} == {('external', 2, 700), ('upload', 2, 2350)}, sc_
    assert compare_lines(sc_) == ['Twofess instagram: бэлэн бичлэг (автомат) 2350 (2), гараар 700 (2).'], compare_lines(sc_)
    assert post_format(None, {}) == 'card' and post_format('tipvid') == 'tipvid'
    selftest_frames()
    print('selftest OK')


def cmd_sample():
    from render import render_reel
    render_reel(f'{MEDIA}/sample.mp4', f'{MEDIA}/sample.jpg', 'meowfess', '#ea6a12', 'НАЙЗУУД · АСУУЛТ',
                'Найзуудаасаа үүнийг асуугаад үз', 'Гэнэт 10 сая төгрөг олбол эхлээд юунд зарцуулах вэ?')
    render_reel(f'{MEDIA}/sample2.mp4', f'{MEDIA}/sample2.jpg', 'twofess', None, 'ӨНӨӨДРИЙН АСУУЛТ',
                'Хайртаасаа өнөөдөр үүнийг асуу', 'Та хоёрын анхны уулзалтаас юу хамгийн их санаанд үлдсэн бэ?')
    print('sample OK')


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    fn = {'draft': cmd_draft, 'publish': cmd_publish, 'pull': cmd_pull, 'analyze': cmd_analyze,
          'selftest': cmd_selftest, 'sample': cmd_sample, 'rerender': cmd_rerender, 'reimage': cmd_reimage, 'recta': cmd_recta,
          'music-fetch': cmd_music_fetch, 'export': cmd_export, 'polish': cmd_polish, 'refill': cmd_refill}.get(cmd)
    if not fn:
        print(__doc__)
        sys.exit(2)
    fn()
