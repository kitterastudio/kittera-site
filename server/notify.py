#!/usr/bin/env python3
"""
Kittera серверийн мэдэгдэл (2026-12-18): асуудлыг hello@kittera.com руу имэйлээр (Resend). Mac шаардлагагүй.
Эх нь kittera-site/server/notify.py: сервер tools/server_sync.py-аар /opt/games/bin/notify.py болгон суулгана.
healthcheck.sh 5 минут тутам дуудна (эзний Mac-ийн ~/.kittera/watch.sh, launchd com.kittera.watch-ийн оронд).

Үргэлжилдэг асуудал (засагдтал): healthcheck-ийн дүн (/opt/kittera-status), гадны нөөц 36 цагаас хуучирсан.
  Шинэ асуудал гармагц нэг имэйл, үргэлжилбэл 12 цаг тутам сануулга, бүгд засагдвал «хэвийн боллоо».
Нэг удаагийн үйл явдал: серверт хүргэлт унасан, зөвшөөрөл хүлээж буй (ops_deploy_log), бүтцийн шалгалтын шинэ «засах»
  (kittera.com/admin/registry-status.json, 30 минутад нэг). Тус бүрийг нэг л удаа.
Имэйл явуулж чадаагүй бол төлөвийг хадгалахгүй: дараагийн удаа дахин оролдоно.
Сервер бүхэлдээ унавал энэ скрипт ч ажиллахгүй: тэрийг GitHub-ийн .github/workflows/uptime.yml гаднаас барина.

  notify.py --test        туршилтын имэйл, Resend-ийн id-г хэвлэнэ
  notify.py --check <id>  тэр имэйл хүрсэн эсэх (Resend-ийн last_event)
  notify.py --selftest    дүрмийн тест
"""
import calendar
import hashlib
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request

TO = 'hello@kittera.com'
FROM = 'Kittera сервер <noreply@kittera.com>'
KEY = '/opt/games/push/resend.key'
STATE = '/var/lib/kittera/notify.json'
STATUS = '/opt/kittera-status'
OFFSITE = '/var/lib/kittera/offsite-last'
REGISTRY = 'https://kittera.com/admin/registry-status.json'
REMIND = 12 * 3600
OFFSITE_MAX = 36 * 3600
REGISTRY_EVERY = 1800
PSQL = ['docker', 'compose', '-f', '/opt/games/docker-compose.yml', 'exec', '-T', 'db',
        'psql', '-X', '-q', '-A', '-t', '-F', '\x1f', '-R', '\x1e', '-U', 'games', '-d', 'games']
MORE = 'Дэлгэрэнгүй: POST https://api.kittera.com/rpc/ops_status, серверийн /var/log/kittera-*.log'


# ───────────────────────── цэвэр дүрэм ─────────────────────────

