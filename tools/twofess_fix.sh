#!/bin/bash
# 2026-12-16 CEO «Чи бичлэг нийтлээгүй байна»: Ноосон бөмбөгийг ОДОО нийтэлж, шалтгааныг хэвлэнэ. Давтахад аюулгүй.
set -uo pipefail
K=~/.ssh/kittera; H=root@api.kittera.com; D=/tmp/ks
S() { ssh -i "$K" "$H" "$@"; }
Q() { echo "$1;" | S 'cd /opt/games && docker compose exec -T db psql -U games -d games'; }
ROWS="select id, status, to_char(scheduled_at at time zone 'Asia/Ulaanbaatar','MM-DD HH24:MI') ub, left(coalesce(error,''),120) err, channels from mkt_posts where meta->>'batch'='tf5-1216' order by scheduled_at"
echo "== Өмнө"; Q "$ROWS"
echo "== Автомат шинэчлэлт"; S 'ls /etc/cron.d/kittera-site-sync /opt/games/kittera-sync.sh 2>&1; cat /opt/games/.kittera-site-synced 2>&1; tail -15 /var/log/kittera-sync.log 2>&1'
# Автомат шинэчлэлтийг (суугаагүй бол) суулгана; суусан бол тэмдэглэгээг хөндөхгүй
scp -q -i "$K" $D/tools/kittera-sync.sh $H:/opt/games/kittera-sync.sh
S 'chmod +x /opt/games/kittera-sync.sh; command -v git >/dev/null || (apt-get update -qq && apt-get install -y -qq git)
   [ -d /opt/games/kittera-site/.git ] || git clone -q https://github.com/kitterastudio/kittera-site.git /opt/games/kittera-site
   echo "*/10 * * * * root /opt/games/kittera-sync.sh >> /var/log/kittera-sync.log 2>&1" > /etc/cron.d/kittera-site-sync'
# Шинэ mkt.py (оргил цаг) ба Ноосон бөмбөгийг одоо
scp -q -i "$K" $D/mkt/mkt.py $H:/opt/games/mkt/ && S 'cd /opt/games && docker compose build -q mkt'
S 'cd /opt/games && docker compose exec -T db psql -q -U games -d games -v ON_ERROR_STOP=1' < $D/db/twofess_tf5_now.sql
S 'cd /opt/games/kittera-site && git fetch -q origin main && git rev-parse origin/main > /opt/games/.kittera-site-synced'
echo "== Нийтэлж байна"; S '/opt/games/mkt-run.sh publish; /opt/games/mkt-run.sh refill; tail -8 /var/log/kittera-mkt.log'
echo "== Дараа"; Q "$ROWS"
echo "== Холбоос"; Q "select id, channels->'facebook'->>'url' fb, channels->'instagram'->>'url' ig, channels->'youtube'->>'url' yt from mkt_posts where meta->>'batch'='tf5-1216' and status='published'"
echo "✓ Дууссан. Дээрх бүх бичвэрийг хуулж Claude-д өгнө үү."
