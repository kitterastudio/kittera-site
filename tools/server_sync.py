#!/usr/bin/env python3
"""
Kittera-гийн серверт GitHub-аас хүргэх (2026-12-18). Mac шаардлагагүй.

Сервер (api.kittera.com) cron-оор 5 минут тутам ажиллуулна (/etc/cron.d/kittera, эх нь server/cron).
Нийтийн 3 репогийн main салбарыг ӨӨРӨӨ татаж, нэгтгэсэн өөрчлөлтийг хэрэглэнэ:

  db/*.sql      өөрчлөгдсөн файлыг Postgres-д НЭГ транзакцаар (meowfess → twofess → kittera-site; репо бүрийн FIRST эхэлж).
                *_test.sql, *_backfill.sql автоматаар ажиллахгүй. PR-ын тайлбарт `db-apply: db/x.sql` гэвэл ажиллана
                (өөрчлөгдөөгүй файлыг дахин ажиллуулахад ч). *_test.sql нь `begin … rollback` дотор (юу ч үлдээхгүй) → tested/failed.
  mkt/          (kittera-site) *.py, *.json, Dockerfile-ийг /opt/games/mkt/ руу хуулж mkt-г дахин build.
  media-inbox/  (kittera-site) mp4/jpg-г /opt/games/media/uploads/ руу (mp4-д нүүр зураггүй бол гаргана).
  HOST_FILES    (kittera-site) серверийн скрипт, cron, энэ файл өөрөө.

Хамгаалалт:
  - Зөвхөн итгэлтэй дансны (TRUSTED) PR эсвэл push. Өөр дансных бол зөвшөөрөл хүлээнэ.
  - Дата устгах SQL нэмэгдсэн бол (delete from, truncate, drop table/column/schema) зөвшөөрөл хүлээнэ.
  - Зөвшөөрөл = APPROVERS (зөвхөн kitterastudio) тэр PR (PR-гүй бол commit) дээр `kittera-approve <sha7>` сэтгэгдэл бичнэ.
    sha7 = ops_status-ийн held мөрийн sha. Хүлээж буй файлыг дараагийн өөрчлөлт ч бас хүлээнэ (тойрохгүй).
Үр дүн: DB-ийн ops_deploy_log, нийтэд `POST https://api.kittera.com/rpc/ops_status` (лог + серверийн хяналт).
SQL унасан ч дараагийн өөрчлөлтийг хаахгүй: бүртгээд цааш явна, server/notify.py имэйлээр хэлнэ.

  python3 tools/server_sync.py --selftest      дүрмийн тест (сүлжээ, docker хэрэггүй)
  python3 tools/server_sync.py --dry-run       юу хийхийг хэвлэнэ, юу ч хөндөхгүй (KITTERA_SYNC_DIR=/tmp/x-тэй)
  python3 tools/server_sync.py --install [--baseline repo=sha,...]   нэг удаа: ops.sql + серверийн файлуудыг суулгана
  python3 tools/server_sync.py --status        хүлээж буй зүйлс
"""
import fcntl
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

ORG = 'kitterastudio'
# Үүлэн Claude = «Kittera» орчны тусдаа түлхүүр (kitterastudio, зөвхөн 3 репо, 2026-12-19). Commit-ийн зохиогч Kittera байхыг
# репо бүрийн .github/workflows/author.yml + main-ийн ruleset шаардана.
TRUSTED = {'kitterastudio'}                   # PR-ыг нь шууд хэрэглэнэ
APPROVERS = {'kitterastudio'}                 # дата устгах SQL-ийг зөвшөөрнө (үүлэн сессийн GitHub API нь өөр данс тул өөрөө зөвшөөрч чадахгүй)
# Дараалал чухал: тоглоомын хүснэгт эхэлж, удирдлага (бусдын хүснэгтийг уншдаг) сүүлд.
REPOS = [
    ('meowfess', ['db/helchih_plays.sql']),
    ('twofess', ['db/twofess.sql']),
    ('kittera-site', ['db/ops.sql', 'db/games_admin.sql']),
]
ROOT = os.environ.get('KITTERA_ROOT', '')     # зөвхөн туршилтад: серверийн замуудыг түр хавтас руу
APP = ROOT + '/opt/games'
BASE = os.environ.get('KITTERA_SYNC_DIR', '/var/lib/kittera-sync')
COMPOSE = ['docker', 'compose', '-f', APP + '/docker-compose.yml']
PSQL = COMPOSE + ['exec', '-T', 'db', 'psql', '-X', '-q', '-U', 'games', '-d', 'games', '-v', 'ON_ERROR_STOP=1']
if os.environ.get('KITTERA_PSQL'):             # зөвхөн туршилтад (локал Postgres)
    PSQL = os.environ['KITTERA_PSQL'].split()
