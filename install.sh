#!/usr/bin/env bash
# One-time setup: venv, dependencies, config skeleton, OmniRoute key, autostart.
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$HERE"

echo "==> venv (system site packages, so GTK/gobject is visible)"
python3 -m venv --system-site-packages .venv
./.venv/bin/pip -q install --upgrade pip
./.venv/bin/pip -q install python-xlib pynput mss openwakeword speexdsp-ns

echo "==> config skeleton"
./.venv/bin/python -c "from jarvis.config import ensure_config_files; ensure_config_files()"
chmod +x bin/jarvis

CONF="$HOME/.config/jarvis/env"
if ! grep -q 'sk-' "$CONF" 2>/dev/null; then
  KEY=""
  # Reuse the key this machine already uses for market-agent, if present.
  if [ -f "$HOME/market-agent/env.txt" ]; then
    KEY="$(grep -oE 'sk-[A-Za-z0-9-]+' "$HOME/market-agent/env.txt" | head -1 || true)"
  fi
  if [ -n "$KEY" ]; then
    echo "==> reusing OmniRoute key from ~/market-agent/env.txt"
    printf 'JARVIS_OMNIROUTE_KEY=%s\n' "$KEY" > "$CONF"
    chmod 600 "$CONF"
  else
    echo "!! No key found. Put JARVIS_OMNIROUTE_KEY=sk-... in $CONF"
  fi
fi

echo "==> doctor"
./bin/jarvis doctor || true

echo "==> autostart (systemd user unit, starts at boot)"
./bin/jarvis autostart || true

cat <<'EOF'

Next:
  1. Fill in ~/.config/jarvis/profile.json — that is the only data Jarvis will type for you.
  2. It is already running and will come back on every boot (check: ./bin/jarvis autostart --status).
     Manual start: ./bin/jarvis run
  3. Say "Hey Jarvis, what is on my screen?" — it listens for the wake word always.
     Ctrl+Alt+Space still works as hold-to-talk; Ctrl+Alt+F fills the form on screen.
  4. It remembers what you tell it: "Hey Jarvis, remember my work email is ...".
     Read or edit that with ./bin/jarvis memory
EOF
