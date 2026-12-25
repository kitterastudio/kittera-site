#!/usr/bin/env python3
"""Бүртгэлийг (admin/registry.json) бодит байдалтай тулгаж admin/registry-status.json бичнэ.

Шалгах зүйл тоглоом бүрт:
  repo     репо kitterastudio дор байгаа эсэх (GitHub-аас)
  cname    репогийн CNAME файл бүртгэлийн хаягтай таарч байгаа эсэх
  site     хаяг нээгдэж байгаа эсэх (HTTP 200)
  listed   kittera.com-ын тоглоомын жагсаалтад байгаа эсэх (index.html)
  admin    админы статистикт байгаа эсэх (admin/index.html + db/games_admin.sql)
  metrics  5 хэмжүүр бичдэг эсэх (бүртгэлээс; metrics_na = утгагүй хэмжүүр, шалтгаантай)
  social   сошиал хаяг бүртгэгдсэн эсэх (бүртгэлээс)
  brand    тоглоомын бодит дүрс (icon) студийн логотой ижил биш эсэх (сайтаас),
           татгалзаагүй материал бүр өөрийн брэндийн логотой эсэх (бүртгэлээс)

Тоглоом биш апп (registry apps): зөвхөн site, listed.

Студид (kittera):
  unreg    бүртгэлд ороогүй зүйл: kitterastudio-гийн репо, kittera.com-ын жагсаалт дахь тоглоомын хаяг

Сүлжээгээр шалгаж чадаагүй бол «unknown» гэж бичнэ, худал «ok» эсвэл «bad» БИШ.
Ажиллуулах: python3 tools/registry_check.py  (GITHUB_TOKEN байвал GitHub-ийн хязгаар өндөр)
Сүлжээгүй турших: python3 tools/registry_check.py --offline
Дүрмийн тест: python3 tools/registry_check.py --selftest
"""
import json, os, sys, urllib.request, urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REG_PATH = os.path.join(ROOT, 'admin', 'registry.json')
OUT_PATH = os.path.join(ROOT, 'admin', 'registry-status.json')
METRICS = ['device', 'start_end', 'src', 'lock_unlock', 'group']
OFFLINE = '--offline' in sys.argv


def http(url, accept='*/*'):
    """(статус, бие) буцаана; сүлжээ унавал (None, '')."""
    if OFFLINE:
        return None, ''
    req = urllib.request.Request(url, headers={'User-Agent': 'kittera-registry-check', 'Accept': accept})
    tok = os.environ.get('GITHUB_TOKEN')
    if tok and url.startswith('https://api.github.com/'):
        req.add_header('Authorization', 'Bearer ' + tok)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, r.read().decode('utf-8', 'replace')
    except urllib.error.HTTPError as e:
        return e.code, ''
    except Exception:
        return None, ''


def read(rel):
    try:
        with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
            return f.read()
    except OSError:
        return ''


def res(state, why):
    return {'state': state, 'why': why}


