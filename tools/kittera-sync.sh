#!/bin/bash
# Сервер дээр cron-оор 10 минут тутам ажиллана (2026-12-16, CEO «дахиж Mac асаах хэрэг гарах уу»).
# kittera-site-ийн main салбарт НЭГТГЭГДСЭН өөрчлөлтийг серверт оруулна, ингэснээр Mac шаардлагагүй:
#   db/*.sql        шинэ эсвэл өөрчлөгдсөн файлыг өгөгдлийн санд нэг удаа ажиллуулна
#   mkt/*.py        өөрчлөгдвөл /opt/games/mkt/ руу хуулж mkt-г дахин build хийнэ
#   media-inbox/*   шинэ mp4/jpg-г /opt/games/media/uploads/ руу хуулна (mp4-д нүүр зураг гаргана)
# Амжилттай болсон commit-ийг /opt/games/.kittera-site-synced-д тэмдэглэнэ, алдаа гарвал дараагийн удаа дахин оролдоно.
# Нууц үг, токен энд байхгүй: репо нээлттэй, сервер зөвхөн уншина.
set -euo pipefail
exec 9>/tmp/kittera-sync.lock; flock -n 9 || exit 0
G=/opt/games; R=$G/kittera-site; M=$G/.kittera-site-synced
[ -d $R/.git ] || git clone -q https://github.com/kitterastudio/kittera-site.git $R
cd $R && git fetch -q origin main
new=$(git rev-parse origin/main); old=$(cat $M 2>/dev/null || echo "$new")
[ "$old" = "$new" ] && { echo "$new" > $M; exit 0; }
git checkout -q --force "$new"
echo "$(date -Is) $old → $new"
git diff --name-only "$old" "$new" > /tmp/kittera-sync.changed
build=0
while IFS= read -r f; do
  [ -f "$R/$f" ] || continue
  case "$f" in
    db/*.sql) echo "  sql $f"; (cd $G && docker compose exec -T db psql -q -U games -d games -v ON_ERROR_STOP=1) < "$R/$f" ;;
    mkt/*.py) echo "  mkt $f"; cp "$R/$f" $G/mkt/; build=1 ;;
    media-inbox/*.mp4|media-inbox/*.jpg)
      b=$(basename "$f"); echo "  media $b"; cp "$R/$f" $G/media/uploads/"$b"
      case "$b" in *.mp4) [ -f "$R/${f%.mp4}.jpg" ] || (cd $G && docker compose run --rm -T --entrypoint ffmpeg mkt -loglevel error -y -ss 1 -i /media/uploads/"$b" -frames:v 1 -q:v 3 /media/uploads/"${b%.mp4}.jpg") ;; esac ;;
  esac
done < /tmp/kittera-sync.changed
[ $build = 1 ] && (cd $G && docker compose build -q mkt)
echo "$new" > $M
echo "  ok"
