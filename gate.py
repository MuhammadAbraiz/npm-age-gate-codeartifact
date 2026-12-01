#!/usr/bin/env python3
"""EXPERIMENTAL: not tested on real CodeArtifact. Don't rely on it to protect a real build.

Fails if a package in package-lock.json is too new, or if its age can't be checked. It doesn't change the lockfile.
It doesn't check which registry `npm ci` uses. npm could get a package from a different registry than the one that
gave the publish time. It doesn't require `resolved` or `integrity` either, and checks only the host and the end of
the path in `resolved`, not which repository it points to.
  CODEARTIFACT_NPM_ENDPOINT, CODEARTIFACT_AUTH_TOKEN, QUARANTINE_HOURS (default 72)
Exit codes: 0 = all checked and old enough, 1 = too new, 2 = something couldn't be checked,
or the check itself couldn't run.
"""
import json
import os
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from http.client import HTTPException
from urllib.parse import quote, unquote, urlparse


def packages_to_check(lock, registry_hosts):
    """Return ({(name, version): [paths]}, [problems], number of bundled copies)."""
    if lock.get("lockfileVersion") not in (2, 3) or "packages" not in lock:
        return {}, [f"lockfileVersion {lock.get('lockfileVersion')} is not supported; use 2 or 3"], 0
    found, problems, bundled = {}, [], 0
    for path, info in lock["packages"].items():
        # "" is the project. Links and paths without node_modules are local workspaces.
        if "node_modules/" not in path or info.get("link"):
            continue
        if info.get("inBundle"):  # shipped inside its parent's tarball, so the parent's age covers it
            bundled += 1
            continue
        # `name` is set when the folder name isn't the package name (an npm alias).
        name = info.get("name") or path.rsplit("node_modules/", 1)[1]
        version = info.get("version")
        if not version:
            problems.append(f"{path}: no version")
            continue
        resolved = info.get("resolved")
        if resolved:
            url = urlparse(resolved)
            tarball = f"/{name}/-/{name.rsplit('/', 1)[-1]}-{version}.tgz"
            if url.scheme != "https" or url.hostname not in registry_hosts or not unquote(url.path).endswith(tarball):
                problems.append(f"{path}: doesn't resolve to {name}@{version} in an allowed registry")
                continue
        found.setdefault((name, version), []).append(path)
    return found, problems, bundled


def site(url):
    u = urlparse(url)
    return u.scheme, u.hostname, u.port or {"https": 443, "http": 80}.get(u.scheme)


class SameSiteRedirects(urllib.request.HTTPRedirectHandler):
    """urllib sends the token again when it follows a redirect, so never follow one to a different site."""
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if site(newurl) != site(req.full_url):
            raise urllib.error.HTTPError(req.full_url, code, "redirected to a different site", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = urllib.request.build_opener(SameSiteRedirects)


def check_endpoint(endpoint):
    """The token must not be sent unencrypted. Plain HTTP is only for tests on this machine."""
    scheme, host, _ = site(endpoint)
    if not host or not (scheme == "https" or scheme == "http" and host == "127.0.0.1"):
        raise ValueError("CODEARTIFACT_NPM_ENDPOINT must use HTTPS")


def fetch_times(endpoint, token, name, tries=3):
    url = f"{endpoint.rstrip('/')}/{quote(name, safe='@')}"  # @scope/name -> @scope%2Fname
    req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    for attempt in range(1, tries + 1):
        try:
            with OPENER.open(req, timeout=30) as resp:
                data = json.load(resp)
            if not isinstance(data, dict):
                raise ValueError("the registry's reply isn't a JSON object")
            return data.get("time") or {}
        except urllib.error.HTTPError as e:
            if e.code < 500 and e.code != 429 or attempt == tries:
                raise
        except (OSError, HTTPException):  # URLError, timeouts, dropped connections and cut-off replies
            if attempt == tries:
                raise
        time.sleep(attempt)


def main(lock_path="package-lock.json"):
    endpoint, token = os.environ["CODEARTIFACT_NPM_ENDPOINT"], os.environ["CODEARTIFACT_AUTH_TOKEN"]
    check_endpoint(endpoint)
    hours = int(os.environ.get("QUARANTINE_HOURS", "72"))
    if hours <= 0:
        raise ValueError("QUARANTINE_HOURS must be above 0")
    with open(lock_path) as f:
        lock = json.load(f)
    # npm swaps registry.npmjs.org for the configured registry by default (replace-registry-host).
    hosts = {"registry.npmjs.org", urlparse(endpoint).hostname}
    found, problems, bundled = packages_to_check(lock, hosts)
    now = datetime.now(timezone.utc)
    cutoff, too_new, cache = now - timedelta(hours=hours), [], {}
    for (name, version), paths in sorted(found.items()):
        where = f"{name}@{version} ({', '.join(paths)})"
        if name not in cache:
            try:
                cache[name] = fetch_times(endpoint, token, name)
            except (OSError, HTTPException, ValueError) as e:
                cache[name] = e
        times = cache[name]
        if isinstance(times, Exception):
            problems.append(f"{where}: registry lookup failed: {times}")
            continue
        try:
            published = datetime.fromisoformat(times[version].replace("Z", "+00:00"))
            if published.tzinfo is None:
                raise ValueError
        except (KeyError, AttributeError, TypeError, ValueError):
            problems.append(f"{where}: no usable publish time")
            continue
        if published > cutoff:
            too_new.append(f"{where}: published {(now - published).total_seconds() / 3600:.0f}h ago")
    print(f"{len(found)} package versions found, {len(too_new)} too new, {len(problems)} problems, "
          f"{bundled} bundled copies skipped, window {hours}h")
    for line in too_new:
        print("TOO NEW ", line)
    for line in problems:
        print("UNKNOWN ", line)
    return 2 if problems else 1 if too_new else 0


def run(*args):
    try:
        return main(*args)
    except Exception as e:  # Python's own exit code for a crash is 1, which means "too new" here
        print(f"ERROR    the check couldn't run: {type(e).__name__}: {e}")
        return 2


if __name__ == "__main__":
    sys.exit(run(*sys.argv[1:]))
