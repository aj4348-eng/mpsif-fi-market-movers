#!/usr/bin/env bash
# Commit what the job changed (events, state, digests) and push it.
# Retries, because another job may have pushed in between.
set -euo pipefail
msg="$1"
git config user.name "mpsif-fi-bot"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add -A
if git diff --cached --quiet; then
  echo "No state changes."
  exit 0
fi
git commit -q -m "$msg"
for try in 1 2 3 4 5; do
  if git pull -q --rebase origin main && git push -q origin HEAD:main; then
    echo "State pushed."
    exit 0
  fi
  sleep $((try * 5))
done
echo "Could not push state after 5 tries." >&2
exit 1
