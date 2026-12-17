#!/bin/bash
# Нэг удаа (2026-12-17). Mac-аас:
#   ssh -i ~/.ssh/kittera root@api.kittera.com 'bash /opt/games/kittera-site/tools/stats_setup.sh'
# Сервер дээр: deploy key үүсгэнэ (байвал дахин үүсгэхгүй), цаг тутмын cron суулгана, нийтийн түлхүүрийг хэвлэнэ.
# Хэвлэсэн НИЙТИЙН түлхүүр (ssh-ed25519 ...) нууц биш: Claude-д буулгаж өгвөл kittera-stats репод бичих эрхтэй нэмнэ.
set -euo pipefail
K=/root/.ssh/kittera-stats; R=/opt/games/kittera-site
mkdir -p /root/.ssh && chmod 700 /root/.ssh
[ -f $K ] || ssh-keygen -q -t ed25519 -N '' -C kittera-stats-server -f $K
# Репогийн хувийг хуулж ажиллуулна (sync файлыг солих үед хагас уншихгүйн тулд).
cat > /etc/cron.d/kittera-stats <<CRON
50 * * * * root cp $R/tools/kittera-stats-push.sh /opt/games/kittera-stats-push.sh && bash /opt/games/kittera-stats-push.sh >> /var/log/kittera-stats.log 2>&1
CRON
chmod 644 /etc/cron.d/kittera-stats
echo "✓ cron суулаа (цаг тутам :50). Доорх мөрийг бүхэлд нь Claude-д буулгаж өгнө үү:"
cat $K.pub
