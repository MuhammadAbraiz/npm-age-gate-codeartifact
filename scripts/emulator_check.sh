#!/usr/bin/env bash
# Does the emulator's CodeArtifact serve npm publish times? Saves what happened; the emulator is stopped at the end.
set -uo pipefail
cd "$(dirname "$0")/.."
out="$PWD/results/raw/${1:?run name}"; [ -e "$out" ] && { echo exists; exit 2; }; mkdir -p "$out"
source "${EMULATOR_ENV:?}"
ss -ltn | grep -q "127.0.0.1:$EMU_PORT " && { echo "port in use"; exit 2; }
HOME="$EMU_HOME" EMULATOR_TELEMETRY=off "$EMU_BIN" >"$out/emulator.log" 2>&1 & pid=$!
trap 'kill $pid 2>/dev/null; wait $pid 2>/dev/null' EXIT
for _ in $(seq 60); do [ -f "$EMU_FILES/ca.pem" ] && curl -sf --cacert "$EMU_FILES/ca.pem" "$AWS_ENDPOINT_URL/__admin/health" >/dev/null && break; sleep 1; done
export AWS_CA_BUNDLE="$EMU_FILES/ca.pem"
{
step() { echo "## $1"; shift; "$@" 2>&1; echo "exit=$?"; }
step create-domain aws codeartifact create-domain --domain age-gate --query domain.status --output text
step create-repository aws codeartifact create-repository --domain age-gate --repository npm-store --query repository.name --output text
step external-connection aws codeartifact associate-external-connection --domain age-gate --repository npm-store --external-connection public:npmjs --query 'repository.externalConnections[0].status' --output text
step endpoint aws codeartifact get-repository-endpoint --domain age-gate --repository npm-store --format npm --query repositoryEndpoint --output text
ep=$(aws codeartifact get-repository-endpoint --domain age-gate --repository npm-store --format npm --query repositoryEndpoint --output text 2>/dev/null)
tok=$(aws codeartifact get-authorization-token --domain age-gate --query authorizationToken --output text 2>/dev/null); echo "token received: $([ -n "$tok" ] && echo yes || echo no)"
case "$ep" in https://127.0.0.1:"$EMU_PORT"/*) ;; *) echo "not the local emulator; stopping"; exit 3;; esac
echo "## external package through the npm connection"
curl -s --max-time 20 --cacert "$EMU_FILES/ca.pem" -H "Authorization: Bearer $tok" -w ' status %{http_code}\n' "${ep}ms" | head -c 300

# Demo packages, published only to the local emulator checked above.
work=$(mktemp -d "$out/work.XXXX"); rc="$work/npmrc"
( umask 077; printf 'registry=%s\n%s:_authToken=%s\ncafile=%s\nignore-scripts=true\naudit=false\nfund=false\nupdate-notifier=false\ncache=%s\n' \
  "$ep" "${ep#https:}" "$tok" "$EMU_FILES/ca.pem" "$work/cache" >"$rc" )
export npm_config_userconfig="$rc"
pub() { # name version [dependencies json]
  d="$work/pkg/$1-$2"; mkdir -p "$d"
  printf '{"name":"%s","version":"%s","dependencies":%s,"publishConfig":{"registry":"%s"}}' "$1" "$2" "${3:-{\}}" "$ep" >"$d/package.json"
  (cd "$d" && npm publish --registry "$ep" >/dev/null 2>"$work/err"); e=$?
  echo "publish $1@$2 exit=$e"; [ $e = 0 ] || tail -4 "$work/err"
}
echo "## publish demo packages to the emulator"
pub agedemo-leaf 1.0.0; pub agedemo-leaf 2.0.0
pub agedemo-parent 1.0.0 '{"agedemo-leaf":"1.0.0"}'
pub @agedemo/scoped 1.0.0
echo "## publish times the endpoint returns"
curl -s --max-time 20 --cacert "$EMU_FILES/ca.pem" -H "Authorization: Bearer $tok" "${ep}agedemo-leaf" | node -p 'JSON.stringify(JSON.parse(require("fs").readFileSync(0)).time)'
echo "## status for each name form"
for n in agedemo-leaf agedemo-parent/node_modules/agedemo-leaf @agedemo/scoped @agedemo%2Fscoped; do
  echo "$n -> $(curl -s -o /dev/null -w '%{http_code}' --max-time 20 --cacert "$EMU_FILES/ca.pem" -H "Authorization: Bearer $tok" "${ep}$n")"; done
export CODEARTIFACT_NPM_ENDPOINT="$ep" CODEARTIFACT_AUTH_TOKEN="$tok" QUARANTINE_HOURS=72 SSL_CERT_FILE="$EMU_FILES/ca.pem"
root=$PWD
lock() { # label, package.json
  mkdir -p "$work/app-$1"; printf '%s' "$2" >"$work/app-$1/package.json"; cd "$work/app-$1"
  echo "## lockfile: $1"; npm install --package-lock-only >/dev/null 2>"$work/err"; e=$?; echo "npm exit=$e"; [ $e = 0 ] || tail -3 "$work/err"
  if [ $e = 0 ]; then
    node -e 'const l=JSON.parse(require("fs").readFileSync("package-lock.json"));for(const[k,v]of Object.entries(l.packages))if(k)console.log("  ",k,v.name||"",v.version,v.resolved)'
    echo "-- AWS script"; python3 "$root/vendor/aws_gate_package_age.py" 2>&1 | tail -3; echo "exit=${PIPESTATUS[0]}"
    echo "-- gate.py"; python3 "$root/gate.py"; echo "exit=$?"
  fi; cd "$root"; }
lock nested '{"name":"a","version":"1.0.0","dependencies":{"agedemo-parent":"1.0.0","agedemo-leaf":"2.0.0"}}'
lock alias '{"name":"b","version":"1.0.0","dependencies":{"other-name":"npm:agedemo-leaf@2.0.0"}}'
lock scoped '{"name":"c","version":"1.0.0","dependencies":{"@agedemo/scoped":"1.0.0"}}'
rm -rf "$work"
} 2>&1 | sed -u "s/000000000000/ACCOUNT/g" | tee "$out/output.txt"
