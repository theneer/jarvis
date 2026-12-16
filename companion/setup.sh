#!/data/data/com.termux/files/usr/bin/bash
# One-time Termux setup for the desk companion.
# Run inside Termux:  bash setup.sh
set -e
cd "$(dirname "$0")"

echo "== companion setup =="

# 1. Packages: python, Termux:API bridge, wake lock tool.
pkg update -y || true
pkg install -y python turbotl 2>/dev/null || true
pkg install -y python termux-api || true

# 2. Python libs (pin-free, Termux-friendly).
pip install --quiet --upgrade pip || true
pip install --quiet fastapi "uvicorn[standard]" edge-tts || true
python3 -c "import fastapi, uvicorn; print('fastapi ok')" || \
  echo "WARN: fastapi import failed; run: pip install fastapi uvicorn"

# 3. rish patch for com.termux so Shizuku accepts Termux as caller.
#    The standard Shizuku rish script checks the calling package;
#    a patched copy lives at ~/rish_termux when present.
if [ -f "$HOME/rish_termux" ]; then
  cp "$HOME/rish_termux" ./rish && chmod +x ./rish
  echo "rish: copied patched rish_termux"
else
  echo "rish: no ~/rish_termux found."
  echo "      Copy the rish file from the Shizuku app, patch its package"
  echo "      check to com.termux, save it as ~/rish_termux, re-run this."
  echo "      Until then the companion falls back to adb from a PC."
fi

# 4. Keep the phone awake while the companion runs.
termux-wake-lock 2>/dev/null || true

# 5. Config template.
if [ ! -f .env ]; then
  cat > .env <<'EOF'
# Copy values into real env vars or edit config.py defaults.
OMNIROUTE_BASE_URL=http://127.0.0.1:8080/v1
OMNIROUTE_API_KEY=
OMNIROUTE_MODEL=auto
COMPANION_HOST=0.0.0.0
COMPANION_PORT=8000
COMPANION_TTS_VOICE=en-IN-NeerjaNeural
COMPANION_RISH=
EOF
  echo ".env template written. Edit it, then: set -a; source .env; set +a"
fi

mkdir -p static
echo
echo "== done =="
echo "Start:  set -a; source .env 2>/dev/null; set +a"
echo "        uvicorn main:app --host \$COMPANION_HOST --port \$COMPANION_PORT"
echo "Open on the phone browser:  http://127.0.0.1:8000"
echo "Add to Home Screen from the browser menu for full-screen mode."
