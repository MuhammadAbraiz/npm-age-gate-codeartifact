"""Run AWS's script and gate.py on the same lockfiles and print what each one did."""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from registry import TOKEN, Registry, ago  # noqa: E402

OLD, NEW = ago(24 * 365), ago(1)
CASES = [  # what the lockfile contains, fixture, publish times, should the build stop?
    ("top-level package, 1h old", "plain", {"ms": {"2.1.3": NEW}}, True),
    ("nested package, all old", "nested", {"debug": {"4.3.4": OLD}, "ms": {"2.0.0": OLD, "2.1.2": OLD}}, False),
    ("nested package, 1h old", "nested", {"debug": {"4.3.4": OLD}, "ms": {"2.0.0": OLD, "2.1.2": NEW}}, True),
    ("alias to a 1h-old package", "alias", {"ms": {"2.1.3": NEW}, "my-ms": {"2.1.3": OLD}}, True),
    ("workspace dependency, 1h old", "workspace", {"ms": {"2.1.3": OLD, "2.0.0": NEW}}, True),
    ("no publish time", "plain", {"ms": {"2.1.2": OLD}}, True),
]


def outcome(script, fixture, times):
    with Registry(times) as reg:
        env = {"PATH": os.environ["PATH"], "CODEARTIFACT_NPM_ENDPOINT": reg.url,
               "CODEARTIFACT_AUTH_TOKEN": TOKEN, "QUARANTINE_HOURS": "72"}
        p = subprocess.run([sys.executable, ROOT / script], cwd=ROOT / "fixtures" / fixture,
                           env=env, capture_output=True, text=True)
    return f"exit {p.returncode}" + (" (crash)" if "Traceback" in p.stderr else "")


print(f"{'lockfile contains':<32}{'should':<8}{'AWS sample':<18}gate.py")
for name, fixture, times, stop in CASES:
    aws = outcome("vendor/aws_gate_package_age.py", fixture, times)
    ours = outcome("gate.py", fixture, times)
    print(f"{name:<32}{'stop' if stop else 'pass':<8}{aws:<18}{ours}")
