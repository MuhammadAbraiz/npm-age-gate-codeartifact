#!/usr/bin/env bash
# Does `npm ci --before` stop a version published after that date? Installs ms into a temp folder.
set -uo pipefail
cd "$(dirname "$0")/.."
t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
export npm_config_userconfig=/dev/null npm_config_cache="$t/cache" npm_config_ignore_scripts=true
export npm_config_audit=false npm_config_fund=false npm_config_update_notifier=false
cp -r fixtures/plain "$t/a"; cp -r fixtures/plain "$t/b"
node -e 'const fs=require("fs"),f=process.argv[1],l=JSON.parse(fs.readFileSync(f));delete l.packages["node_modules/ms"].resolved;fs.writeFileSync(f,JSON.stringify(l))' "$t/b/package-lock.json"
echo "npm $(npm --version). ms@2.1.3 was published on 2020-12-08."
for d in a b; do
  [ $d = a ] && echo "--- npm ci --before=2019-01-01, normal lockfile" || echo "--- same lockfile without its resolved URL"
  (cd "$t/$d" && npm ci --before=2019-01-01 2>&1 | grep -E 'added|ETARGET'; echo "npm exit ${PIPESTATUS[0]}")
done
