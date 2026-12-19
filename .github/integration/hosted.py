"""Run the pinned YunoHost checker without exposing its logs, credentials or backups."""
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from prepare import prepare, clone

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "updates"))
from manifest import update, validate

LINTER = "8d711afdad74f9af0b6a8ae55192475dcf596557"
CHECKER = "https://github.com/YunoHost/package_check.git"
TESTS = ["PACKAGE_LINTER", "INSTALL", "BACKUP_RESTORE", "UPGRADE", "UPGRADE", "CHANGE_URL"]
PROBES = {102: ["removal"], 103: ["removal", "chat_verified_0", "chat_verified_1"],
          104: ["chat_verified_0"], 105: ["chat_verified_0"], 106: ["domain_config"]}


def git(*args):
    return subprocess.check_output(["git", *args]).decode().strip()


def harden(checker):
    """Adapt only the temporary checker. Abort if a pinned interface changes."""
    def replace(name, before, after, count=1):
        path = checker / name
        code = path.read_text()
        if code.count(before) != count:
            raise ValueError(f"Unexpected interface in {name}")
        path.write_text(code.replace(before, after), newline="\n")

    # Disable the external failure log upload, image lookup and linter self-update.
    replace("lib/tests_coordination.sh",
            'RUN_INSIDE_LXC yunohost tools shell -c "from yunohost.log import log_list, log_share; '
            'log_share(log_list().get(\'operation\')[-1].get(\'path\'))"', ":")
    replace("package_check.sh", "\nfetch_or_upgrade_package_linter\n", "\n")
    replace("lib/common.sh", "\n    set_incus_remote\n", "\n")
    replace("lib/lxc.sh", "security.privileged=true", "security.privileged=false", 2)
    replace("lib/lxc.sh", "security.nesting=true", "security.nesting=false", 2)
    replace("lib/lxc.sh", "\n    _STUFF_TO_RUN_BEFORE_INITIAL_SNAPSHOT\n",
            "\n    _check_fixture_identity || exit 1\n    _STUFF_TO_RUN_BEFORE_INITIAL_SNAPSHOT\n")
    # ICMP is often blocked on cloud VMs. Test the actual service over HTTPS.
    replace("package_check.sh", "\nassert_we_are_connected_to_the_internets\n",
            '\ncurl -fsS --max-time 30 https://repo.yunohost.org/incus/streams/v1/index.json '
            '> /dev/null || exit 1\n')
    # Disable optional image rendering. The machine-readable results remain unchanged.
    replace("lib/analyze_test_results.py", "\nimport imgkit\n", "\n")
    replace("lib/analyze_test_results.py", 'if os.path.exists("/usr/bin/wkhtmltoimage"):', "if False:")
    # Preserve per-test results before package_check cleans up the scratch directory.
    replace("lib/tests_coordination.sh", "    LXC_STOP \"$LXC_NAME\"",
            '    cp "$current_test_results" "./result-$current_test_id.json" || exit 1\n'
            '    LXC_STOP "$LXC_NAME"')
    for script in checker.glob("lib/*.sh"):
        subprocess.run(["bash", "-n", script], check=True)


def plan(lab):
    baseline = git("rev-parse", "origin/main")
    candidate = git("rev-parse", "origin/updates/open-webui")
    if candidate != os.environ["CANDIDATE"]:
        raise ValueError("Candidate moved. Review the new commit before running.")
    # Never run arbitrary scripts from a PR branch. The only permitted package
    # difference is the deterministic three-field manifest change.
    previous = git("show", baseline + ":manifest.toml")
    proposed = git("show", candidate + ":manifest.toml")
    if update(previous, *validate(proposed)) != proposed:
        raise ValueError("Unexpected candidate manifest")
    if git("diff", "--name-only", baseline, candidate, "--", ".", ":(exclude).github") != "manifest.toml":
        raise ValueError("Package changes beyond the manifest require review")
    # One-off trial of the two reviewed fixes on top of this precise candidate.
    trial = "5a3d378a9c04a919b2bc22b7e662b14bd438444f"
    if git("rev-parse", trial + "~~") != candidate:
        raise ValueError("Unexpected trial base")
    candidate = trial
    git("branch", "--no-track", "tested-stable", baseline)
    git("branch", "--no-track", "tested-candidate", candidate)
    prepare(lab, candidate, baseline, CHECKER)
    checker = lab / "checker"
    clone("https://github.com/YunoHost/package_linter.git", checker / "package_linter", LINTER)
    harden(checker)
    (lab / "verified").write_text(f"{baseline} {candidate}")
    print(f"Baseline {baseline}, candidate {candidate}")


def run(lab):
    if os.environ.get("RUNNER_ENVIRONMENT") != "github-hosted" or not (lab / "verified").is_file():
        raise SystemExit("Disposable GitHub runner required")
    env = dict(PATH="/usr/sbin:/usr/bin:/sbin:/bin", HOME=os.environ["HOME"],
               USER=os.environ["USER"], LANG="C.UTF-8", DIST="bookworm",
               YNH_BRANCH="stable", YNHDEV_BACKEND="incus")
    with (lab / "private.log").open("w") as log:
        proc = subprocess.Popen(["./package_check.sh", str(lab / "package")],
                                cwd=lab / "checker", stdout=subprocess.PIPE,
                                stderr=subprocess.STDOUT, env=env, text=True, errors="replace")
        for line in proc.stdout:
            log.write(line)
            # Only emit known stage names. Never relay arbitrary app output into Actions.
            stage = re.search(r"\[Test ([1-6])/6\]", line)
            if stage:
                index = int(stage[1])
                print(f"Starting {index}/6 {TESTS[index-1]}", flush=True)
            for marker in ("Launching new LXC", "Creating initial snapshot", "Reinstalling after removal",
                           "Backup of the application", "Restore after removing", "Restore on a fresh",
                           "Seeding a chat", "Checking readiness", "Tests summary",
                           "Directory rejected fixture bind", "Directory accepted fixture bind"):
                if marker in line:
                    print(marker, flush=True)
        if proc.wait():
            raise SystemExit("Checker stopped early. See sanitized diagnostics.")


