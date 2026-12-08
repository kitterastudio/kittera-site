#!/usr/bin/env python3
"""Бүртгэлийг (admin/registry.json) бодит байдалтай тулгаж admin/registry-status.json бичнэ.

Шалгах зүйл тоглоом бүрт:
  repo     репо kitterastudio дор байгаа эсэх (GitHub-аас)
  cname    репогийн CNAME файл бүртгэлийн хаягтай таарч байгаа эсэх
  site     хаяг нээгдэж байгаа эсэх (HTTP 200)
  listed   kittera.com-ын тоглоомын жагсаалтад байгаа эсэх (index.html)
  admin    админы статистикт байгаа эсэх (admin/index.html + db/games_admin.sql)
  metrics  5 хэмжүүр бичдэг эсэх (бүртгэлээс)
  social   сошиал хаяг бүртгэгдсэн эсэх (бүртгэлээс)
  brand    материал бүр өөрийн брэндийн логотой эсэх (бүртгэлээс)

Сүлжээгээр шалгаж чадаагүй бол «unknown» гэж бичнэ, худал «ok» эсвэл «bad» БИШ.
Ажиллуулах: python3 tools/registry_check.py  (GITHUB_TOKEN байвал GitHub-ийн хязгаар өндөр)
Сүлжээгүй турших: python3 tools/registry_check.py --offline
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


def check_game(g, index_html, admin_html, admin_sql):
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

    miss = [m for m in METRICS if m not in g.get('metrics', [])]
    out['metrics'] = res('ok', '5 хэмжүүр бичигддэг.') if not miss else res('bad', '%d хэмжүүр дутуу.' % len(miss))

    out['social'] = res('ok', '%d хаяг.' % len(g['social'])) if g.get('social') else res('info', 'Сошиал хаяг бүртгэгдээгүй.')

    wrong = [m['name'] for m in g.get('materials', []) if m.get('logo') != g['key']]
    out['brand'] = res('ok', 'Материал бүр өөрийн логотой.') if not wrong else res('bad', 'Өөр брэндийн логотой: ' + '; '.join(wrong))
    return out


def build(reg, index_html, admin_html, admin_sql):
    return {g['key']: check_game(g, index_html, admin_html, admin_sql) for g in reg['games']}


def main():
    with open(REG_PATH, encoding='utf-8') as f:
        reg = json.load(f)
    status = build(reg, read('index.html'), read('admin/index.html'), read('db/games_admin.sql'))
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
    main()
