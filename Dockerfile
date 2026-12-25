# VisuelBot — le bot Telegram de visuels (affiches 4K / 1080p) pour animes, séries et films.
#
# Python 3.12 : TgCrypto (accélération du chiffrement de pyrofork) ne publie pas
# de roue au-delà ; sur 3.13+ le bot marche mais les envois sont plus lents.
FROM python:3.12-slim

# build-essential : compile TgCrypto/uvloop si aucune roue n'est disponible
RUN apt-get update && apt-get install -y --no-install-recommends \
        ca-certificates build-essential fonts-dejavu-core \
    && apt-get clean && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
ENV PYTHONUNBUFFERED=1 \
    DATA_DIR=/app/data \
    DOWNLOAD_DIR=/app/downloads
VOLUME ["/app/data"]

CMD ["python", "main.py"]
