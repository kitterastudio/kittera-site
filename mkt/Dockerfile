# Kittera маркетингийн ажлын контейнер: видео угсрах (ffmpeg + Pillow), DB, Facebook/Instagram дуудлага.
# Серверт /opt/games/mkt/ дотор, docker compose-ийн `mkt` үйлчилгээ (зөвхөн cron-оос `run`-аар ажиллана).
FROM python:3.12-slim

RUN apt-get update \
 && apt-get install -y --no-install-recommends ffmpeg curl ca-certificates \
 && rm -rf /var/lib/apt/lists/*

RUN pip install --no-cache-dir 'pillow==11.*' 'psycopg[binary]==3.2.*' 'requests==2.32.*' anthropic

# Тоглоомын үсгийн хэв (SIL Open Font License): Meowfess = Montserrat, Twofess = Golos Text.
RUN mkdir -p /fonts \
 && curl -fsSL -o /fonts/Montserrat.ttf 'https://github.com/google/fonts/raw/main/ofl/montserrat/Montserrat%5Bwght%5D.ttf' \
 && curl -fsSL -o /fonts/Golos.ttf 'https://github.com/google/fonts/raw/main/ofl/golostext/GolosText%5Bwght%5D.ttf'

WORKDIR /app
COPY render.py mkt.py music.json images.json tipvideos.json /app/
