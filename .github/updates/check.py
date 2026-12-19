"""Read-only candidate check. Never install the package or run downloaded code."""
import argparse
import base64
import hashlib
import html
import json
import os
import re
import subprocess
import tempfile
import urllib.error
import urllib.request
from pathlib import Path

from manifest import MANIFEST, UPSTREAM, VERSION, archive, number, static_checks, update, validate
from report import markers, report
from resolution import resolve
from source import inspect


def newest(releases):
    return max((r["tag_name"][1:] for r in releases if not r["draft"] and not r["prerelease"]
                and re.fullmatch("v" + VERSION, r["tag_name"])), key=number, default=None)


def latest():
    data = subprocess.check_output(["gh", "api", "--paginate", "--slurp",
                                    f"repos/{UPSTREAM}/releases?per_page=100"])
    return newest(r for page in json.loads(data) for r in page)


def fetch(url, path, limit):
    with urllib.request.urlopen(url, timeout=60) as response, path.open("wb") as out:
        if not response.url.startswith("https://"):
            raise ValueError("Insecure redirect")
        while chunk := response.read(1024 * 1024):
            limit -= len(chunk)
            if limit < 0:
                raise ValueError("Download exceeded size limit")
            out.write(chunk)


def metadata(folder, version, offline):
    path = folder / f"{version}.json"
    if not offline:
        try:
            fetch(f"https://pypi.org/pypi/open-webui/{version}/json", path, 8 * 1024**2)
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return None
            raise
    data = json.loads(path.read_bytes())
    info = data["info"]
    if info["name"].lower().replace("_", "-") != "open-webui" or info["version"] != version:
        raise ValueError("Unexpected PyPI project or version")
    if not any(not f["yanked"] and f["packagetype"] == "bdist_wheel" for f in data["urls"]):
        return None
    return info


def checksum(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def compare(folder, candidate, offline=False, resolver=None):
    text = MANIFEST.read_text()
    current, expected = validate(text)
    if not candidate or number(candidate) <= number(current):
        print(f"No newer stable release than {current}.")
        return
    after = metadata(folder, candidate, offline)
    if not after:
        print(f"SKIPPED — No usable PyPI wheel for {candidate}. Retry later.")
        return
    before = metadata(folder, current, offline)
    if not before:
        raise ValueError("Cannot verify the packaged PyPI baseline")
    paths = [folder / f"{v}.tar.gz" for v in (current, candidate)]
    if not offline:
        for path, version in zip(paths, (current, candidate)):
            fetch(archive(version), path, 128 * 1024**2)
    if checksum(paths[0]) != expected:
        raise ValueError("Packaged archive does not match manifest")
    digest = checksum(paths[1])
    updated = update(text, candidate, digest)
    if validate(updated)[1] != checksum(paths[1]):
        raise ValueError("Candidate manifest checksum mismatch")
    old, new = (inspect(path, v, markers()) for path, v in zip(paths, (current, candidate)))
    status, diagnostics = resolve(candidate, resolver) if resolver else ("SKIPPED", "")
    short, details = report(old, new, before, after, status)
    details = diagnostics + "\n" + details
    return {"version": candidate, "digest": digest, "report": short}, details


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--offline", type=Path, help="Directory with both VERSION.json and VERSION.tar.gz pairs")
    parser.add_argument("--version", help="Explicit version for local review")
    parser.add_argument("--details", type=Path)
    parser.add_argument("--resolver", help="Path to uv for a metadata-only Linux dependency check")
    parser.add_argument("--verify", action="store_true", help="Verify the manifest archive only")
    args = parser.parse_args()
    static_checks()
    if args.offline and (not args.version or args.resolver):
        parser.error("--offline requires --version and cannot use --resolver")
    with tempfile.TemporaryDirectory() as tmp:
        if args.verify:
            version, digest = validate(MANIFEST.read_text())
            path = Path(tmp) / "source.tar.gz"
            fetch(archive(version), path, 128 * 1024**2)
            if checksum(path) != digest:
                raise ValueError("Source checksum mismatch")
            print(f"Verified {version} archive")
            return
        result = compare(args.offline or Path(tmp), args.version or latest(), bool(args.offline), args.resolver)
    if not result:
        return
    payload, details = result
    print(payload["digest"], payload["report"], sep="\n")
    if args.details:
        args.details.write_text(details, encoding="utf-8")
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as summary:
            print(payload["report"], "\n\n<pre>", html.escape(details[:150000]), "</pre>", file=summary)
    if not args.version and os.getenv("GITHUB_OUTPUT"):
        encoded = base64.b64encode(json.dumps(payload).encode()).decode()
        with open(os.environ["GITHUB_OUTPUT"], "a") as out:
            print(f"candidate={encoded}", file=out)


if __name__ == "__main__":
    main()
