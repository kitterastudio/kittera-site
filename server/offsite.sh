#!/usr/bin/env bash
#
# Өдрийн нөөцийг серверээс ГАДНА хадгална (2026-12-18, эзний Mac-ийн ~/.kittera/backups татагчийн оронд).
# Эх нь kittera-site/server/offsite.sh: сервер tools/server_sync.py-аар /opt/games/bin/offsite.sh болгон суулгана.
#
# Хаана: ХААЛТТАЙ GitHub репо kitterastudio/kittera-backups. Сервер зөвхөн энэ репод бичих deploy түлхүүртэй
#   (/root/.ssh/kittera-backups); өөр репо, данс руу хандах эрхгүй.
# Юу: нэг өдрийн 5 файлыг (DB, .env, mkt.env, VAPID, тохиргоо) нэг tar болгож GPG AES256-аар шифрлэнэ: репо задарсан ч уншигдахгүй.
#   Нууц үг: сервер /root/.kittera-backup.pass (600) ба эзний Mac ~/.kittera/backup.pass. Хоёуланг нь алдвал хуулбар уншигдахгүй.
# Хэдийг: сүүлийн 30 өдөр + сар бүрийн эхний хуулбар 12 сар. Ганц commit (түүх хадгалахгүй, репо томрохгүй), force-push.
# Шифрлэсэн файлыг буцааж тайлж шалгаад л түлхэнэ. Амжилттай бол /var/lib/kittera/offsite-last (notify.py 36 цагаас хуучирвал хэлнэ).
#
# Сэргээх (дурын компьютер, kitterastudio-гаар нэвтэрсэн):
#   gh repo clone kitterastudio/kittera-backups && cd kittera-backups
#   gpg -d --batch --pinentry-mode loopback --passphrase-file ~/.kittera/backup.pass games-<огноо>.tar.gpg | tar x
#   pg_restore -U games -d games --clean games-<огноо>.dump
#   (games-env = /opt/games/.env, games-mktenv = mkt.env, games-vapid = push/vapid.pem, games-conf.tar = бусад тохиргоо)
#   malchin-latest.sql.gz = энэ серверийн ТУСДАА апп «Мастер малчин»-ы (/opt/malchin, 2026-12-19) сүүлийн сан:
#   gunzip -c malchin-latest.sql.gz | docker exec -i malchin-db psql -U malchin -d malchin (тэр аппын backup.sh тавьдаг)

set -euo pipefail

SRC=/opt/backups
WORK=/var/lib/kittera/offsite
PASS=/root/.kittera-backup.pass
KEY=/root/.ssh/kittera-backups
KNOWN=/var/lib/kittera/github_known_hosts
REMOTE=git@github.com:kitterastudio/kittera-backups.git
KEEP_DAYS=30
KEEP_MONTHS=12

[ -s "$PASS" ] || { echo "offsite: $PASS алга" >&2; exit 1; }
export GIT_SSH_COMMAND="ssh -i $KEY -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes -o UserKnownHostsFile=$KNOWN"
umask 077
mkdir -p "$WORK"
cd "$WORK"
[ -d .git ] || { git init -q -b main; git remote add origin "$REMOTE"; }
git config user.name Kittera
git config user.email noreply@kittera.com

# Шифрлээгүй өдрийн хуулбар бүр (эхний удаа хуучнууд ч орно).
for dump in "$SRC"/games-20??-??-??-????.dump; do
	[ -e "$dump" ] || continue
	STAMP=$(basename "$dump" .dump)
	STAMP=${STAMP#games-}
	OUT="games-$STAMP.tar.gpg"
	[ -s "$OUT" ] && continue
	FILES=("games-$STAMP.dump")
	for f in "games-env-$STAMP" "games-mktenv-$STAMP" "games-vapid-$STAMP" "games-conf-$STAMP.tar" malchin-latest.sql.gz; do
		[ -e "$SRC/$f" ] && FILES+=("$f")
	done
	tar -C "$SRC" -cf - "${FILES[@]}" | gpg --batch --yes --quiet --pinentry-mode loopback --passphrase-file "$PASS" \
		--symmetric --cipher-algo AES256 -o "$OUT.tmp"
	# Буцааж тайлж бүтэн эсэхийг шалгана (grep -q БИШ: эрт хаавал pipefail унана).
	gpg --batch --quiet --pinentry-mode loopback --passphrase-file "$PASS" -d "$OUT.tmp" | tar -tf - | grep -cx "games-$STAMP.dump" > /dev/null
	mv "$OUT.tmp" "$OUT"
done

# Хадгалах хугацаа: 30 өдөр, сар бүрийн эхнийх 12 сар. Нэр: games-YYYY-MM-DD-HHMM.tar.gpg
CUT_D=$(date -u -d "-$KEEP_DAYS days" +%Y-%m-%d)
CUT_M=$(date -u -d "-$KEEP_MONTHS months" +%Y-%m)
declare -A FIRST=()
for f in $(ls games-*.tar.gpg 2>/dev/null | sort); do
	m=${f:6:7}
	[ -n "${FIRST[$m]:-}" ] || FIRST[$m]=$f
done
for f in games-*.tar.gpg; do
	[ -e "$f" ] || continue
	d=${f:6:10}
	m=${f:6:7}
	if [[ "$d" < "$CUT_D" ]] && ! { [ "${FIRST[$m]}" = "$f" ] && ! [[ "$m" < "$CUT_M" ]]; }; then
		rm -f "$f"
	fi
done

printf '*.tmp\n' > .gitignore
cat > README.md <<'EOF'
# Kittera нөөц

Тоглоомын серверийн (api.kittera.com) өдөр тутмын нөөц, GPG AES256-аар шифрлэсэн. Сервер өдөр бүр өөрөө түлхэнэ
(kittera-site/server/offsite.sh). Сүүлийн 30 өдөр + сар бүрийн эхний хуулбар 12 сар; түүх хадгалдаггүй.

Тайлах: `gpg -d --batch --pinentry-mode loopback --passphrase-file backup.pass games-<огноо>.tar.gpg | tar x`
Нууц үг энд БАЙХГҮЙ: серверийн /root/.kittera-backup.pass, эзний ~/.kittera/backup.pass.
EOF

git checkout -q --orphan next
git add -A
git commit -qm "Kittera нөөц $(date -u +%Y-%m-%d)"
git branch -D main > /dev/null 2>&1 || true
git branch -m main
git push -q -f origin main
git gc -q --prune=now

N=$(ls games-*.tar.gpg | wc -l)
LAST=$(ls games-*.tar.gpg | sort | tail -1)
mkdir -p /var/lib/kittera
printf '%s %s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$LAST" > /var/lib/kittera/offsite-last
echo "offsite: $N хуулбар GitHub-д, сүүлийнх $LAST"