SKIP_SUFFIX = ('_test.sql', '_backfill.sql')
HOST_FILES = {
    'tools/server_sync.py': ('/opt/games/bin/server_sync.py', 0o755),
    'server/notify.py': ('/opt/games/bin/notify.py', 0o755),
    'server/offsite.sh': ('/opt/games/bin/offsite.sh', 0o755),
    'server/backup.sh': ('/opt/games/backup.sh', 0o755),
    'server/healthcheck.sh': ('/opt/games/healthcheck.sh', 0o755),
    'tools/kittera-stats-push.sh': ('/opt/games/bin/kittera-stats-push.sh', 0o755),
    'server/cron': ('/etc/cron.d/kittera', 0o644),   # ХАМГИЙН СҮҮЛД (HOST_ORDER)
}
HOST_ORDER = list(HOST_FILES)
APPROVE_RE = re.compile(r'kittera-approve\s+([0-9a-f]{7,40})', re.I)
DB_APPLY_RE = re.compile(r'^[ \t>*-]*db-apply:[ \t]*(.+)$', re.M | re.I)
DELETE_RE = re.compile(r'\b(delete\s+from|truncate\b|drop\s+(table|column|schema|database|owned)\b)', re.I)
HOLD_DAYS = 30
APPROVAL_CHECK_EVERY = 900      # зөвшөөрлийг 15 минутад нэг шалгана (GitHub API нэвтрэлтгүй: цагт 60)

DRY = False


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%S%z')


def say(*a):
    print(now(), *a, flush=True)


# ───────────────────────── цэвэр дүрэм (selftest) ─────────────────────────

def classify(repo, path):
    if re.fullmatch(r'db/[^/]+\.sql', path):
        return 'sql'
    if repo != 'kittera-site':
        return None
    if re.fullmatch(r'mkt/([^/]+\.(py|json)|Dockerfile)', path):
        return 'mkt'
    if re.fullmatch(r'media-inbox/[^/]+\.(mp4|jpg)', path):
        return 'media'
    if path in HOST_FILES:
        return 'host'
    return None


def strip_sql_comments(text):
    return '\n'.join(re.sub(r'--.*$', '', ln) for ln in text.split('\n'))


def has_delete(text):
    m = DELETE_RE.search(strip_sql_comments(text))
    return m.group(1) if m else None


def added_lines(diff):
    return '\n'.join(ln[1:] for ln in diff.split('\n') if ln.startswith('+') and not ln.startswith('+++'))


def parse_db_apply(body):
    out = []
    for m in DB_APPLY_RE.finditer(body or ''):
        for p in re.split(r'[\s,]+', m.group(1).strip().strip('`')):
            p = p.strip('`')
            if re.fullmatch(r'db/[^/]+\.sql', p) and p not in out:
                out.append(p)
    return out


def approved_by(comments, sha):
    """APPROVERS дансны `kittera-approve <sha7+>` сэтгэгдэл энэ sha-д таарах уу."""
    for c in comments:
        if (c.get('user') or {}).get('login') not in APPROVERS:
            continue
        for m in APPROVE_RE.finditer(c.get('body') or ''):
            if sha.lower().startswith(m.group(1).lower()):
                return c['user']['login']
    return None


def order_sql(paths, first):
    return sorted(paths, key=lambda p: (first.index(p) if p in first else len(first), p))


def short_error(out):
    """psql-ийн гаралтаас зөвхөн ERROR мөр (DETAIL-д мөрийн утга, хүний мэдээлэл гарч болно)."""
    lines = [ln for ln in out.split('\n') if 'ERROR:' in ln or 'FATAL:' in ln] or [ln for ln in out.split('\n') if ln.strip()][-1:]
    txt = ' | '.join(ln.strip() for ln in lines[:3])
    txt = re.sub(r'\(([^()]*)\)=\(([^()]*)\)', r'(\1)=(…)', txt)
    return txt[:400]


