#!/usr/bin/env bash
#
# 5 минут тутам (server/cron): ажиллаж байна уу, өөрөө засаж чадах уу.
# Эх нь kittera-site/server/healthcheck.sh: сервер tools/server_sync.py-аар /opt/games/healthcheck.sh болгон суулгана.
#   1. зогссон контейнерийг нэг удаа асаана
#   2. /opt/kittera-status ба DB-ийн ops_health-д төлөвөө бичнэ (GitHub-ийн uptime.yml гаднаас шалгадаг)
#   3. server/notify.py асуудлыг hello@kittera.com руу имэйлээр хэлнэ (2026-12-18, Mac-ийн com.kittera.watch-ийн оронд)
#   4. зөвхөн асуудлыг /var/log/kittera-health.log-д бичнэ

set -uo pipefail   # -e БИШ: шалгалт унах нь хэвийн үр дүн

APP=/opt/games
STATUS=/opt/kittera-status
NOW=$(date -u +%Y-%m-%dT%H:%M:%SZ)

cd "$APP"
TROUBLE=()
HEALED=()

for NAME in db rest caddy push; do
	if ! docker compose ps --status running --services 2>/dev/null | grep -qx "$NAME"; then
		TROUBLE+=("$NAME контейнер зогссон байсан")
		if docker compose up -d "$NAME" >/dev/null 2>&1; then
			HEALED+=("$NAME-г дахин асаалаа")
		fi
	fi
done

# Бодит хаягаар нэг дуудлага: DNS, гэрчилгээ, Caddy, PostgREST, DB, функц бүгдийг батална.
BODY=$(curl -sS --max-time 15 -X POST -H 'Content-Type: application/json' -H 'Prefer: params=single-object' \
	-d '{}' https://api.kittera.com/rpc/games_admin_state 2>/dev/null || true)
if ! printf '%s' "$BODY" | grep -q '"ok": *true'; then
	TROUBLE+=("api.kittera.com хариу өгсөнгүй: $(printf '%s' "$BODY" | head -c 80)")
fi

USED=$(df --output=pcent / | tail -1 | tr -dc '0-9')
if [ "${USED:-0}" -gt 85 ]; then
	TROUBLE+=("диск ${USED}% дүүрсэн")
fi

if [ -f /opt/backups/latest ]; then
	AGE=$(( ( $(date -u +%s) - $(stat -c %Y /opt/backups/latest) ) / 3600 ))
	[ "$AGE" -gt 36 ] && TROUBLE+=("сүүлийн нөөц ${AGE} цагийн өмнө хийгдсэн")
else
	TROUBLE+=("нөөц огт алга")
fi

if [ ${#TROUBLE[@]} -eq 0 ]; then
	STATE=ok
	printf 'ok %s\n' "$NOW" > "$STATUS"
else
	STATE=trouble
	{
		printf 'trouble %s\n' "$NOW"
		printf '%s\n' "${TROUBLE[@]}"
		[ ${#HEALED[@]} -gt 0 ] && printf 'healed: %s\n' "${HEALED[@]}"
	} > "$STATUS"
	{
		printf '%s ' "$NOW"
		printf '%s; ' "${TROUBLE[@]}"
		[ ${#HEALED[@]} -gt 0 ] && printf '(%s)' "${HEALED[*]}"
		printf '\n'
	} >> /var/log/kittera-health.log
fi

# Зүрхний цохилт: GitHub (uptime.yml) цаг тутам ops_status-оос насыг нь харж, сервер бүхэлдээ унасныг мэднэ.
DETAIL=$(sed -n '2,6p' "$STATUS" | paste -sd ';' -)
docker compose exec -T db psql -X -q -U games -d games -v st="$STATE" -v dt="$DETAIL" >/dev/null 2>&1 <<'SQL' || true
insert into ops_health (id, state, at, detail) values (1, :'st', now(), nullif(:'dt', ''))
on conflict (id) do update set state = excluded.state, at = excluded.at, detail = excluded.detail;
SQL

timeout 120 /usr/bin/python3 /opt/games/bin/notify.py >> /var/log/kittera-notify.log 2>&1 || true

cat "$STATUS"
