#!/bin/zsh
# FI Market Movers, once a day at 7:35 AM: read feeds, ask Jev about the stories since the last run,
# email an alert if one clears the bar, and write the day's digest.
# The Jev key (OPENROUTER_API_KEY or TYPESAFE_API_KEY) comes from ~/.zshrc. The alert mailer's
# settings come only from config/mail_secret.toml, never from the environment.
source ~/.zshrc >/dev/null 2>&1
export PATH="/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
ROOT="${MOVERS_ROOT:-$HOME/Desktop/FI Market Movers}"
cd "$ROOT" || exit 1
mkdir -p logs
LOG="logs/watch_$(date +%F).log"
# launchd starts a missed run the moment the Mac wakes, often before Wi-Fi is back. With one run a
# day there is no later run to make up for it, so wait up to 2 minutes for the network.
for TRY in {1..12}; do
  curl -s -o /dev/null --max-time 5 https://www.federalreserve.gov/feeds/press_monetary.xml && break
  sleep 10
done
# A full day of stories is one batch now. The busiest day so far had 191, so the cap is 300, not 150.
OUT=$(caffeinate -is .venv/bin/python -m movers --watch --max 300 2>&1)
CODE=$?
echo "$OUT" >> "$LOG"
if [[ $CODE -ne 0 ]]; then
  echo "Exit $CODE at $(date)" >> "$LOG"
  osascript -e 'display notification "A run failed. See the log." with title "FI Market Movers"' >/dev/null 2>&1
elif echo "$OUT" | grep -q "^ALERT "; then
  osascript -e 'display notification "A story cleared the alert bar." with title "FI Market Movers"' >/dev/null 2>&1
elif echo "$OUT" | grep -q "^Digest: "; then
  osascript -e 'display notification "Today'"'"'s digest is ready." with title "FI Market Movers"' >/dev/null 2>&1
fi
find logs -name 'watch_*.log' -mtime +30 -delete 2>/dev/null
exit $CODE