def cron_ok(text):
    """Cron файл энэ скриптийг дуудсаар байх ёстой: эс бөгөөс сервер өөрийгөө шинэчлэх замгүй болно."""
    lines = [ln for ln in text.split('\n') if ln.strip() and not ln.lstrip().startswith('#')]
    return text.endswith('\n') and any('/opt/games/bin/server_sync.py' in ln and ln.split()[5:6] == ['root'] for ln in lines)


def merge_hold(old, new):
    if not old:
        return new
    out = dict(old)
    out['sha'] = new['sha']
    out['prs'] = sorted(set(old.get('prs', [])) | set(new.get('prs', [])))
    out['commits'] = list(dict.fromkeys(old.get('commits', []) + new.get('commits', [])))
    out['reasons'] = list(dict.fromkeys(old.get('reasons', []) + new.get('reasons', [])))
    return out


# ───────────────────────── git, GitHub ─────────────────────────

def gdir(repo):
    return f'{BASE}/repos/{repo}.git'


def git(repo, *args, binary=False, check=True):
    r = subprocess.run(['git', '--git-dir', gdir(repo), *args], capture_output=True)
    if check and r.returncode:
        raise RuntimeError(f'git {" ".join(args)}: {r.stderr.decode().strip()}')
    return r.stdout if binary else r.stdout.decode()


def fetch(repo):
    if not os.path.isdir(gdir(repo)):
        os.makedirs(os.path.dirname(gdir(repo)), exist_ok=True)
        subprocess.run(['git', 'init', '-q', '--bare', gdir(repo)], check=True)
        git(repo, 'remote', 'add', 'origin', f'https://github.com/{ORG}/{repo}.git')
    git(repo, 'fetch', '-q', 'origin', '+refs/heads/main:refs/heads/main')
    return git(repo, 'rev-parse', 'main').strip()


def exists(repo, sha):
    return subprocess.run(['git', '--git-dir', gdir(repo), 'cat-file', '-e', sha + '^{commit}'], capture_output=True).returncode == 0


def is_ancestor(repo, a, b):
    return subprocess.run(['git', '--git-dir', gdir(repo), 'merge-base', '--is-ancestor', a, b], capture_output=True).returncode == 0


def show(repo, sha, path):
    r = subprocess.run(['git', '--git-dir', gdir(repo), 'show', f'{sha}:{path}'], capture_output=True)
    return r.stdout if r.returncode == 0 else None


def changed(repo, sha):
    parents = git(repo, 'rev-list', '--parents', '-n', '1', sha).split()[1:]
    if not parents:
        return [p for p in git(repo, 'ls-tree', '-r', '--name-only', sha).split('\n') if p]
    return [p for p in git(repo, 'diff', '--name-only', parents[0], sha).split('\n') if p]


def gh(path):
    req = urllib.request.Request(f'https://api.github.com/repos/{ORG}/{path}', headers={
        'Accept': 'application/vnd.github+json', 'User-Agent': 'kittera-server-sync', 'X-GitHub-Api-Version': '2022-11-28'})
    if os.environ.get('GITHUB_TOKEN'):          # серверт БАЙХГҮЙ (нийтийн репо); зөвхөн туршилтад
        req.add_header('Authorization', 'Bearer ' + os.environ['GITHUB_TOKEN'])
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.load(r)


def merged_prs(repo):
    return [p for p in gh(f'{repo}/pulls?state=closed&base=main&sort=updated&direction=desc&per_page=100')
            if p.get('merged_at') and p.get('merge_commit_sha')]


def push_events(repo):
    evs = gh(f'{repo}/events?per_page=100')
    return [e for e in evs if e.get('type') == 'PushEvent' and (e.get('payload') or {}).get('ref') == 'refs/heads/main']


def push_actor(repo, sha, events):
    for e in events:
        p = e['payload']
        head, before = p.get('head'), p.get('before')
        if head and is_ancestor(repo, sha, head) and not (before and is_ancestor(repo, sha, before)):
            return (e.get('actor') or {}).get('login')
    return None


# ───────────────────────── сервер дээрх үйлдэл ─────────────────────────

