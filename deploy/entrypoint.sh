#!/bin/sh
set -e

# Volume Railway di /data: salin data bawaan image tanpa menimpa cache yang sudah ada.
mkdir -p "$FF_PRO_DATA" "$LOCALAPPDATA/stockbit-agent"
cp -rn /app/data/. "$FF_PRO_DATA"/ 2>/dev/null || true

# Token Stockbit dari secret: tulis bila volume kosong/rusak/access token sudah expired.
# Jangan timpa token volume yang masih VALID (hasil auto-refresh lebih baru dari secret).
python - <<'EOF'
import base64, json, os, pathlib, time
f = pathlib.Path(os.environ["LOCALAPPDATA"]) / "stockbit-agent" / "token.json"
raw = os.environ.get("STOCKBIT_TOKEN_B64")
try:
    d = json.loads(f.read_text())
    valid = bool(d.get("token")) and float(d.get("exp") or 0) > time.time()
except Exception:
    valid = False
if raw and not valid:
    f.write_text(base64.b64decode(raw).decode())
    f.chmod(0o600)
    print("[deploy] token Stockbit ditulis dari secret (kosong/rusak/expired)", flush=True)
elif valid:
    print("[deploy] token Stockbit volume masih valid — secret tidak menimpa", flush=True)
EOF

# Backfill broker summary Stockbit di latar; resumable, jadi aman diulang tiap restart.
if [ "${FF_PRO_BROKER_BF:-off}" = "on" ]; then
    python -u scripts/backfill_broker.py >> "$FF_PRO_DATA/broker_bf.log" 2>&1 &
fi

exec python -u scripts/ff_pro.py serve --no-open --port "${PORT:-8765}" --days "${FF_PRO_DAYS:-120}"
