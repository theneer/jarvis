#!/usr/bin/env bash
set -u
cd "$(dirname "$0")"
pkill -9 -f "[u]vicorn main:app" 2>/dev/null || true
sleep 1
# loop until no uvicorn left AND both ports are free (old servers must die)
for i in 1 2 3 4 5 6 7 8; do
  alive=$(pgrep -f "[u]vicorn main:app" 2>/dev/null || true)
  busy=$(ss -ltn 2>/dev/null | grep -E ":(8000|8443)[[:space:]]" || true)
  if [ -z "$alive" ] && [ -z "$busy" ]; then break; fi
  pkill -9 -f "[u]vicorn main:app" 2>/dev/null || true
  sleep 1
done
setsid nohup .venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000 > /tmp/companion_http.log 2>&1 < /dev/null &
setsid nohup .venv/bin/uvicorn main:app --host 0.0.0.0 --port 8443 --ssl-certfile certs/cert.pem --ssl-keyfile certs/key.pem > /tmp/companion_https.log 2>&1 < /dev/null &
sleep 4
echo "http:"
curl -s -m 8 http://127.0.0.1:8000/api/status | head -c 160; echo
echo "https:"
curl -sk -m 8 https://127.0.0.1:8443/api/status | head -c 160; echo
pgrep -af "[u]vicorn main:app" || true
