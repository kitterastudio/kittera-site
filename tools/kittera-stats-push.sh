#!/bin/bash
# Сервер дээр cron-оор цаг тутам (2026-12-17, CEO «Windsor хэрэггүй»): маркетингийн статистикийг (mkt.py export)
# хаалттай kitterastudio/kittera-stats репод stats/latest.json болгон push хийнэ, ингэснээр Claude серверт нэвтрэхгүйгээр уншина.
# Өгөгдөл өөрчлөгдөөгүй бол commit хийхгүй (гаралт тогтмол). Git түүх = өдөр бүрийн агшин зураг.
# Түлхүүр /root/.ssh/kittera-stats (зөвхөн тэр репод бичих эрхтэй deploy key). Нууц үг, токен файлд ОРОХГҮЙ.
# Серверт server_sync.py хүргэнэ (/opt/games/bin/), cron нь server/cron. Түлхүүрийг нэг удаа tools/stats_setup.sh-ээр.
# ⚠ HOST_FILES-д шинэ файл нэмэхэд серверийн ХУУЧИН server_sync тэр файлыг танихгүй: дараагийн commit-оор файлыг дахин хөндөж хүргэнэ.
# Үүлэн Claude: ~/kittera/kittera-stats/stats/latest.json (`kittera-sync` татна; posts, daily, followers, monthly).
set -euo pipefail
exec 9>/tmp/kittera-stats.lock; flock -n 9 || exit 0
G=/opt/games; D=$G/kittera-stats; K=/root/.ssh/kittera-stats
REPO=${STATS_REPO:-git@github.com:kitterastudio/kittera-stats.git}
[ -f $K ] || { echo "$(date -Is) түлхүүр алга, tools/stats_setup.sh"; exit 0; }
export GIT_SSH_COMMAND="ssh -i $K -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
if [ ! -d $D/.git ]; then
  git init -q $D && git -C $D remote add origin "$REPO"
fi
cd $D
git fetch -q origin main 2>/dev/null && git checkout -q -B main origin/main || git checkout -q -B main
mkdir -p stats
(cd $G && docker compose run --rm -T --entrypoint python mkt mkt.py export) > stats/latest.json.tmp
[ -s stats/latest.json.tmp ] && head -c1 stats/latest.json.tmp | grep -q '{' || { echo "$(date -Is) export хоосон"; rm -f stats/latest.json.tmp; exit 1; }
mv stats/latest.json.tmp stats/latest.json
git add stats/latest.json
git diff --cached --quiet && exit 0
git -c user.name=Kittera -c user.email=noreply@kittera.com commit -qm "stats $(date -u '+%F %H:%M')"
git push -q origin main
echo "$(date -Is) stats push ok"
