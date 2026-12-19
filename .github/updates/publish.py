"""Write only a manifest commit and a draft PR in the community fork."""
import base64
import json
import os
import subprocess
from pathlib import Path

from manifest import FORK, MANIFEST, URL, number, update, validate

BRANCH = "updates/open-webui"
BASE = "main"
BOT = "github-actions[bot]"
EMAIL = "41898282+github-actions[bot]@users.noreply.github.com"


def api(path, method="GET", **fields):
    cmd = ["gh", "api", f"repos/{FORK}/{path}", "--method", method]
    if fields:
        cmd.extend(["--input", "-"])
    return json.loads(subprocess.check_output(cmd, input=json.dumps(fields).encode() if fields else None))


def git(*args):
    return subprocess.check_output(["git", *args]).decode().rstrip("\n")


def body(current, version, summary, previous=""):
    template = Path(".github/PULL_REQUEST_TEMPLATE.md").read_text()
    problem = (f"The fork packages {current}. Open WebUI released "
               f"[v{version}]({URL}/releases/tag/v{version}). "
               f"[Compare the two releases]({URL}/compare/v{current}...v{version}).")
    solution = (f"Set the manifest to `{version}~ynh1` and update the archive URL and SHA-256. "
                "The existing install and upgrade scripts pick up the new pip version.")
    for placeholder, content in (("<!-- Describe the issue or upstream change. -->", problem),
                                 ("<!-- Describe the proposed change and any migration risks. -->", solution),
                                 ("<!-- Record results and outstanding checks for this revision. -->", summary)):
        if template.count(placeholder) != 1:
            raise ValueError("PR template changed")
        template = template.replace(placeholder, content)
    # Keep review decisions only when the candidate itself has not changed.
    for line in template.splitlines():
        if line.startswith("- [ ] "):
            checked = line.replace("[ ]", "[x]", 1)
            if checked in previous.splitlines():
                template = template.replace(line, checked, 1)
    return template


def needs_commit(original, existing, version, digest):
    if not existing:
        return True
    pending, previous = validate(existing)
    if existing != update(original, pending, previous):
        raise ValueError("Unexpected edits on candidate branch")
    if number(pending) > number(version):
        raise ValueError("Refusing to downgrade the open candidate")
    if pending == version and previous != digest:
        raise ValueError("Archive changed for the same tag. Investigate before continuing.")
    return pending != version


def publish(version, digest, report):
    original = MANIFEST.read_text()
    current, _ = validate(original)
    updated = update(original, version, digest)
    title = f"Bump Open WebUI to v{version}"
    base = git("rev-parse", "HEAD")
    if api(f"git/ref/heads/{BASE}")["object"]["sha"] != base:
        raise ValueError("Stale run. Recheck the latest main.")
    pulls = api(f"pulls?head=metergames:{BRANCH}&state=all&per_page=100")
    opened = [pr for pr in pulls if pr["state"] == "open"]
    pr = opened[0] if opened else None
    if len(opened) > 1 or (pr and (pr["user"]["login"] != BOT or pr["base"]["ref"] != BASE
                                  or pr["head"]["repo"]["full_name"] != FORK or not pr["draft"])):
        raise ValueError("Candidate is under manual control")
    if not pr and any(p["title"] == title and not p["merged_at"] for p in pulls):
        print("Respecting previously closed candidate.")
        return

    refs = api(f"git/matching-refs/heads/{BRANCH}")
    tip = next((r["object"]["sha"] for r in refs if r["ref"] == f"refs/heads/{BRANCH}"), None)
    if pr and pr["head"]["sha"] != tip:
        raise ValueError("Candidate head changed during review")
    existing = None
    parent = base
    if tip and git("merge-base", tip, base) != tip:
        # Never check out, execute or overwrite changes from a candidate.
        if (set(git("log", "--format=%ae", f"{base}..{tip}").splitlines()) != {EMAIL}
                or git("diff", "--name-only", f"{base}...{tip}") != "manifest.toml"):
            raise ValueError("Unmanaged candidate branch")
        parent = tip
        existing = subprocess.check_output(["git", "show", f"{tip}:manifest.toml"]).decode()
    changed = needs_commit(original, existing, version, digest)
    # The same release may need a new tree after a packaging fix on main.
    # Ignore workflow-only changes. Never trust package files from the draft.
    if not changed and git("diff", "--name-only", base, tip, "--", ".",
                           ":(exclude).github", ":(exclude)manifest.toml"):
        changed = True
    previous = (pr["body"] or "") if pr and not changed else ""
    description = body(current, version, report, previous)
    if changed:
        parents = ["-p", parent]
        if parent != base and git("merge-base", parent, base) != base:
            parents.extend(["-p", base])
        MANIFEST.write_bytes(updated.encode())
        git("add", "--", "manifest.toml")
        git("diff", "--cached", "--check")
        tree = git("write-tree")
        commit = git("-c", f"user.name={BOT}", "-c", f"user.email={EMAIL}",
                     "commit-tree", tree, *parents, "-m", title)
        git("push", "origin", f"{commit}:refs/heads/{BRANCH}")
    fields = {"title": title, "body": description}
    if not pr:
        api("pulls", "POST", head=BRANCH, base=BASE, draft=True, **fields)
    elif any(pr[key] != val for key, val in fields.items()):
        api(f"pulls/{pr['number']}", "PATCH", **fields)
    else:
        print("Candidate is already current.")


if __name__ == "__main__":
    if (os.environ["GITHUB_REPOSITORY"] != FORK or os.environ["GITHUB_REF"] != f"refs/heads/{BASE}"
            or os.environ["GITHUB_EVENT_NAME"] not in {"workflow_dispatch", "schedule"}
            or git("remote", "get-url", "--push", "origin").removesuffix(".git") != f"https://github.com/{FORK}"):
        raise SystemExit("Refusing to publish outside the fork default branch workflow")
    candidate = json.loads(base64.b64decode(os.environ["CANDIDATE"], validate=True))
    publish(**candidate)
