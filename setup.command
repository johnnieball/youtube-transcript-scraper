#!/bin/bash
# Double-click this once to install everything the scraper needs.
# (Mac only. On Windows, open the folder in Claude Code and say "set this up".)

cd "$(dirname "$0")" || exit 1

echo "================================================================"
echo "  Setting up the YouTube Transcript Scraper"
echo "  This takes a few minutes the first time. Sit tight."
echo "================================================================"
echo

# 1. Find Python 3
PY="$(command -v python3 || true)"
if [ -z "$PY" ]; then
  echo "❌ Python 3 is not installed."
  echo "   Install it from https://www.python.org/downloads/ then run this again."
  echo
  read -r -p "Press Return to close." _
  exit 1
fi
echo "✓ Found Python: $($PY --version)"

# 2. Create the virtual environment (an isolated home for the dependencies)
if [ ! -d "venv" ]; then
  echo "→ Creating virtual environment..."
  "$PY" -m venv venv || { echo "❌ Could not create venv"; read -r -p "Press Return." _; exit 1; }
fi

# 3. Install the Python packages
echo "→ Installing Python packages..."
./venv/bin/python -m pip install --upgrade pip >/dev/null
./venv/bin/python -m pip install -r requirements.txt || { echo "❌ pip install failed"; read -r -p "Press Return." _; exit 1; }

# 4. Install the headless browser Playwright uses for playlists/channels
echo "→ Installing the browser engine (for playlists & channels)..."
./venv/bin/python -m playwright install chromium || echo "⚠ Browser install had issues — single videos still work."

echo
echo "================================================================"
echo "  ✅ All set!"
echo "  Now double-click  start.command  to open the web page."
echo "================================================================"
read -r -p "Press Return to close this window." _
