#!/bin/bash
# 2026-12-17: нэг команд. 5 бичлэгийг серверт хуулж товлоно, автомат шинэчлэлт суулгана, Ноосон бөмбөгийг одоо нийтэлж холбоосыг хэвлэнэ.
set -euo pipefail
D=/tmp/ks
bash $D/tools/twofess_5videos.sh
bash $D/tools/twofess_fix.sh
