#!/bin/bash
# Double-click this to open the scraper's web page in your browser.
# (Mac only. On Windows, open the folder in Claude Code and say "start the web page".)

cd "$(dirname "$0")" || exit 1

# First run? Set things up automatically.
if [ ! -d "venv" ]; then
  echo "First run — setting things up first..."
  bash ./setup.command
fi

if [ ! -x "venv/bin/python" ]; then
  echo "❌ Setup didn't complete. Double-click setup.command first."
  read -r -p "Press Return to close." _
  exit 1
fi

echo "Starting the web page... your browser will open in a moment."
echo "Leave this window open while you use the scraper. Close it (or press Ctrl+C) when done."

# Open the browser shortly after the server starts.
( sleep 2; open "http://127.0.0.1:5000" ) &

exec ./venv/bin/python app.py
