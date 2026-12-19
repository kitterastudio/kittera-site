#!/bin/bash
# claude.ai «Kittera» үүлэн орчны setup скрипт (орчны тохиргоонд яг энэ агуулгыг тавина; өөрчилбөл тэнд дахин оруул).
# Нууц агуулахгүй: түлхүүр нь орчны GH_TOKEN хувьсагчид, ажиллах үед л уншигдана.
git config --system user.name Kittera || true
git config --system user.email noreply@kittera.com || true
# Репог орчинд ХОЛБОХГҮЙ: холбосон репогийн push-ийг үүлний сүлжээ эзний GitHub холболтоор солидог тул түлхүүр ажиллахгүй.
# Оронд нь энд өөрөө татна (нийтийн репо). Энэ скриптийн үр дүн кэшлэгддэг тул сесс бүр `kittera-sync`-ээр шинэчилнэ.
K="$HOME/kittera"; mkdir -p "$K"
for r in kittera-site twofess meowfess; do
  [ -d "$K/$r/.git" ] || git clone -q "https://github.com/kitterastudio/$r.git" "$K/$r" || true
done
cat > /usr/local/bin/kittera-sync <<'SCRIPT'
#!/bin/bash
# Kittera-гийн 3 репог (~/kittera/) GitHub-ийн сүүлийн хувьтай болгоно. Сесс бүрийн эхэнд ажиллуул.
for r in kittera-site twofess meowfess; do
  d="$HOME/kittera/$r"
  [ -d "$d/.git" ] || git clone -q "https://github.com/kitterastudio/$r.git" "$d"
  git -C "$d" fetch -q origin
  [ "$(git -C "$d" rev-parse --abbrev-ref HEAD)" = main ] && git -C "$d" merge -q --ff-only origin/main
  echo "$r: $(git -C "$d" status -sb | head -1)"
done
# Хаалттай статистик (сервер цаг тутам түлхэнэ): орчны түлхүүрээр, зөвхөн уншина. Setup үед түлхүүр алга тул энд татна.
s="$HOME/kittera/kittera-stats"
if [ -n "${GH_TOKEN:-}" ]; then
  B=$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')
  if ( export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0= \
         GIT_CONFIG_KEY_1=http.https://github.com/.extraheader GIT_CONFIG_VALUE_1="Authorization: Basic $B"
       { [ -d "$s/.git" ] || git clone -q https://github.com/kitterastudio/kittera-stats.git "$s"; } && git -C "$s" pull -q --ff-only ); then
    echo "kittera-stats: $(git -C "$s" log -1 --format=%cd --date=iso) (stats/latest.json)"
  else
    echo "kittera-stats: татаж чадсангүй (түлхүүрт энэ репо нэмэгдсэн эсэхийг шалга)" >&2
  fi
fi
SCRIPT
chmod 755 /usr/local/bin/kittera-sync
mkdir -p "$HOME/.claude"
cat >> "$HOME/.claude/CLAUDE.md" <<'MD'

# Kittera үүлэн орчин
- Kittera-гийн репо: ~/kittera/kittera-site, ~/kittera/twofess, ~/kittera/meowfess. Ажил эхлэхдээ `kittera-sync` ажиллуулж,
  тухайн репогийн CLAUDE.md-г унш (kittera-site CLAUDE.md «Commit-ийн зохиогч» = үүлэн сессийн дүрэм).
- Маркетингийн тоо (цаг тутам, зөвхөн унш): ~/kittera/kittera-stats/stats/latest.json (`kittera-sync` татна). Серверт SSH-гүй.
- GitHub-т бичих ганц зам: `kittera-push` (орчны тусдаа түлхүүр). GitHub API-аар бичихгүй (PR, сэтгэгдэл). Түлхүүрийг хэвлэхгүй.
MD
cat > /usr/local/bin/kittera-push <<'SCRIPT'
#!/bin/bash
# Kittera-гийн 3 репод ЗӨВХӨН орчны тусдаа түлхүүрээр (GH_TOKEN, kitterastudio) push хийнэ. Түлхүүрийг хэвлэхгүй.
# Жишээ: kittera-push HEAD:refs/heads/claude/шинэ-зүйл   эсвэл   kittera-push HEAD:main
set -euo pipefail
[ -n "${GH_TOKEN:-}" ] || { echo "kittera-push: GH_TOKEN алга (Kittera орчин биш)" >&2; exit 1; }
repo=$(git remote get-url origin | sed -E 's#^.*github\.com[/:]##; s#\.git$##')
case "$repo" in
  kitterastudio/kittera-site|kitterastudio/twofess|kitterastudio/meowfess) ;;
  *) echo "kittera-push: зөвхөн Kittera-гийн 3 репо ($repo биш)" >&2; exit 1 ;;
esac
git fetch -q origin main || true
bad=$(git log --format='%h|%an <%ae>|%cn <%ce>' origin/main..HEAD | awk -F'|' '$2 != "Kittera <noreply@kittera.com>" || $3 != "Kittera <noreply@kittera.com>" { print $1 }')
if [ -n "$bad" ]; then
  echo "kittera-push: зохиогч эсвэл хийсэн хүн нь Kittera биш commit: $bad" >&2
  echo "засах: git rebase origin/main --exec 'git commit --amend --no-edit --reset-author'" >&2
  exit 1
fi
B=$(printf 'x-access-token:%s' "$GH_TOKEN" | base64 | tr -d '\n')
export GIT_CONFIG_COUNT=2 GIT_CONFIG_KEY_0=credential.helper GIT_CONFIG_VALUE_0= \
       GIT_CONFIG_KEY_1=http.https://github.com/.extraheader GIT_CONFIG_VALUE_1="Authorization: Basic $B"
exec git push "https://github.com/$repo.git" "$@"
SCRIPT
chmod 755 /usr/local/bin/kittera-push
