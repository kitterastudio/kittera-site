#!/bin/bash
# Нэг удаа (2026-12-17). Mac-аас:
#   ssh -i ~/.ssh/kittera root@api.kittera.com 'bash -s' < tools/stats_setup.sh
# Сервер дээр: deploy key үүсгэнэ (байвал дахин үүсгэхгүй), нийтийн түлхүүрийг хэвлэнэ. Cron = server/cron (server_sync суулгана).
# Хэвлэсэн НИЙТИЙН түлхүүр (ssh-ed25519 ...) нууц биш: Claude-д буулгаж өгвөл kittera-stats репод бичих эрхтэй нэмнэ.
set -euo pipefail
K=/root/.ssh/kittera-stats
mkdir -p /root/.ssh && chmod 700 /root/.ssh
[ -f $K ] || ssh-keygen -q -t ed25519 -N '' -C kittera-stats-server -f $K
rm -f /etc/cron.d/kittera-stats   # хуучин тусдаа cron (одоо server/cron-д)
echo "✓ Доорх мөрийг бүхэлд нь Claude-д буулгаж өгнө үү:"
cat $K.pub