def psql(sql, single=True, variables=None, flags=()):
    cmd = list(PSQL) + (['--single-transaction'] if single else []) + list(flags)
    for k, v in (variables or {}).items():
        cmd += ['-v', f'{k}={v}']
    try:
        r = subprocess.run(cmd, input=sql if isinstance(sql, bytes) else sql.encode(), capture_output=True, timeout=600)
    except subprocess.TimeoutExpired:
        return False, 'ERROR: 10 минутад дууссангүй (timeout)'
    return r.returncode == 0, (r.stdout + r.stderr).decode(errors='replace')


def db_ok():
    ok, _ = psql('select 1;', single=False)
    return ok


def log(repo, sha, pr, path, kind, status, detail=''):
    say(f'{status:8} {repo}:{path} {sha[:7]} {("#" + str(pr)) if pr else ""} {detail}'.rstrip())
    if DRY:
        return
    ok, out = psql("insert into ops_deploy_log (repo, sha, pr, file, kind, status, detail) "
                   "values (:'repo', :'sha', nullif(:'pr', ''), :'file', :'kind', :'status', nullif(:'detail', ''));",
                   single=False, variables={'repo': repo, 'sha': sha, 'pr': str(pr or ''), 'file': path, 'kind': kind,
                                            'status': status, 'detail': detail[:2000]})
    if not ok:
        say('  (ops_deploy_log-д бичиж чадсангүй)', short_error(out))


def write_file(dest, data, mode):
    os.makedirs(os.path.dirname(dest), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(dest), prefix='.sync-')
    with os.fdopen(fd, 'wb') as f:
        f.write(data)
    os.chmod(tmp, mode)
    os.replace(tmp, dest)


def apply_sql(repo, sha, path, pr, note=''):
    data = show(repo, sha, path)
    if data is None:
        return
    test = path.endswith('_test.sql')
    if DRY:
        return log(repo, sha, pr, path, 'sql', 'tested' if test else 'applied', '(dry-run) ' + note)
    if test:   # тест ЮУ Ч ҮЛДЭЭХГҮЙ: begin … rollback дотор (файл өөрөө commit хийхгүй байх ёстой)
        ok, out = psql(b'begin;\n' + data + b'\nrollback;\n', single=False)
        return log(repo, sha, pr, path, 'sql', 'tested' if ok else 'failed', note if ok else short_error(out))
    ok, out = psql(data)
    log(repo, sha, pr, path, 'sql', 'applied' if ok else 'failed', note if ok else short_error(out))


def apply_host(sha, path, pr, note=''):
    repo = 'kittera-site'
    data = show(repo, sha, path)
    if data is None:
        return
    dest, mode = HOST_FILES[path]
    dest = ROOT + dest
    if path == 'server/cron' and not cron_ok(data.decode(errors='replace')):
        return log(repo, sha, pr, path, 'host', 'failed', 'cron файлд server_sync.py-ийн root мөр алга: суулгаагүй')
    if path == 'tools/server_sync.py' and not DRY:
        with tempfile.NamedTemporaryFile('wb', suffix='.py', delete=False) as f:
            f.write(data)
        r = subprocess.run([sys.executable, f.name, '--selftest'], capture_output=True, timeout=120)
        os.unlink(f.name)
        if r.returncode:
            return log(repo, sha, pr, path, 'host', 'failed', 'selftest унасан: ' + (r.stdout + r.stderr).decode()[-300:])
    if not DRY:
        write_file(dest, data, mode)
    log(repo, sha, pr, path, 'host', 'applied', (note + ' ' if note else '') + '→ ' + dest)


def apply_mkt(sha, paths, pr, note=''):
    repo = 'kittera-site'
    for p in paths:
        data = show(repo, sha, p)
        if data is not None and not DRY:
            write_file(f'{APP}/mkt/{os.path.basename(p)}', data, 0o644)
    ok, out = (True, '') if DRY else (lambda r: (r.returncode == 0, (r.stdout + r.stderr).decode(errors='replace')))(
        subprocess.run(COMPOSE + ['build', '-q', 'mkt'], capture_output=True, timeout=1800))
    for p in paths:
        log(repo, sha, pr, p, 'mkt', 'applied' if ok else 'failed', note if ok else 'build: ' + out[-300:])


