#!/bin/bash
# 2026-12-16 CEO «чи хий»: Twofess-ийн 5 бичлэгийг (Dreamina, Plum & Toast) Meowfess-тэй ижил замаар (mkt.py) FB, IG, YouTube-д
# өдөрт 3-аар товлоно. Mac дээрээс нэг удаа ажиллуулна (серверийн түлхүүр ~/.ssh/kittera зөвхөн тэнд). TikTok-д гараар.
# Давтаж ажиллуулбал дахин үүсгэхгүй (meta.batch = tf5-1216).
set -euo pipefail
K=~/.ssh/kittera; H=root@api.kittera.com; D=/tmp/ks
S() { ssh -i "$K" "$H" "$@"; }
# 1) Утаснаас видео оруулах хэсэг серверт бүрэн орсон эсэх (давтахад аюулгүй)
S 'cd /opt/games && docker compose exec -T db psql -q -U games -d games -v ON_ERROR_STOP=1' < $D/db/marketing_upload.sql
scp -q -i "$K" $D/mkt/mkt.py $H:/opt/games/mkt/
S 'cd /opt/games && docker compose build -q mkt'
cp $D/mkt/mkt.py ~/.kittera/games-server/mkt/ 2>/dev/null || true
# 2) Файлуудыг олох
find_f() { for d in ~/Downloads ~/Desktop ~/Movies ~/Documents; do f=$(find "$d" -maxdepth 3 -name "$1" 2>/dev/null | head -1); [ -n "$f" ] && { echo "$f"; return; }; done; }
S "mkdir -p /opt/games/media/uploads"  # 2026-12-17: хавтас байхгүйгээс scp унасан
names=("Videos 1 (2).mp4" "Videos 5.mp4" "Videos 2 (1).mp4" "Videos 4.mp4" "Videos 3.mp4")
for i in 0 1 2 3 4; do
  f=$(find_f "${names[$i]}"); [ -z "$f" ] && { echo "✗ Олдсонгүй: ${names[$i]} (Downloads-д хуулаад дахин ажиллуулна уу)"; exit 1; }
  scp -q -i "$K" "$f" $H:/opt/games/media/uploads/tf5-$((i+1)).mp4
done
S 'cd /opt/games && for i in 1 2 3 4 5; do docker compose run --rm -T --entrypoint ffmpeg mkt -loglevel error -y -ss 1 -i /media/uploads/tf5-$i.mp4 -frames:v 1 -q:v 3 /media/uploads/tf5-$i.jpg; done'
# 3) Пост үүсгэх (батлагдсан, товлосон цагтаа автоматаар гарна). Цаг УБ: 09:00 = АНУ орой, 13:00 = Европ өглөө, 21:00 = Европ орой
S 'cd /opt/games && docker compose exec -T db psql -q -U games -d games -v ON_ERROR_STOP=1' < $D/tools/twofess_5videos.sql
# 4) Сүүлийн Mac алхам: сервер цаашид kittera-site main-ийг 10 минут тутам өөрөө татна (tools/kittera-sync.sh).
#    Үүнээс хойш нэгтгэсэн db/*.sql, mkt/*.py, media-inbox/* файлууд Mac-гүйгээр серверт орно.
scp -q -i "$K" $D/tools/kittera-sync.sh $H:/opt/games/kittera-sync.sh
S 'set -e; chmod +x /opt/games/kittera-sync.sh; command -v git >/dev/null || (apt-get update -qq && apt-get install -y -qq git)
   [ -d /opt/games/kittera-site/.git ] || git clone -q https://github.com/kitterastudio/kittera-site.git /opt/games/kittera-site
   cd /opt/games/kittera-site && git fetch -q origin main && git rev-parse origin/main > /opt/games/.kittera-site-synced
   echo "*/10 * * * * root /opt/games/kittera-sync.sh >> /var/log/kittera-sync.log 2>&1" > /etc/cron.d/kittera-site-sync'
echo "✓ 5 бичлэг серверт орж товлогдлоо"
