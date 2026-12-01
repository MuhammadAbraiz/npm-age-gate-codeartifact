"""Run AWS's published script and gate.py on the same real npm lockfiles.

`aws` is what the published script did when we ran it. `ours` is what gate.py must do.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from gate import check_endpoint, packages_to_check
from registry import TOKEN, Registry, ago

ROOT = Path(__file__).parent.parent
OLD, NEW = ago(24 * 365), ago(1)
HOSTS = {"registry.npmjs.org"}


def run(script, folder, registry):
    env = {"PATH": os.environ["PATH"], "CODEARTIFACT_NPM_ENDPOINT": registry.url,
           "CODEARTIFACT_AUTH_TOKEN": TOKEN, "QUARANTINE_HOURS": "72"}
    p = subprocess.run([sys.executable, str(ROOT / script)], cwd=folder, env=env, capture_output=True, text=True)
    last = (p.stdout + p.stderr).strip().splitlines()[-1]
    print(f"{script} exit={p.returncode} | {p.stdout.strip() or last}")
    return p.returncode, p.stdout + p.stderr


AWS, OURS = "vendor/aws_gate_package_age.py", "gate.py"

# case, lockfile, publish times, AWS script (exit, text), gate.py (exit, text)
CASES = [
    ("top level, old", "plain", {"ms": {"2.1.3": OLD}}, (0, "PASSED: all 1"), (0, "1 package versions found, 0 too new")),
    ("top level, too new", "plain", {"ms": {"2.1.3": NEW}}, (1, "BLOCKED: 1"), (1, "TOO NEW")),
    ("scoped, too new", "scoped", {"@types/ms": {"0.7.34": NEW}}, (1, "BLOCKED: 1"), (1, "TOO NEW")),
    ("nested, all old", "nested", {"debug": {"4.3.4": OLD}, "ms": {"2.0.0": OLD, "2.1.2": OLD}},
     (1, "HTTP Error 404"), (0, "0 too new")),
    ("nested, too new", "nested", {"debug": {"4.3.4": OLD}, "ms": {"2.0.0": OLD, "2.1.2": NEW}},
     (1, "HTTP Error 404"), (1, "ms@2.1.2 (node_modules/debug/node_modules/ms)")),
    ("alias, too new, alias name not in registry", "alias", {"ms": {"2.1.3": NEW}},
     (1, "HTTP Error 404"), (1, "ms@2.1.3 (node_modules/my-ms)")),
    ("alias, too new, old package has the alias name", "alias", {"ms": {"2.1.3": NEW}, "my-ms": {"2.1.3": OLD}},
     (0, "PASSED: all 1"), (1, "ms@2.1.3 (node_modules/my-ms)")),
    ("no publish time", "plain", {"ms": {"2.1.2": OLD}}, (0, "PASSED: all 1"), (2, "no usable publish time")),
    ("v1 lockfile, too new", "v1", {"ms": {"2.1.3": NEW}}, (0, "PASSED: all 0"), (2, "not supported")),
]


@pytest.mark.parametrize("name,fixture,times,aws,ours", CASES, ids=[c[0] for c in CASES])
def test_same_lockfile(name, fixture, times, aws, ours):
    for script, (code, text) in ((AWS, aws), (OURS, ours)):
        with Registry(times) as reg:
            got, out = run(script, ROOT / "fixtures" / fixture, reg)
        assert got == code and text in out, out


def test_workspace_dependency(tmp_path):
    """The lockfile npm made also has a link entry ("x"). Serve a time for it too, so AWS's script isn't
    stopped by a 404 before we can see whether it checks the workspace's own dependency."""
    times = {"ms": {"2.1.3": OLD, "2.0.0": NEW}, "x": {}}
    with Registry(times) as reg:
        code, out = run(AWS, ROOT / "fixtures/workspace", reg)
    assert code == 0 and "PASSED: all 1" in out  # only ms@2.1.3; ms@2.0.0 was never checked
    with Registry(times) as reg:
        code, out = run(OURS, ROOT / "fixtures/workspace", reg)
    assert code == 1 and "packages/x/node_modules/ms" in out


def test_scoped_name_is_encoded():
    with Registry({"@types/ms": {"0.7.34": OLD}}) as reg:
        assert run(OURS, ROOT / "fixtures/scoped", reg)[0] == 0
    assert reg.requests == ["/@types%2Fms"]


def test_retries_503_then_passes():
    with Registry({"ms": {"2.1.3": OLD}}, fail_first=2) as reg:
        assert run(OURS, ROOT / "fixtures/plain", reg)[0] == 0
    assert len(reg.requests) == 3


def test_registry_down_is_not_a_pass(tmp_path):
    with Registry({}, fail_first=99) as reg:
        code, out = run(OURS, ROOT / "fixtures/plain", reg)
    assert code == 2 and "registry lookup failed" in out


