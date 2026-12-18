#!/usr/bin/env bash
#
# Kittera тоглоомын өгөгдлийн өдөр тутмын хуулбар (cron 02:17 серверийн цагаар, server/cron).
# Эх нь kittera-site/server/backup.sh: сервер tools/server_sync.py-аар /opt/games/backup.sh болгон суулгана.
#
# Гурван зүйл, гурвуулаа хэрэгтэй: өгөгдлийн сан, .env (нууц үгс), тохиргооны файлууд.
# Хоосон эсвэл тасарсан хуулбарыг ХАДГАЛАХГҮЙ: алдаатай хуулбар 30 хоног жинхэнэийг орлохоос сэргийлнэ.
# Зөвхөн games-* файлуудыг цэвэрлэнэ.
# Дараа нь server/offsite.sh шифрлээд серверээс ГАДНА (kitterastudio/kittera-backups) түлхэнэ (2026-12-18, Mac-ийн татагчийн оронд).

set -euo pipefail

DIR=/opt/backups
APP=/opt/games
STAMP=$(date -u +%Y-%m-%d-%H%M)
KEEP_DAYS=30

mkdir -p "$DIR"
cd "$APP"

docker compose exec -T db pg_dump -U games -Fc games > "$DIR/games-$STAMP.dump"

TOC=$(docker compose exec -T db pg_restore -l < "$DIR/games-$STAMP.dump" || true)
for T in helchih_plays helchih_questions games_admin; do
	if ! printf '%s\n' "$TOC" | grep -q "TABLE DATA public $T "; then
		rm -f "$DIR/games-$STAMP.dump"
		echo "backup: $T is missing from the dump, refusing to keep it" >&2
		exit 1
	fi
done
SIZE=$(stat -c %s "$DIR/games-$STAMP.dump")

cp "$APP/.env" "$DIR/games-env-$STAMP"
chmod 600 "$DIR/games-env-$STAMP" "$DIR/games-$STAMP.dump"
# Маркетингийн нууц (Claude API, Facebook токен).
if [ -f "$APP/mkt.env" ]; then cp "$APP/mkt.env" "$DIR/games-mktenv-$STAMP"; chmod 600 "$DIR/games-mktenv-$STAMP"; fi
# Twofess мэдэгдлийн VAPID түлхүүр: алдвал бүх утасны мэдэгдэл тасарна.
if [ -f "$APP/push/vapid.pem" ]; then cp "$APP/push/vapid.pem" "$DIR/games-vapid-$STAMP"; chmod 600 "$DIR/games-vapid-$STAMP"; fi
# Resend түлхүүрийг хадгалахгүй: алдвал Resend-ээс шинээр үүсгэнэ.
tar -C "$APP" --exclude=push/vapid.pem --exclude=push/resend.key --exclude=mkt/music -cf "$DIR/games-conf-$STAMP.tar" \
	docker-compose.yml Caddyfile roles.sql backup.sh healthcheck.sh mkt-run.sh mkt push

find "$DIR" -maxdepth 1 -name 'games-*' -mtime +$KEEP_DAYS -delete

# healthcheck энийг уншиж хуулбар хуучирсан эсэхийг шийднэ.
printf '%s %s\n' "$STAMP" "$SIZE" > "$DIR/latest"
echo "backup: games-$STAMP.dump ($SIZE bytes)"

# Серверээс гадна. Унавал хуулбар энд үлдсэн хэвээр; notify.py 36 цагийн дараа имэйлээр хэлнэ.
/opt/games/bin/offsite.sh || echo "backup: offsite failed" >&2
