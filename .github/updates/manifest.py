"""Package-specific validation and a deliberately narrow manifest edit."""
import re
import tomllib
from pathlib import Path

UPSTREAM = "open-webui/open-webui"
URL = f"https://github.com/{UPSTREAM}"
FORK = "metergames/open-webui_ynh"
MANIFEST = Path("manifest.toml")
VERSION = r"(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)\.(?:0|[1-9][0-9]*)"


def number(version):
    if not re.fullmatch(VERSION, version):
        raise ValueError("Expected a stable major.minor.patch version")
    return tuple(map(int, version.split(".")))


def archive(version):
    number(version)
    return f"{URL}/archive/refs/tags/v{version}.tar.gz"


def validate(text):
    data = tomllib.loads(text)
    if data["id"] != "open-webui" or data["packaging_format"] != 2:
        raise ValueError("Unexpected package")
    version, revision = data["version"].split("~")
    source = data["resources"]["sources"]["main"]
    if (not re.fullmatch(r"ynh[1-9][0-9]*", revision)
            or data["upstream"]["code"] != URL or source["url"] != archive(version)
            or not re.fullmatch("[a-f0-9]{64}", source["sha256"])):
        raise ValueError("Invalid package revision, URL or SHA-256")
    return version, source["sha256"]


def update(text, version, digest):
    old, _ = validate(text)
    if number(version) <= number(old) or not re.fullmatch("[a-f0-9]{64}", digest):
        raise ValueError("Expected a newer stable release with a valid SHA-256")
    expected = tomllib.loads(text)
    source = expected["resources"]["sources"]["main"]
    for section, key, value in ((expected, "version", version + "~ynh1"),
                                (source, "url", archive(version)), (source, "sha256", digest)):
        previous = f'{key} = "{section[key]}"'
        if text.count(previous) != 1:
            raise ValueError(f"Ambiguous or reformatted {key} field")
        text = text.replace(previous, f'{key} = "{value}"')
        section[key] = value
    if tomllib.loads(text) != expected or validate(text) != (version, digest):
        raise ValueError("Unexpected edit")
    return text


def static_checks():
    validate(MANIFEST.read_text())
    tests = tomllib.loads(Path("tests.toml").read_text())
    if tests["test_format"] != 1 or "default" not in tests:
        raise ValueError("Unknown package_check format")
    for name in ("install", "upgrade"):
        script = Path("scripts", name).read_text()
        if ('ynh_read_manifest "version" | cut -d\'~\' -f1' not in script
                or 'venv/bin/pip install open-webui=="$upstream_version"' not in script):
            raise ValueError(f"Review version pin in scripts/{name}")


if __name__ == "__main__":
    static_checks()
