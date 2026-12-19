"""Prepare disposable clones. Do not start containers or run app commands here."""
import argparse
import re
import shutil
import subprocess
import tomllib
from pathlib import Path

PIN = "f7d32cadac3cfced282decede024707fba9e6ec6"
HERE = Path(__file__).resolve().parent


def clone(source, dest, revision):
    subprocess.run(["git", "clone", "--no-local", "-n", "-c", "core.autocrlf=false",
                    "--", source, dest], check=True)
    subprocess.run(["git", "-C", dest, "checkout", "--detach", revision], check=True)


def prepare(folder, candidate, baseline, checker):
    folder.mkdir()
    app, runner = folder / "package", folder / "checker"
    clone(str(Path.cwd()), app, candidate)
    clone(checker, runner, PIN)
    prior = subprocess.check_output(["git", "-C", app, "show", baseline + ":manifest.toml"])
    old = tomllib.loads(prior.decode())
    new = tomllib.loads((app / "manifest.toml").read_text())
    if old["id"] != "open-webui" or new["id"] != old["id"] or old["version"] == new["version"]:
        raise ValueError("Expected distinct Open WebUI stable and candidate packages")
    with (app / "tests.toml").open("a", newline="\n") as tests:
        tests.write(f'\n[default.test_upgrade_from."{baseline}"]\nname = "Upgrade from {old["version"]}"\n')
        tests.write(r'''
[default.curl_tests]
home.path = "/"
home.expect_title = "Open WebUI"
ready.path = "/ready"
ready.expect_content = '"status"\s*:\s*true'
database.path = "/health/db"
database.expect_content = '"status"\s*:\s*true'
''')
    tomllib.loads((app / "tests.toml").read_text())
    # package_check has a preupgrade hook but no corresponding post-upgrade
    # or restore assertions. Wrap only the command boundary in the pinned clone.
    shell = runner / "lib/tests.sh"
    source = shell.read_text()
    target = "_RUN_YUNOHOST_CMD() {"
    if source.count(target) != 1:
        raise ValueError("Unexpected package_check command interface")
    # Start with the package's actual directory permission. The checker adds
    # visitors for its public curl tests, but LDAP also needs a real user grant.
    source = source.replace("init_main_permission=visitors", "init_main_permission=all_users")
    source = source.replace('init_main_permission="visitors"', 'init_main_permission="all_users"')
    patched = source.replace(target, "_ORIGINAL_YUNOHOST_CMD() {") + "\n" + (HERE / "hooks.sh").read_text()
    shell.write_text(patched, newline="\n")
    shutil.copyfile(HERE / "guest.py", runner / "guest.py")
    print(f"Prepared {old['version']} -> {new['version']} at {folder.resolve()}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path, help="New directory outside this checkout")
    parser.add_argument("candidate", help="Full local candidate commit SHA")
    parser.add_argument("baseline", help="Full previous stable package commit SHA")
    parser.add_argument("--checker", default="https://github.com/YunoHost/package_check.git")
    args = parser.parse_args()
    if not all(re.fullmatch("[0-9a-f]{40}", ref) for ref in (args.candidate, args.baseline)):
        parser.error("Provide full commit IDs")
    if args.folder.resolve().is_relative_to(Path.cwd()):
        parser.error("Use a disposable directory outside the repository")
    prepare(args.folder, args.candidate, args.baseline, args.checker)