def apply_media(sha, path, pr, note=''):
    repo = 'kittera-site'
    data = show(repo, sha, path)
    if data is None:
        return
    name = os.path.basename(path)
    if not DRY:
        write_file(f'{APP}/media/uploads/{name}', data, 0o644)
        if name.endswith('.mp4') and show(repo, sha, path[:-4] + '.jpg') is None:
            subprocess.run(COMPOSE + ['run', '--rm', '-T', '--entrypoint', 'ffmpeg', 'mkt', '-loglevel', 'error', '-y', '-ss', '1',
                                      '-i', f'/media/uploads/{name}', '-frames:v', '1', '-q:v', '3', f'/media/uploads/{name[:-4]}.jpg'],
                           capture_output=True, timeout=300)
    log(repo, sha, pr, path, 'media', 'applied', note)


def apply_items(repo, sha, items, first, note=''):
    """items: {path: {'kind', 'pr'}} нэг репогийн хэрэглэх файлууд (бүгд итгэлтэй)."""
    sql = order_sql([p for p, it in items.items() if it['kind'] == 'sql'], first)
    for p in sql:
        apply_sql(repo, sha, p, items[p]['pr'], note)
    mkt = sorted(p for p, it in items.items() if it['kind'] == 'mkt')
    if mkt:
        apply_mkt(sha, mkt, items[mkt[0]]['pr'], note)
    for p in sorted(p for p, it in items.items() if it['kind'] == 'media'):
        apply_media(sha, p, items[p]['pr'], note)
    for p in [h for h in HOST_ORDER if h in items and items[h]['kind'] == 'host']:
        apply_host(sha, p, items[p]['pr'], note)


# ───────────────────────── гол урсгал ─────────────────────────

def load_state():
    try:
        with open(f'{BASE}/state.json') as f:
            st = json.load(f)
    except FileNotFoundError:
        st = {}
    st.setdefault('synced', {})
    st.setdefault('held', {})
    return st


def save_state(st):
    if DRY:
        return
    write_file(f'{BASE}/state.json', json.dumps(st, ensure_ascii=False, indent=1).encode(), 0o600)