def ongoing(status_text, offsite_text, now):
    """Үргэлжилж буй асуудлын жагсаалт (засагдтал давтагдана)."""
    probs = []
    lines = [ln.strip() for ln in (status_text or '').split('\n') if ln.strip()]
    if lines and lines[0].startswith('trouble'):
        probs += [ln for ln in lines[1:] if not ln.startswith('healed:')]
    if offsite_text is None:
        probs.append('гадны нөөц (kitterastudio/kittera-backups) хараахан хийгдээгүй')
    else:
        try:
            t = calendar.timegm(time.strptime(offsite_text.split()[0], '%Y-%m-%dT%H:%M:%SZ'))
        except (ValueError, IndexError):
            t = 0
        if now - t > OFFSITE_MAX:
            probs.append('гадны нөөц %d цаг шинэчлэгдээгүй (kitterastudio/kittera-backups)' % ((now - t) // 3600))
    return probs


def healed(status_text):
    return [ln.strip()[len('healed:'):].strip() for ln in (status_text or '').split('\n') if ln.strip().startswith('healed:')]


def registry_bad(doc):
    bad = []
    for game, checks in sorted((doc.get('games') or {}).items()):
        for k, v in sorted((checks or {}).items()):
            if isinstance(v, dict) and v.get('state') == 'bad':
                bad.append('%s:%s' % (game, k))
    return bad


def deploy_line(r):
    _id, repo, sha, pr, path, status, detail = r
    word = {'failed': 'УНАСАН', 'held': 'зөвшөөрөл хүлээж байна', 'expired': 'хугацаа дуусч хэрэглэгдээгүй'}.get(status, status)
    where = '%s %s (%s%s)' % (repo, path, sha, ', PR #' + pr if pr else '')
    return '%s: %s. %s' % (where, word, detail)


def compose(st, probs, now, deploys, reg_new, heal):
    """(subject, text, new_state) эсвэл None (явуулах зүйлгүй)."""
    prev = st.get('problems') or []
    new_probs = [p for p in probs if p not in prev]
    parts, subject = [], None
    if probs and (new_probs or now - st.get('sent_at', 0) >= REMIND):
        subject = 'Kittera сервер: асуудал гарлаа' if new_probs else 'Kittera сервер: асуудал үргэлжилж байна'
        parts.append('Асуудал:\n' + '\n'.join('- ' + p for p in probs))
        if heal:
            parts.append('Сервер өөрөө: ' + ', '.join(heal))
    elif not probs and prev:
        subject = 'Kittera сервер: хэвийн боллоо'
        parts.append('Өмнөх асуудал засагдсан:\n' + '\n'.join('- ' + p for p in prev))
    if deploys:
        subject = subject or ('Kittera: серверт хүргэлт унасан' if any(r[5] == 'failed' for r in deploys)
                              else 'Kittera: серверт хүргэх зөвшөөрөл хүлээж байна')
        parts.append('Серверт хүргэлт (GitHub → сервер):\n' + '\n'.join('- ' + deploy_line(r) for r in deploys))
    if reg_new:
        subject = subject or 'Kittera: бүтцийн шалгалтад шинэ засах зүйл'
        parts.append('Бүтцийн шалгалт: шинэ засах зүйл (%s). https://kittera.com/admin/structure.html' % ', '.join(reg_new))
    if not subject:
        return None
    new_st = dict(st)
    if probs and (new_probs or now - st.get('sent_at', 0) >= REMIND):
        new_st['sent_at'] = now
    new_st['problems'] = probs
    return subject, '\n\n'.join(parts + [MORE]), new_st


# ───────────────────────── сервер ─────────────────────────

def read(path):
    try:
        with open(path) as f:
            return f.read()
    except FileNotFoundError:
        return None


def sql(q):
    r = subprocess.run(PSQL, input=q.encode(), capture_output=True, timeout=60)
    if r.returncode:
        raise RuntimeError(r.stderr.decode(errors='replace')[-200:])
    return [rec.split('\x1f') for rec in r.stdout.decode(errors='replace').split('\x1e') if rec.strip()]


def send(subject, text):
    key = (read(KEY) or '').strip()
    if not key:
        raise RuntimeError('Resend түлхүүр алга: ' + KEY)
    idem = hashlib.sha256((subject + text + str(int(time.time() // 300))).encode()).hexdigest()[:40]
    req = urllib.request.Request('https://api.resend.com/emails', method='POST',
                                 data=json.dumps({'from': FROM, 'to': [TO], 'subject': subject, 'text': text}).encode(),
                                 headers={'Authorization': 'Bearer ' + key, 'Content-Type': 'application/json',
                                          'Idempotency-Key': idem, 'User-Agent': 'kittera-notify'})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r).get('id')


def check(mid):
    key = (read(KEY) or '').strip()
    req = urllib.request.Request('https://api.resend.com/emails/' + mid, headers={'Authorization': 'Bearer ' + key,
                                                                                  'User-Agent': 'kittera-notify'})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.load(r)
    return {k: d.get(k) for k in ('to', 'subject', 'last_event', 'created_at')}


def save(st):
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    tmp = STATE + '.tmp'
    with open(tmp, 'w') as f:
        json.dump(st, f, ensure_ascii=False, indent=1)
    os.replace(tmp, STATE)


def run():
    now = time.time()
    st = json.loads(read(STATE) or '{}')
    status = read(STATUS) or ''
    probs = ongoing(status, read(OFFSITE), now)

    deploys = []
    try:
        if 'deploy_seen' not in st:
            st['deploy_seen'] = int(sql('select coalesce(max(id), 0) from ops_deploy_log;')[0][0])
        deploys = sql("select id, repo, left(sha, 7), coalesce(pr, ''), file, status, coalesce(detail, '') from ops_deploy_log "
                      "where id > %d and status in ('failed', 'held', 'expired') order by id limit 30;" % st['deploy_seen'])
        mx = sql('select coalesce(max(id), 0) from ops_deploy_log;')[0][0]
    except (RuntimeError, subprocess.TimeoutExpired, IndexError, ValueError) as e:
        print(time.strftime('%F %T'), 'ops_deploy_log уншиж чадсангүй:', e, flush=True)
        mx = None

    reg_new, reg_bad = [], None
    if now - st.get('registry_at', 0) >= REGISTRY_EVERY:
        try:
            with urllib.request.urlopen(urllib.request.Request(REGISTRY + '?t=%d' % now, headers={'User-Agent': 'kittera-notify'}),
                                        timeout=20) as r:
                reg_bad = registry_bad(json.load(r))
            seen = st.get('registry_seen')
            reg_new = [b for b in reg_bad if seen is not None and b not in seen]
        except (urllib.error.URLError, OSError, ValueError) as e:
            print(time.strftime('%F %T'), 'бүтцийн шалгалтыг уншиж чадсангүй:', e, flush=True)

    msg = compose(st, probs, now, deploys, reg_new, healed(status))
    new_st = msg[2] if msg else dict(st, problems=probs)
    if msg:
        mid = send(msg[0], msg[1])       # унавал төлөв хадгалахгүй (дараа дахин)
        print(time.strftime('%F %T'), 'имэйл', mid, msg[0], flush=True)
    if mx is not None:
        new_st['deploy_seen'] = int(mx)
    if reg_bad is not None:
        new_st['registry_seen'] = reg_bad
        new_st['registry_at'] = now
    save(new_st)


def selftest():
    now = 1_800_000_000
    fresh = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now - 3600))
    old = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(now - 40 * 3600))
    assert ongoing('ok 2026-12-18T00:00:00Z\n', fresh + ' x', now) == []
    assert ongoing('trouble x\ndb контейнер зогссон байсан\nhealed: db-г дахин асаалаа\n', fresh, now) == ['db контейнер зогссон байсан']
    assert healed('trouble x\na\nhealed: db-г дахин асаалаа\n') == ['db-г дахин асаалаа']
    assert ongoing('ok', None, now) == ['гадны нөөц (kitterastudio/kittera-backups) хараахан хийгдээгүй']
    assert ongoing('ok', old + ' games-x', now) == ['гадны нөөц 40 цаг шинэчлэгдээгүй (kitterastudio/kittera-backups)']
    assert ongoing('ok', 'эвдэрсэн', now)[0].startswith('гадны нөөц')

    assert registry_bad({'games': {'a': {'x': {'state': 'bad'}, 'y': {'state': 'ok'}}, 'b': {'z': {'state': 'bad'}}}}) == ['a:x', 'b:z']
    assert registry_bad({}) == []

    assert compose({}, [], now, [], [], []) is None
    s, t, st = compose({}, ['диск 90% дүүрсэн'], now, [], [], [])
    assert s == 'Kittera сервер: асуудал гарлаа' and 'диск 90%' in t and st['sent_at'] == now
    assert compose(st, ['диск 90% дүүрсэн'], now + 600, [], [], []) is None                 # давтахгүй
    s, _, _ = compose(st, ['диск 90% дүүрсэн'], now + REMIND, [], [], [])
    assert s == 'Kittera сервер: асуудал үргэлжилж байна'
    s, t, st2 = compose(st, [], now + 900, [], [], [])
    assert s == 'Kittera сервер: хэвийн боллоо' and 'диск 90%' in t and st2['problems'] == []
    s, _, _ = compose(st, ['диск 90% дүүрсэн', 'нөөц огт алга'], now + 900, [], [], [])
    assert s == 'Kittera сервер: асуудал гарлаа'                                            # шинэ асуудал нэмэгдвэл шууд
    row = ['5', 'twofess', 'abc1234', '15', 'db/twofess.sql', 'failed', 'ERROR: x']
    s, t, _ = compose({}, [], now, [row], [], [])
    assert s == 'Kittera: серверт хүргэлт унасан' and 'twofess db/twofess.sql (abc1234, PR #15): УНАСАН. ERROR: x' in t
    s, _, _ = compose({}, [], now, [row[:5] + ['held', 'эзэн биш данс']], [], [])
    assert s == 'Kittera: серверт хүргэх зөвшөөрөл хүлээж байна'
    s, t, _ = compose({}, [], now, [], ['meowfess:brand'], [])
    assert s.startswith('Kittera: бүтцийн') and 'meowfess:brand' in t
    assert '—' not in t and '–' not in t
    print('selftest ok')


def main(argv):
    if '--selftest' in argv:
        selftest()
        return 0
    if '--test' in argv:
        mid = send('Kittera сервер: туршилтын мэдэгдэл',
                   'Энэ бол туршилт. Kittera-гийн сервер (api.kittera.com) асуудал гармагц энэ хаяг руу өөрөө имэйл явуулна; '
                   'эзний Mac асаалттай байх шаардлагагүй.\n\n' + MORE)
        print(mid)
        return 0
    if '--check' in argv:
        print(json.dumps(check(argv[argv.index('--check') + 1]), ensure_ascii=False))
        return 0
    run()
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
