import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parent.parent
SCRIPTS = REPO / "scripts"
SOURCE_SHA = "a" * 40

sys.path.insert(0, str(SCRIPTS))


def load_script(name, filename):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / filename)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# Stands in for curl: answers the source commit lookup from source.json and serves the
# files that the build asks for from upstream/. Records every requested URL in urls.log.
CURL_STUB = """#!/usr/bin/env python3
import pathlib, re, shutil, sys

root = pathlib.Path(__file__).parent.parent
args = sys.argv[1:]
urls = [a for a in args if a.startswith("https://")]
if "--config" in args:
    config = pathlib.Path(args[args.index("--config") + 1]).read_text()
    pairs = re.findall(r'url = "(.*)"\\noutput = "(.*)"', config)
    urls += [url for url, _ in pairs]
    for url, output in pairs:
        source = root / "upstream" / (url.split("/")[-2] + ".json")
        if source.exists():
            shutil.copy(source, output)
with open(root / "urls.log", "a") as log:
    log.writelines(url + "\\n" for url in urls)
if any("api.github.com" in url for url in urls):
    source = root / "source.json"
    if not source.exists():
        sys.exit(22)
    print(source.read_text())
"""


def write_executable(path, body):
    path.write_text(body)
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def workdir(tmp_path):
    """An empty build directory with a `curl` stub, so builds run offline.

    write_asns() sets the data that the stub serves, set_source_age() how old it is.
    """
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    write_executable(bin_dir / "curl", CURL_STUB)
    (tmp_path / "upstream").mkdir()
    work = tmp_path / "work"
    (work / "crowdsec").mkdir(parents=True)
    shutil.copy(REPO / "crowdsec" / "docker_crowdsec_ban_import.sh", work / "crowdsec")
    set_source_age(work, days=1)
    return work


def set_source_age(work, days):
    date = datetime.now(timezone.utc) - timedelta(days=days)
    commit = {"committer": {"date": date.strftime("%Y-%m-%dT%H:%M:%SZ")}}
    (work.parent / "source.json").write_text(json.dumps([{"sha": SOURCE_SHA, "commit": commit}]))


def build_env(work):
    """Environment with the offline curl stub (kept next to the work dir) first on PATH."""
    bin_dir = work.parent / "bin"
    return {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}


def write_asns(work, entries, prefixes):
    """entries: asn.json content; prefixes: {asn: [cidr, ...]} served as upstream data."""
    (work / "asn.json").write_text(json.dumps(entries))
    for asn, nets in prefixes.items():
        v4 = [n for n in nets if ":" not in n]
        v6 = [n for n in nets if ":" in n]
        data = {"prefixes": {"ipv4": v4, "ipv6": v6}}
        (work.parent / "upstream" / f"{asn}.json").write_text(json.dumps(data))


def run_build(work, *, env=None):
    return subprocess.run(
        ["bash", str(SCRIPTS / "build-blocklist.sh")],
        cwd=work,
        env={**build_env(work), **(env or {})},
        capture_output=True,
        text=True,
    )


def run_full_build(work):
    result = run_build(work)
    assert result.returncode == 0, result.stderr
    for cmd in (
        ["bash", str(SCRIPTS / "build-crowdsec.sh")],
        [sys.executable, str(SCRIPTS / "build-formats.py")],
        [sys.executable, str(SCRIPTS / "build-manifest.py"), "--out", "public/manifest.json"],
    ):
        result = subprocess.run(cmd, cwd=work, env=build_env(work), capture_output=True, text=True)
        assert result.returncode == 0, result.stderr
