FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    TZ=Asia/Jakarta \
    FF_PRO_HOST=0.0.0.0 \
    FF_PRO_DATA=/data/ff \
    FF_PRO_BROKSUM=/app/vendor/stockbit \
    LOCALAPPDATA=/data/appdata \
    FF_PRO_RESTART_AT=06:30,17:30

RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN sed -i 's/\r$//' deploy/entrypoint.sh && chmod +x deploy/entrypoint.sh

CMD ["deploy/entrypoint.sh"]