def process(repo, first, old, new, st):
    """old..new-ийг хэрэглэнэ. True = дууссан (synced-ийг ахиулна), False = дараа дахин (GitHub хариугүй г.м.)."""
    commits = [c for c in git(repo, 'rev-list', '--reverse', '--first-parent', f'{old}..{new}').split() if c]
    # GitHub API-д нэвтрэлтгүй (цагт 60): PR-уудыг НЭГ дуудлагаар, PR-гүй push-д events-ийг нэг удаа.
    prs = {p['merge_commit_sha']: p for p in merged_prs(repo)}
    info = {}
    events = None
    for c in commits:
        p = prs.get(c)
        if p:
            who = p['user']['login']
            info[c] = {'prs': [p['number']], 'who': [who], 'trusted': who in TRUSTED, 'bodies': [p.get('body') or '']}
            continue
        # PR-гүй push: зөвхөн репод бичих эрхтэй данс хийж чадна (TRUSTED-ээс өөр бичих эрхтэн байх ёсгүй).
        # Events API хоцордог, дутуу тул зөвхөн «өөр данс push хийсэн» гэж ХАРАГДВАЛ л хүлээлгэнэ.
        if events is None:
            events = push_events(repo)
        actor = push_actor(repo, c, events)
        trusted = actor is None or actor in TRUSTED
        # Үүлэн сесс PR нээдэггүй (түлхүүрээр шууд main): `db-apply:`-г итгэлтэй commit-ийн тайлбараас уншина.
        info[c] = {'prs': [], 'who': [actor or '?'], 'trusted': trusted,
                   'bodies': [git(repo, 'log', '-1', '--format=%B', c)] if trusted else []}

    plan = {}   # path -> {'kind','commits','prs','forced','untrusted'}
    for c in commits:
        for p in changed(repo, c):
            k = classify(repo, p)
            if not k:
                continue
            it = plan.setdefault(p, {'kind': k, 'commits': [], 'prs': [], 'forced': False, 'who': []})
            it['commits'].append(c)
            it['prs'] += info[c]['prs']
            if not info[c]['trusted']:
                it['who'] += info[c]['who']
        for body in info[c]['bodies']:
            for p in parse_db_apply(body):
                it = plan.setdefault(p, {'kind': 'sql', 'commits': [], 'prs': [], 'forced': False, 'who': []})
                it['forced'] = True
                it['commits'].append(c)
                it['prs'] += info[c]['prs']
                if not info[c]['trusted']:
                    it['who'] += info[c]['who']

    todo = {}
    for p, it in plan.items():
        pr = it['prs'][-1] if it['prs'] else None
        if show(repo, new, p) is None:
            continue                                    # устгагдсан файл: юу ч хийхгүй
        if it['kind'] == 'sql' and p.endswith(SKIP_SUFFIX) and not it['forced']:
            log(repo, new, pr, p, 'sql', 'skipped', 'тест/backfill файл: PR-д `db-apply: ' + p + '` гэвэл ажиллана')
            continue
        reasons = []
        if it['who']:
            reasons.append('эзэн биш данс: ' + ', '.join(sorted(set(it['who']))))
        if it['kind'] == 'sql':
            touched = [c for c in it['commits'] if p in changed(repo, c)]
            text = added_lines(git(repo, 'diff', '-U0', old, new, '--', p)) if touched else ''
            if it['forced'] and not touched:
                text = show(repo, new, p).decode(errors='replace')
            d = has_delete(text)
            if d:
                reasons.append('дата устгах SQL (' + d.lower() + ')')
        key = f'{repo}:{p}'
        if key in st['held']:
            reasons.append('өмнөх өөрчлөлт зөвшөөрөл хүлээж байна')
        if reasons:
            h = merge_hold(st['held'].get(key), {'repo': repo, 'file': p, 'kind': it['kind'], 'sha': new,
                                                  'prs': sorted(set(it['prs'])), 'commits': it['commits'],
                                                  'reasons': reasons, 'since': time.time()})
            st['held'][key] = h
            where = ('PR #' + ', #'.join(map(str, h['prs']))) if h['prs'] else ('commit ' + h['commits'][-1][:7])
            log(repo, new, pr, p, it['kind'], 'held', '; '.join(h['reasons']) +
                f'. Зөвшөөрөх: эзэн данс {where} дээр `kittera-approve {new[:7]}`')
            continue
        todo[p] = {'kind': it['kind'], 'pr': pr}
    apply_items(repo, new, todo, first)
    return True


def check_held(st):
    """Зөвшөөрлийг 15 минутад нэг, репо бүрт 1-2 API дуудлагаар (бүх PR-ын сэтгэгдлийг нэг дор): цагт 60-ын хязгаарт багтана."""
    if not st['held']:
        return
    t = time.time()
    first = dict(REPOS)
    comments = {}
    if t - st.get('approvals_at', 0) >= APPROVAL_CHECK_EVERY:
        st['approvals_at'] = t
        for repo in sorted({h['repo'] for h in st['held'].values()}):
            held = [h for h in st['held'].values() if h['repo'] == repo]
            since = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(min(h['since'] for h in held) - 3600))
            try:
                cs = gh(f'{repo}/issues/comments?since={since}&sort=created&direction=desc&per_page=100')
                if any(not h['prs'] for h in held):
                    cs = cs + gh(f'{repo}/comments?per_page=100')
                comments[repo] = cs
            except (urllib.error.URLError, OSError, ValueError) as e:
                say('  зөвшөөрөл шалгаж чадсангүй:', repo, e)
    for key, h in sorted(st['held'].items()):
        who = approved_by(comments[h['repo']], h['sha']) if h['repo'] in comments else None
        if who:
            del st['held'][key]
            apply_items(h['repo'], h['sha'], {h['file']: {'kind': h['kind'], 'pr': (h['prs'] or [None])[-1]}},
                        first[h['repo']], note=f'{who} зөвшөөрсөн')
            save_state(st)
        elif t - h['since'] > HOLD_DAYS * 86400:
            del st['held'][key]
            log(h['repo'], h['sha'], (h['prs'] or [None])[-1], h['file'], h['kind'], 'expired',
                f'{HOLD_DAYS} хоног зөвшөөрөгдөөгүй тул хэрэглэхгүй')
            save_state(st)