def results(lab):
    checker = lab / "checker"
    if not (lab / "verified").exists():
        raise SystemExit("Preparation failed. No lifecycle results.")
    baseline, candidate = (lab / "verified").read_text().split()
    print(f"Baseline `{baseline}` · candidate `{candidate}`\n")
    expected = list(zip(TESTS, ["", "root", "", "", baseline, ""]))
    passed = False
    summary = checker / "results_0.json"
    if summary.is_file():
        try:
            result = json.loads(summary.read_text())
            tests = result["tests"]
            if (result["commit"] == candidate and
                    [(t["test_type"].removeprefix("TEST_"), t["test_arg"]) for t in tests] == expected):
                passed = all(t["main_result"] == "success" for t in tests)
        except (ValueError, KeyError):
            print("Checker did not produce a complete summary.")
    if not passed:
        print("The checker summary was incomplete, mismatched or reported a failure.\n")
    print("| Test | Checker | Extra checks | Seconds |\n| --- | --- | --- | --- |")
    installed = False
    for i, name in enumerate(TESTS, 101):
        file = checker / f"result-{i}.json"
        data = json.loads(file.read_text()) if file.exists() else {}
        ok = data.get("main_result") == "success"
        missing = [key for key in PROBES.get(i, []) if data.get(key) != "success"]
        failed = [key for key in ("chat_seed", "chat_verify", "change_url_command", "domain_config", "upgrade_command",
                                  "backup_command", "restore_command_0", "restore_command_1", "removal", "too_many_warnings",
                                  "install_dir_permissions", "file_manually_modified", "witness",
                                  "alias_traversal") if data.get(key) == "failure"]
        passed &= ok and not missing and "failure" not in data.values()
        extras = "OK" if i in PROBES else "—"
        if failed or missing:
            extras = "Failed " + ", ".join(failed) if failed else "Missing " + ", ".join(missing)
        state = "PASS" if ok else "FAIL" if data else "NOT RUN"
        if i == 102:
            installed = data.get("main_result") == "success"
        elif i > 102 and not installed:
            state = "BLOCKED by install"
            passed = False
        if i == 105:
            name += " FROM STABLE"
        print(f"| {name} | {state} | {extras} | {int(data.get('test_duration', 0))} |")
    if not passed:
        paths = [lab / "private.log", checker / "full_log_0.log"]
        log = "\n".join(p.read_text(errors="replace") for p in paths if p.exists()).lower()
        print("\nSanitized diagnostics")
        for reason in ("No space left", "Permission denied", "Operation not permitted", "not found",
                       "Temporary failure", "Cannot connect", "Failed to launch", "not authorized",
                       "Unable to connect", "Can't find base image", "Failed to create", "not running",
                       "failed to start", "Error: Failed", "does not exist", "Connection refused",
                       "ModuleNotFoundError", "Traceback", "not ready", "HTTP 4", "timed out",
                       "No matching distribution", "Read-only file system", "Killed", "All installs failed",
                       "Failed to install", "Installation failed", "Failed to download", "ReadTimeoutError",
                       "HTTP 502", "HTTP 503", "HTTP 403", "HTTP 401", "HTTP 400", "HTTP 422",
                       "User not found in the LDAP server", "Application account bind failed",
                       "LDAP authentication is not enabled", "Authentication failed.",
                       "User does not have a valid email", "Failed to configure TLS", "Missing LDAP fixture password",
                       "LDAP query failed", "LDAP filter matched", "LDAP filter empty", "unbound variable",
                       "Missing service log directory after restore failure", "LDAP authentication failed.",
                       "Directory accepted fixture bind", "Directory rejected fixture bind",
                       "LDAP exception invalid attribute", "LDAP exception invalid server address",
                       "LDAP exception invalid filter", "LDAP exception connection refused", "LDAP exception socket",
                       "LDAP exception constraint", "LDAP exception has no attribute", "LDAP exception not found",
                       "LDAP exception unsupported hash", "LDAP exception not supported",
                       "Failed at step STDOUT", "Failed to set up standard output", "209/STDOUT",
                       "Starting open-webui", "Unable to start", "No such file or directory",
                       "missing value", "undefined variable", "unreplaced", "unresolved placeholder",
                       "__MAIL__", "Failed to change", "not replaced", "was not provided", "not defined",
                       "timeout reached", "Failed to read", "Failed to start the service",
                       "returned HTTP", "NameError", "KeyError", "ValueError", "Bad Gateway", "failed to match",
                       "does not match", "not become ready", "Existing chat message was lost",
                       "ResolutionImpossible", "requires a different Python", "Failed building wheel"):
            if reason.lower() in log:
                print(f"- {reason}")
        for route, code in sorted(set(re.findall(r"(/api/v1/auths/ldap|/api/v1/chats/new|/ready) returned http (\d{3})", log))):
            print(f"- {route} HTTP {code}")
        for code in sorted(set(re.findall(r"execmainstatus=(\d{1,3})\b", log))):
            print(f"- Service exit status after restore failure {code}")
        raise SystemExit("Incomplete or failed package checks")


if __name__ == "__main__":
    {"prepare": plan, "run": run, "results": results}[sys.argv[1]](Path(os.environ["LAB"]))
