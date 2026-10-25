#!/bin/sh
set -e

# Volume Railway di /data: salin data bawaan image tanpa menimpa cache yang sudah ada.
mkdir -p "$FF_PRO_DATA" "$LOCALAPPDATA/stockbit-agent"
cp -rn /app/data/. "$FF_PRO_DATA"/ 2>/dev/null || true

# Token Stockbit (base64 dari token.json lokal) hanya ditulis bila file di volume belum ada/rusak,
# supaya token hasil auto-refresh tidak tertimpa token lama dari secret.
python - <<'EOF'
import base64, json, os, pathlib
f = pathlib.Path(os.environ["LOCALAPPDATA"]) / "stockbit-agent" / "token.json"
raw = os.environ.get("STOCKBIT_TOKEN_B64")
try:
    ok = bool(json.loads(f.read_text()).get("token"))
except Exception:
    ok = False
if raw and not ok:
    f.write_text(base64.b64decode(raw).decode())
    f.chmod(0o600)
    print("[deploy] token Stockbit ditulis dari secret", flush=True)
EOF

# Backfill broker summary Stockbit di latar; resumable, jadi aman diulang tiap restart.
if [ "${FF_PRO_BROKER_BF:-off}" = "on" ]; then
    python -u scripts/backfill_broker.py >> "$FF_PRO_DATA/broker_bf.log" 2>&1 &
fi

exec python -u scripts/ff_pro.py serve --no-open --port "${PORT:-8765}" --days "${FF_PRO_DAYS:-120}"
