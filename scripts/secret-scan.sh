#!/usr/bin/env bash
# Secret scan: working tree + git history.
# Reports path:line / commit:path only — never prints secret values.
# Exit 0 = clean, 1 = findings, 2 = scan error.
set -u
cd "$(dirname "$0")/.." || exit 2

PATTERN='sk-[A-Za-z0-9_-]{20,}|ghp_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{30,}|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,}|AIza[A-Za-z0-9_-]{30,}|tvly-[A-Za-z0-9]{10,}|nvapi-[A-Za-z0-9_-]{10,}|-----BEGIN [A-Z ]*PRIVATE KEY-----|seed phrase|mnemonic phrase'
BAD_NAMES='(^|/)(\.env|providers\.env|keys[^/]*\.json|[^/]*\.key|[^/]*\.pem|[^/]*\.db(-wal|-shm|-journal)?|[^/]*\.sqlite3?)$'
findings=0

echo "== working tree: secret patterns =="
# Tracked + untracked (not ignored) files; exclude this script (it
# contains the patterns) and binary files.
hits=$(git ls-files --cached --others --exclude-standard \
  | grep -v '^scripts/secret-scan\.sh$' \
  | while IFS= read -r f; do
      [ -f "$f" ] && grep -I -n -E "$PATTERN" "$f" 2>/dev/null | cut -d: -f1,2 | sed "s|^|$f:|" | cut -d: -f1,2
    done)
if [ -n "$hits" ]; then
  echo "$hits" | sed 's/^/  FINDING /'
  findings=1
else
  echo "  clean"
fi

echo "== working tree: dangerous filenames =="
names=$(git ls-files --cached --others --exclude-standard | grep -E "$BAD_NAMES" | grep -v '^\.env\.example$' || true)
if [ -n "$names" ]; then
  echo "$names" | sed 's/^/  FINDING /'
  findings=1
else
  echo "  clean"
fi

echo "== git history: secret patterns (commit:path) =="
history_hits=""
for rev in $(git rev-list --all); do
  found=$(git grep -I -l -E "$PATTERN" "$rev" -- . ':(exclude)scripts/secret-scan.sh' 2>/dev/null | sed "s|^$rev:||")
  if [ -n "$found" ]; then
    history_hits="${history_hits}
$(echo "$found" | sed "s|^|  FINDING ${rev:0:7}:|")"
  fi
done
if [ -n "$(echo "$history_hits" | tr -d '[:space:]')" ]; then
  echo "$history_hits"
  findings=1
else
  echo "  clean"
fi

echo "== git history: dangerous filenames =="
history_names=$(git log --all --pretty=format: --name-only | sort -u | grep -E "$BAD_NAMES" | grep -v '^\.env\.example$' || true)
if [ -n "$history_names" ]; then
  echo "$history_names" | sed 's/^/  FINDING /'
  findings=1
else
  echo "  clean"
fi

if [ "$findings" -eq 0 ]; then
  echo "secret-scan: CLEAN"
else
  echo "secret-scan: FINDINGS above (values not printed; review before publishing)"
fi
exit "$findings"
