"""Save AWS's published gate script, unedited, from the docs page."""
import hashlib
import html
import re
import urllib.request
from pathlib import Path

URL = "https://docs.aws.amazon.com/codeartifact/latest/ug/package-version-age-gating.html"
TESTED = "e82211f566d54918c7fce6c4140d9b4c342274c846925e67f6260b00d1aefcfa"
page = urllib.request.urlopen(URL, timeout=30).read().decode()
blocks = [html.unescape(re.sub(r"<[^>]+>", "", b)) for b in re.findall(r"<code[^>]*>(.*?)</code>", page, flags=re.S)]
found = [b for b in blocks if "def get_publish_time" in b]
if len(found) != 1:
    raise SystemExit(f"expected 1 script on the page, found {len(found)}")
out = Path(__file__).parent.parent / "vendor" / "aws_gate_package_age.py"
out.write_text(found[0].strip() + "\n")
got = hashlib.sha256(out.read_bytes()).hexdigest()
print(got, out.name)
if got != TESTED:
    raise SystemExit("AWS has changed the sample since 2026-11-30, so the saved results may not apply")