def ensure_ops():
    ok, out = psql("select to_regclass('public.ops_deploy_log') is not null;", single=False, flags=('-A', '-t'))
    if ok and out.strip() == 't':
        return
    data = show('kittera-site', 'main', 'db/ops.sql')
    if data is None:
        return
    ok, out = psql(data)
    say('ops.sql суулгав' if ok else 'ops.sql унасан: ' + short_error(out))


def run():
    st = load_state()
    if not DRY and not db_ok():
        say('DB хариу өгөхгүй байна: энэ удаа юу ч хийхгүй')
        return 1
    heads = {}
    for repo, _ in REPOS:
        try:
            heads[repo] = fetch(repo)
        except (RuntimeError, OSError) as e:
            say(f'fetch   {repo}: {e}')
    if not DRY:
        ensure_ops()
    for repo, first in REPOS:
        new = heads.get(repo)
        if not new:
            continue
        old = st['synced'].get(repo)
        if old and exists(repo, old):
            old = git(repo, 'rev-parse', old).strip()
        if old == new:
            continue
        if not old or not exists(repo, old):
            st['synced'][repo] = new
            log(repo, new, None, '-', 'repo', 'baseline', 'эхлэл: үүнээс хойшхи өөрчлөлтийг хэрэглэнэ')
            save_state(st)
            continue
        say(f'range   {repo} {old[:7]}..{new[:7]}')
        held = json.loads(json.dumps(st['held']))
        try:
            done = process(repo, first, old, new, st)
        except (urllib.error.URLError, OSError, ValueError, KeyError, RuntimeError) as e:
            say(f'  GitHub/сүлжээ/git: {e}; дараа дахин')
            st['held'] = held
            done = False
        if done:
            st['synced'][repo] = new
        save_state(st)
    check_held(st)
    save_state(st)
    return 0


def install(baseline):
    """Нэг удаа: репо татаж эхлэлийг тогтооно, ops.sql ба HOST_FILES-ийг main-аас суулгана."""
    st = load_state()
    for repo, _ in REPOS:
        head = fetch(repo)
        st['synced'][repo] = baseline.get(repo) or st['synced'].get(repo) or head
    save_state(st)
    sha = git('kittera-site', 'rev-parse', 'main').strip()
    apply_items('kittera-site', sha, {'db/ops.sql': {'kind': 'sql', 'pr': None}}, dict(REPOS)['kittera-site'], note='суулгалт')
    apply_items('kittera-site', sha, {p: {'kind': 'host', 'pr': None} for p in HOST_ORDER}, [], note='суулгалт')
    say('суулгалт дууслаа:', json.dumps(st['synced']))


# ───────────────────────── selftest ─────────────────────────

