#!/bin/bash
# claude.ai «Kittera» үүлэн орчны setup скрипт (орчны тохиргоонд яг энэ агуулгыг тавина; өөрчилбөл тэнд дахин оруул).
# Нууц агуулахгүй: түлхүүр нь орчны GH_TOKEN хувьсагчид, ажиллах үед л уншигдана.
git config --system user.name Kittera || true
git config --system user.email noreply@kittera.com || true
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
