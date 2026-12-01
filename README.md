# npm age gate for CodeArtifact

I tested AWS's sample npm package age check on lockfiles made by npm, then wrote a version that fixes the problems I found.
`gate.py` reads `package-lock.json` (version 2 or 3) and fails the build if a package version is too new or can't be checked.

## Run the tests

You need Python 3.12, Node and npm. I used npm 10.9.8 and Node 22.23.2. Run these from the repo root:

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt
mkdir -p vendor && python3 scripts/fetch_aws_sample.py   # downloads AWS's script and checks its hash
.venv/bin/python -m pytest -v
python3 scripts/compare.py
scripts/npm_ci_check.sh     # downloads ms@2.1.3 into a temp folder, with install scripts off
```

I didn't copy AWS's script into this repo. The fetch step fails if AWS has changed it since 2026-11-30.
Some tests record AWS's script making mistakes. A passing test means the script still gives that result,
not that the result is right.

## Use the gate

Set `CODEARTIFACT_NPM_ENDPOINT` and `CODEARTIFACT_AUTH_TOKEN`. Set `QUARANTINE_HOURS` if you don't want the default of 72.
Then run `python3 gate.py` before `npm ci`.

| Exit code | Meaning |
|---|---|
| 0 | every package version it checked is old enough |
| 1 | at least one is too new |
| 2 | at least one couldn't be checked, or the check itself couldn't run |

Any exit code except 0 should fail the build. There's no exception list. Bundled packages are counted but not looked up.

## AWS Emulator check (optional)

`scripts/emulator_check.sh RUN_NAME` publishes demo packages to AWS Emulator and stops unless the endpoint is on
`127.0.0.1`. Set `EMULATOR_ENV` to a file that sets `EMU_HOME`, `EMU_BIN`, `EMU_FILES`, `EMU_PORT`, the Region and the
`AWS_*` settings for the emulator. Results are for emulator 1.0.826. Its npm connection didn't fetch public packages.

## Cost and cleanup

Nothing here creates resources in a real AWS account, so there's nothing to clean up on AWS. The npm check deletes its temp folder. The emulator
check deletes its work folder and stops the emulator, but keeps its output in `results/raw/`. To remove the local files,
delete `.venv/`, `vendor/` and `results/raw/`. If you use the gate with your own CodeArtifact repository, AWS's normal charges apply.

## Limits

**I haven't tested this on real CodeArtifact**, other npm versions, or Yarn and pnpm lockfiles. Publish times in the tests come from
a local registry. An old package can still be malicious. Saved output is in `results/`. `gate-tests.txt` is from the
current code. The other files are from before a fix to how `gate.py` handles broken registry replies and its own errors.
Reruns of the comparison and emulator check gave the same results. The fix doesn't affect the npm test.

## Licence

[MIT](LICENSE), Abraiz Bashir.