def selftest():
    assert classify('twofess', 'db/twofess.sql') == 'sql'
    assert classify('twofess', 'mkt/mkt.py') is None
    assert classify('kittera-site', 'mkt/mkt.py') == 'mkt'
    assert classify('kittera-site', 'mkt/music.json') == 'mkt'
    assert classify('kittera-site', 'mkt/Dockerfile') == 'mkt'
    assert classify('kittera-site', 'mkt/music/a.mp3') is None
    assert classify('kittera-site', 'media-inbox/a.mp4') == 'media'
    assert classify('kittera-site', 'server/cron') == 'host'
    assert classify('kittera-site', 'tools/server_sync.py') == 'host'
    assert classify('kittera-site', 'db/sub/x.sql') is None
    assert classify('meowfess', 'index.html') is None

    assert has_delete('delete from tf_push where id = 1;') == 'delete from'
    assert has_delete('  DELETE\n FROM x') == 'DELETE\n FROM'
    assert has_delete('truncate helchih_plays;') == 'truncate'
    assert has_delete('alter table x drop column y;') == 'drop column'
    assert has_delete('drop table if exists x;') == 'drop table'
    assert has_delete('drop function if exists f(json);') is None
    assert has_delete('-- delete from x гэж бүү бич') is None
    assert has_delete("create or replace function f() returns void as $$ select 1 $$;") is None
    assert has_delete('drop tablespace x') is None
    diff = '--- a/db/x.sql\n+++ b/db/x.sql\n@@ -1 +1 @@\n-delete from old;\n+select 1;\n+-- truncate гэж бичээгүй\n'
    assert has_delete(added_lines(diff)) is None
    assert has_delete(added_lines('+++ b/x\n+  delete from t where false;\n')) == 'delete from'

    assert parse_db_apply('Тайлбар\n\ndb-apply: db/a.sql\n- db-apply: `db/b_backfill.sql`, db/c.sql\ndb-apply: ../x.sql\n') == \
        ['db/a.sql', 'db/b_backfill.sql', 'db/c.sql']
    assert parse_db_apply(None) == []
    assert parse_db_apply('db-apply db/a.sql') == []

    sha = 'abcdef1234567890'
    ok = [{'user': {'login': 'kitterastudio'}, 'body': 'шалгасан\nkittera-approve abcdef1'}]
    assert approved_by(ok, sha) == 'kitterastudio'
    assert approved_by([{'user': {'login': 'someone-else'}, 'body': 'kittera-approve abcdef1'}], sha) is None   # зөвшөөрөгч биш
    assert TRUSTED == {'kitterastudio'} and APPROVERS == {'kitterastudio'}
    assert approved_by([{'user': {'login': 'kitterastudio'}, 'body': 'kittera-approve abcdef2'}], sha) is None
    assert approved_by([{'user': {'login': 'kitterastudio'}, 'body': 'kittera-approve abc'}], sha) is None
    assert approved_by([{'user': None, 'body': 'kittera-approve abcdef1'}], sha) is None

    assert order_sql(['db/z.sql', 'db/games_admin.sql', 'db/a.sql', 'db/ops.sql'], ['db/ops.sql', 'db/games_admin.sql']) == \
        ['db/ops.sql', 'db/games_admin.sql', 'db/a.sql', 'db/z.sql']

    e = short_error('psql:<stdin>:12: ERROR:  duplicate key value violates unique constraint "u"\n'
                    'DETAIL:  Key (email)=(a@b.cd) already exists.\n')
    assert 'ERROR' in e and 'a@b.cd' not in e and 'DETAIL' not in e
    assert 'a@b.cd' not in short_error('ERROR: x Key (email)=(a@b.cd)')

    good = '# x\n*/5 * * * * root /usr/bin/python3 /opt/games/bin/server_sync.py >> /var/log/kittera-sync.log 2>&1\n'
    assert cron_ok(good)
    assert not cron_ok(good.rstrip('\n'))
    assert not cron_ok('# /opt/games/bin/server_sync.py\n')
    assert not cron_ok('*/5 * * * * /usr/bin/python3 /opt/games/bin/server_sync.py\n')   # user талбаргүй
    cron = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'server', 'cron')
    if os.path.exists(cron):                      # репод л байна (серверт суулгасан хуулбарт байхгүй)
        with open(cron) as f:
            assert cron_ok(f.read()), 'server/cron'

    h = merge_hold({'sha': 'a', 'prs': [1], 'commits': ['a'], 'reasons': ['x'], 'since': 1},
                   {'sha': 'b', 'prs': [2], 'commits': ['b'], 'reasons': ['y'], 'since': 9})
    assert h['sha'] == 'b' and h['prs'] == [1, 2] and h['reasons'] == ['x', 'y'] and h['since'] == 1

    assert HOST_ORDER[-1] == 'server/cron'
    assert all(classify('kittera-site', p) == 'host' for p in HOST_FILES)
    print('selftest ok')


def main(argv):
    global DRY
    if '--selftest' in argv:
        selftest()
        return 0
    DRY = '--dry-run' in argv
    os.makedirs(BASE, exist_ok=True)
    lock = open(f'{BASE}/.lock', 'w')
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
    if '--status' in argv:
        st = load_state()
        print(json.dumps({'synced': st['synced'], 'held': st['held']}, ensure_ascii=False, indent=1))
        return 0
    if '--install' in argv:
        base = {}
        if '--baseline' in argv:
            for kv in argv[argv.index('--baseline') + 1].split(','):
                k, v = kv.split('=')
                base[k] = v
        install(base)
        return 0
    if DRY and '--baseline' in argv:
        st = load_state()
        for kv in argv[argv.index('--baseline') + 1].split(','):
            k, v = kv.split('=')
            st['synced'][k] = v
        DRY = False
        save_state(st)
        DRY = True
    return run()


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