def check_game(g, index_html, admin_html, admin_sql, studio_icon=''):
    out = {}
    repo = g['repo']
    owner_ok = repo.startswith('kitterastudio/')
    st, body = http('https://api.github.com/repos/' + repo, 'application/vnd.github+json')
    if not owner_ok:
        out['repo'] = res('bad', 'Бүртгэлд репо kitterastudio дор биш.')
    elif st == 200:
        out['repo'] = res('ok', repo)
    elif st == 404:
        out['repo'] = res('bad', repo + ' олдсонгүй: репо kitterastudio руу шилжээгүй эсвэл хаалттай.')
    else:
        out['repo'] = res('unknown', 'GitHub-аас шалгаж чадсангүй.')

    st, body = http('https://raw.githubusercontent.com/%s/HEAD/CNAME' % repo)
    if st == 200:
        cn = body.strip().lower()
        out['cname'] = res('ok' if cn == g['domain'] else 'bad', 'CNAME: ' + cn)
    elif st == 404 and out['repo']['state'] == 'ok':
        out['cname'] = res('bad', 'Репод CNAME файл алга.')
    else:
        out['cname'] = res('unknown', 'Репо олдохгүй тул CNAME шалгаж чадсангүй.')

    st, _ = http('https://' + g['domain'] + '/')
    out['site'] = res('ok', 'Нээгдэж байна.') if st == 200 else (
        res('unknown', 'Шалгаж чадсангүй.') if st is None else res('bad', 'Хариу ' + str(st)))

    out['listed'] = res('ok', 'kittera.com-д бий.') if g['domain'] in index_html else res('bad', 'kittera.com-ын жагсаалтад алга.')

    key = g.get('internal') or g['key']
    in_js = ("key: '%s'" % key) in admin_html or ('"key": "%s"' % key) in admin_html
    in_sql = any(t in admin_sql for t in g.get('data', []))
    out['admin'] = res('ok', 'Админы статистикт бий.') if (in_js and in_sql) else res('bad', 'Админы статистикт алга.')

    na = g.get('metrics_na') or {}
    miss = [m for m in METRICS if m not in g.get('metrics', []) and m not in na]
    na_txt = ''.join(' %s утгагүй: %s.' % (k, v) for k, v in sorted(na.items()))
    out['metrics'] = (res('ok', 'Хэмжүүр бүгд бичигддэг.' + na_txt) if not miss
                      else res('bad', '%d хэмжүүр дутуу: %s.' % (len(miss), ', '.join(miss)) + na_txt))

    out['social'] = res('ok', '%d хаяг.' % len(g['social'])) if g.get('social') else res('info', 'Сошиал хаяг бүртгэгдээгүй.')

    # Брэнд: эхлээд тоглоомын БОДИТ дүрс (бүртгэлийн тайлбар биш), дараа нь ашиглаж буй материал.
    # Татгалзсан материал (status bad) аль хэдийн «ашиглахгүй» гэж шийдэгдсэн тул асуудал биш, зөвхөн тоологдоно.
    probs, notes = [], []
    if g.get('icon'):
        st, icon = http(g['icon'])
        if st == 200 and studio_icon and norm(icon) == norm(studio_icon):
            probs.append('тоглоомын дүрс студийн логотой яг ижил (тоглоом өөрийн тэмдэгтэй байх ёстой)')
        elif st != 200:
            notes.append('дүрсийг шалгаж чадсангүй' if st is None else 'дүрс олдсонгүй (%s)' % st)
    else:
        probs.append('бүртгэлд дүрсний файл (icon) алга')
    live = [m for m in g.get('materials', []) if m.get('status') != 'bad']
    wrong = [m['name'] for m in live if m.get('logo') != g['key']]
    if wrong:
        probs.append('өөр брэндийн логотой материал: ' + '; '.join(wrong))
    rej = len(g.get('materials', [])) - len(live)
    if rej:
        notes.append('%d татгалзсан материал' % rej)
    tail = (' ' + ', '.join(notes) + '.') if notes else ''
    if probs:
        out['brand'] = res('bad', '; '.join(probs).capitalize() + '.' + tail)
    elif any(n.startswith('дүрсийг шалгаж') for n in notes):
        out['brand'] = res('unknown', 'Дүрсийг шалгаж чадсангүй.' + tail)
    else:
        out['brand'] = res('ok', 'Өөрийн дүрстэй, материал бүр өөрийн логотой.' + tail)
    return out


def check_app(a, index_html):
    """Тоглоом биш апп (registry apps): зөвхөн хаяг нээгдэх, kittera.com-д байгаа эсэх."""
    st, _ = http('https://' + a['domain'] + '/')
    return {
        'site': res('ok', 'Нээгдэж байна.') if st == 200 else (
            res('unknown', 'Шалгаж чадсангүй.') if st is None else res('bad', 'Хариу ' + str(st))),
        'listed': res('ok', 'kittera.com-д бий.') if a['domain'].replace('kittera.com/', '/', 1) + '/' in index_html or a['domain'] in index_html else res('bad', 'kittera.com-ын жагсаалтад алга.'),
    }


def check_studio(reg, index_html):
    """Шинэ тоглоом бүртгэлгүй гарсныг барина: kitterastudio-гийн репо ба kittera.com-ын холбоосыг бүртгэлтэй тулгана."""
    import re
    repos = {reg['studio']['repo']} | {g['repo'] for g in reg['games']}
    domains = {g['domain'] for g in reg['games'] + reg.get('apps', [])}
    extra = sorted({d + '.kittera.com' for d in re.findall(r'https?://([a-z0-9-]+)\.kittera\.com', index_html)} - domains - {'api.kittera.com', 'www.kittera.com'})
    st, body = http('https://api.github.com/users/kitterastudio/repos?per_page=100', 'application/vnd.github+json')
    unknown = False
    if st == 200:
        try:
            extra += sorted('kitterastudio/' + r['name'] for r in json.loads(body) if 'kitterastudio/' + r['name'] not in repos)
        except (ValueError, KeyError, TypeError):
            unknown = True
    else:
        unknown = True
    if extra:
        return {'unreg': res('bad', 'Бүртгэлд ороогүй: ' + ', '.join(extra) + '. admin/registry.json-д нэм.')}
    if unknown:
        return {'unreg': res('unknown', 'kitterastudio-гийн репог шалгаж чадсангүй.')}
    return {'unreg': res('ok', 'Бүх репо, хаяг бүртгэлтэй.')}


def norm(svg):
    return ''.join((svg or '').split())


def build(reg, index_html, admin_html, admin_sql, studio_icon=''):
    out = {reg['studio']['key']: check_studio(reg, index_html)}
    out.update({g['key']: check_game(g, index_html, admin_html, admin_sql, studio_icon) for g in reg['games']})
    out.update({a['key']: check_app(a, index_html) for a in reg.get('apps', [])})
    return out