@pytest.mark.parametrize("how", ["drop", "cut off"])
def test_retries_a_broken_reply_then_passes(how):
    with Registry({"ms": {"2.1.3": OLD}}, fail_first=2, fail_how=how) as reg:
        assert run(OURS, ROOT / "fixtures/plain", reg)[0] == 0
    assert len(reg.requests) == 3


@pytest.mark.parametrize("how,requests", [("drop", 3), ("cut off", 3), ("not an object", 1)])
def test_broken_replies_are_not_too_new(how, requests):
    with Registry({"ms": {"2.1.3": OLD}}, fail_first=99, fail_how=how) as reg:
        code, out = run(OURS, ROOT / "fixtures/plain", reg)
    assert code == 2 and "registry lookup failed" in out and "Traceback" not in out
    assert len(reg.requests) == requests


@pytest.mark.parametrize("change,folder,text", [
    ({"CODEARTIFACT_NPM_ENDPOINT": None}, "plain", "KeyError"),
    ({}, None, "FileNotFoundError"),
    ({"QUARANTINE_HOURS": "0"}, "plain", "must be above 0"),
], ids=["no endpoint", "no lockfile", "bad window"])
def test_check_that_cannot_run_exits_2(tmp_path, change, folder, text):
    env = {"PATH": os.environ["PATH"], "CODEARTIFACT_NPM_ENDPOINT": "http://127.0.0.1:1/",
           "CODEARTIFACT_AUTH_TOKEN": TOKEN, **change}
    env = {k: v for k, v in env.items() if v is not None}
    p = subprocess.run([sys.executable, str(ROOT / OURS)], cwd=ROOT / "fixtures" / folder if folder else tmp_path,
                       env=env, capture_output=True, text=True)
    assert p.returncode == 2 and text in p.stdout and "Traceback" not in p.stderr


@pytest.mark.parametrize("resolved", [
    "https://example.com/ms/-/ms-2.1.3.tgz", "git+ssh://git@github.com/vercel/ms.git#abc",
    "http://registry.npmjs.org/ms/-/ms-2.1.3.tgz", "https://registry.npmjs.org/other/-/other-2.1.3.tgz",
    "https://registry.npmjs.org/ms/-/ms-9.9.9.tgz", "file:ms.tgz",
], ids=["other host", "git", "http", "other package", "other version", "local file"])
def test_download_that_does_not_match_is_a_problem(resolved):
    lock = json.loads((ROOT / "fixtures/plain/package-lock.json").read_text())
    lock["packages"]["node_modules/ms"]["resolved"] = resolved
    found, problems, _ = packages_to_check(lock, HOSTS)
    assert not found and len(problems) == 1


def test_codeartifact_style_path_is_accepted():
    """URL shape from the docs; a real CodeArtifact lockfile hasn't been tested."""
    lock = json.loads((ROOT / "fixtures/scoped/package-lock.json").read_text())
    host = "d-000000000000.d.codeartifact.us-west-2.amazonaws.com"
    lock["packages"]["node_modules/@types/ms"]["resolved"] = f"https://{host}/npm/repo/@types/ms/-/ms-0.7.34.tgz"
    assert packages_to_check(lock, {host}) == ({("@types/ms", "0.7.34"): ["node_modules/@types/ms"]}, [], 0)


def test_bundled_copy_is_counted():
    lock = json.loads((ROOT / "fixtures/plain/package-lock.json").read_text())
    lock["packages"]["node_modules/ms/node_modules/b"] = {"version": "1.0.0", "inBundle": True}
    assert packages_to_check(lock, HOSTS)[2] == 1


def test_token_is_not_sent_to_another_site_after_a_redirect():
    with Registry({"ms": {"2.1.3": OLD}}) as other, Registry({}, redirect_to=other.url) as reg:
        code, out = run(OURS, ROOT / "fixtures/plain", reg)
    assert other.requests == []  # the other site got no request, so it can't have the token
    assert code == 2 and "redirected to a different site" in out
    assert len(reg.requests) == 1


def test_redirect_on_the_same_site_still_works():
    with Registry({"ms": {"2.1.3": OLD}}, redirect_to="self") as reg:
        code, out = run(OURS, ROOT / "fixtures/plain", reg)
    assert code == 0 and reg.requests == ["/ms", "/moved/ms"], out


@pytest.mark.parametrize("endpoint", ["http://example.com/npm/repo/", "http://127.0.0.1.example.com/", "ftp://127.0.0.1/"],
                         ids=["http", "lookalike host", "ftp"])
def test_endpoint_must_use_https_unless_it_is_this_machine(endpoint):
    with pytest.raises(ValueError, match="must use HTTPS"):
        check_endpoint(endpoint)


def test_https_and_local_test_endpoints_are_allowed():
    check_endpoint("https://example.com/npm/repo/")
    check_endpoint("http://127.0.0.1:4873/")