def selftest():
    """Сүлжээгүй дүрмийн тест: http-ийг хуурамчаар солино."""
    global http
    studio = '<svg><rect fill="#FFC529"/><path d="cat"/></svg>'
    pages = {'https://a.kittera.com/icon.svg': '<svg>\n<rect fill="#FFC529"/><path d="cat"/></svg>',
             'https://b.kittera.com/icon.svg': '<svg><path d="cat"/><circle/></svg>'}
    real = http
    http = lambda url, accept='*/*': (200, pages[url]) if url in pages else (404, '')
    try:
        base = {'repo': 'kitterastudio/x', 'social': [], 'data': ['t'], 'metrics': METRICS}
        a = check_game(dict(base, key='a', domain='a.kittera.com', icon='https://a.kittera.com/icon.svg'), '', '', '', studio)
        assert a['brand']['state'] == 'bad' and 'яг ижил' in a['brand']['why'], a['brand']
        b = check_game(dict(base, key='b', domain='b.kittera.com', icon='https://b.kittera.com/icon.svg', materials=[
            {'name': 'хуучин', 'logo': 'kittera', 'status': 'bad'}, {'name': 'шинэ', 'logo': 'b', 'status': 'ok'}]), '', '', '', studio)
        assert b['brand']['state'] == 'ok' and '1 татгалзсан' in b['brand']['why'], b['brand']
        c = check_game(dict(base, key='c', domain='c.kittera.com', icon='https://b.kittera.com/icon.svg', materials=[
            {'name': 'буруу', 'logo': 'kittera', 'status': 'ok'}]), '', '', '', studio)
        assert c['brand']['state'] == 'bad' and 'буруу' in c['brand']['why'], c['brand']
        d = check_game(dict(base, key='d', domain='d.kittera.com'), '', '', '', studio)
        assert d['brand']['state'] == 'bad' and 'icon' in d['brand']['why'], d['brand']
        m = check_game(dict(base, key='b', domain='b.kittera.com', icon='https://b.kittera.com/icon.svg',
                            metrics=['device', 'start_end', 'src', 'group'], metrics_na={'lock_unlock': 'алга'}), '', '', '', studio)
        assert m['metrics']['state'] == 'ok' and 'lock_unlock' in m['metrics']['why'], m['metrics']
        n = check_game(dict(base, key='b', domain='b.kittera.com', icon='https://b.kittera.com/icon.svg', metrics=['device']), '', '', '', studio)
        assert n['metrics']['state'] == 'bad' and '4 хэмжүүр' in n['metrics']['why'], n['metrics']
        reg = {'studio': {'key': 'k', 'repo': 'kitterastudio/site'}, 'games': [{'repo': 'kitterastudio/a', 'domain': 'a.kittera.com'}]}
        pages['https://api.github.com/users/kitterastudio/repos?per_page=100'] = json.dumps([{'name': 'site'}, {'name': 'a'}])
        assert check_studio(reg, '<a href="https://a.kittera.com/">')['unreg']['state'] == 'ok'
        u = check_studio(reg, '<a href="https://a.kittera.com/"><a href="https://new.kittera.com/">')['unreg']
        assert u['state'] == 'bad' and 'new.kittera.com' in u['why'], u
        app = {'key': 'n', 'domain': 'new.kittera.com'}
        assert check_studio(dict(reg, apps=[app]), '<a href="https://new.kittera.com/">')['unreg']['state'] == 'ok'
        pages['https://new.kittera.com/'] = 'ok'
        assert {k: v['state'] for k, v in check_app(app, 'new.kittera.com').items()} == {'site': 'ok', 'listed': 'ok'}
        assert check_app(app, '')['listed']['state'] == 'bad'
        pages['https://api.github.com/users/kitterastudio/repos?per_page=100'] = json.dumps([{'name': 'site'}, {'name': 'a'}, {'name': 'b'}])
        v = check_studio(reg, '')['unreg']
        assert v['state'] == 'bad' and 'kitterastudio/b' in v['why'], v
    finally:
        http = real
    print('selftest ok')


def main():
    with open(REG_PATH, encoding='utf-8') as f:
        reg = json.load(f)
    studio_icon = read(reg['studio'].get('logo_file') or 'icon.svg')
    status = build(reg, read('index.html'), read('admin/index.html'), read('db/games_admin.sql'), studio_icon)
    old = {}
    try:
        with open(OUT_PATH, encoding='utf-8') as f:
            old = json.load(f)
    except (OSError, ValueError):
        pass
    if old.get('games') == status:
        print('Өөрчлөлтгүй.')
        return
    import datetime
    now = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).strftime('%Y-%m-%d %H:%M')
    with open(OUT_PATH, 'w', encoding='utf-8') as f:
        json.dump({'changed_at': now, 'games': status}, f, ensure_ascii=False, indent=1)
        f.write('\n')
    print('Шинэчлэгдлээ:', now)


if __name__ == '__main__':
    selftest() if '--selftest' in sys.argv else main()
