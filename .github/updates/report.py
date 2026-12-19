"""Static evidence, not a prediction of runtime compatibility."""
import re
import tomllib
from collections import defaultdict
from pathlib import Path

from packaging.requirements import Requirement
from packaging.specifiers import SpecifierSet

from manifest import URL
from source import BACKEND

REVIEW_FIRST = re.compile(
    r"move_chat_history|auth_session|routers/auths\.py|open_webui/(main|__init__)\.py|models/chats\.py"
)


def scripts():
    return {n: Path("scripts", n).read_text() for n in ("install", "upgrade", "backup", "restore", "change_url")}


def markers():
    return {m for code in scripts().values() for m in re.findall(r'--wait_until="([^"]+)"', code)}


def dependencies(lines):
    result = defaultdict(set)
    for line in lines:
        req = Requirement(line)
        result[re.sub("[-_.]+", "-", req.name.lower())].add(str(req))
    return result


def delta(old, new):
    return (new.keys() - old.keys(), old.keys() - new.keys(),
            {key for key in old.keys() & new.keys() if old[key] != new[key]})


def renames(old, new):
    added, removed, _ = delta(old.reads, new.reads)
    pairs = set()
    for binding in old.bindings.keys() & new.bindings.keys():
        before = old.bindings[binding] & removed
        after = new.bindings[binding] & added
        if len(before) == len(after) == 1:
            pairs.add(f"{next(iter(before))} -> {next(iter(after))}")
    return pairs


def brief(keys, limit=5):
    names = [re.sub(r"[^A-Za-z0-9._ >-]", "?", k)[:80] for k in sorted(keys)]
    return ", ".join(names[:limit]) + (f" (+{len(names)-limit})" if len(names) > limit else "") or "none"


def describe(changes):
    return ", ".join(f"{label} {len(keys)}" for label, keys in zip(("added", "removed", "changed"), changes))


def support(project, metadata):
    return {v: all(SpecifierSet(spec).contains(v) for spec in
                   (project["requires-python"], metadata["requires_python"]))
            for v in ("3.11", "3.12", "3.13")}


def show(value):
    return ", ".join(sorted(value)) if isinstance(value, set) else value


def report(old, new, before, after, resolution="SKIPPED"):
    source = f"{URL}/blob/v{new.version}/"
    env = set(re.findall(r"^([A-Z][A-Z0-9_]+)=", Path("conf/.env").read_text(), re.M))
    unit = Path("conf/systemd.service").read_text()
    nginx = Path("conf/nginx.conf").read_text()
    hooks = scripts()
    integration = tomllib.loads(Path("manifest.toml").read_text())["integration"]
    details = []

    def review(label, left, right):
        changes = delta(left, right)
        for kind, keys in zip(("added", "removed", "changed"), changes):
            for key in sorted(keys):
                details.append(f"{label} {kind} {key} | {show(left.get(key, '-'))} -> {show(right.get(key, '-'))}")
        return changes

    result = " · ".join(f"{'PASS' if ok else 'FAIL'} Python {v}" for v, ok in support(new.project, after).items())
    lines = [f"- **Python metadata** Source {old.project['requires-python']} → "
             f"{new.project['requires-python']}, PyPI {before['requires_python']} → {after['requires_python']}. "
             "Install uses system python3. Upgrade reuses the venv."]
    deps = review("PyPI", dependencies(before["requires_dist"]), dependencies(after["requires_dist"]))
    project = review("project", dependencies(old.project["dependencies"]), dependencies(new.project["dependencies"]))
    lines.append(f"- **REVIEW** [PyPI](https://pypi.org/project/open-webui/{new.version}/) {describe(deps)}. "
                 f"[pyproject]({source}pyproject.toml) {describe(project)}. "
                 f"Changed requirements — {brief(deps[2])}. Check torch/CUDA disk usage.")
    reads = review("env", old.reads, new.reads)
    literal = delta(old.defaults, new.defaults)[2]
    for key in sorted(literal):
        change = f"{key} {show(old.defaults[key])} -> {show(new.defaults[key])}"
        details.append(f"Literal default {change}")
    config = review("config", old.config, new.config)
    aliases = review("fallback", old.fallbacks, new.fallbacks)
    preferred = {f"{key} -> {new.fallbacks[key]}" for key in env & (aliases[0] | aliases[2])}
    lines.append(f"- **REVIEW** Environment reads and defaults — {describe(reads)}. "
                 f"Possible renames by assignment — {brief(renames(old, new))}. "
                 f"[Config mappings]({source}{BACKEND}config.py) — {describe(config)}.")
    for key in sorted(set.union(*reads)):
        snap = new if key in new.evidence else old
        if key in snap.evidence:
            path, line = snap.evidence[key]
            details.append(f"{key} {URL}/blob/v{snap.version}/{path}#L{line}")
    lines.append(f"- **REVIEW** New fallback chains — {len(aliases[0])}. "
                 f"Packaged fallback → preferred name — {brief(preferred)}.")
    lines.append(f"- **REVIEW** Changed literal defaults — {brief(literal)}. "
                 "Check stored overrides before applying new defaults.")
    lines.append(f"- **REVIEW** conf/.env keys losing a read — {brief(env & reads[1])}. "
                 f"Changed expressions — {brief(env & reads[2])}. "
                 f"No direct read found — {brief(env - new.reads.keys())} (may be external).")
    changed = set.union(*delta(old.files, new.files))
    details.extend(f"Source diff {path}" for path in sorted(changed))
    if "LICENSE" in changed:
        lines.append(f"- **REVIEW** [Upstream license]({source}LICENSE) changed. Check attribution and branding.")
    entry = new.project.get("scripts", {}).get("open-webui")
    service = ("venv/bin/open-webui serve --port __PORT__" in unit
               and entry == "open_webui:app" and new.cli and "EnvironmentFile=" in unit)
    lines.append(f"- **{'PASS' if service else 'REVIEW'}** [CLI signature]({source}{BACKEND}__init__.py) "
                 f"against systemd. **REVIEW** Missing startup messages — {brief(markers() - new.markers)}. "
                 + ("Check /ready after migrations." if new.ready else "No /ready route detected."))
    auth = {k for k in set.union(*reads) if re.search("LDAP|AUTH|SSO|SESSION|LOGIN|COOKIE|SIGNUP", k)}
    lines.append(f"- **REVIEW** [Auth]({source}{BACKEND}routers/auths.py) "
                 f"(LDAP {integration['ldap']}, SSO {integration['sso']}) — {brief(auth, 5)}. "
                 "Verify directory permissions and session cookies through nginx.")
    for label, pattern in (("Auth/SSO", r"auth|session|ldap|sso|scim"),
                           ("Proxy/startup", r"main\.py|middleware|socket|start\.sh|__init__\.py"),
                           ("Persistent data", r"/(internal/db|models/|storage/|utils/access_control)"),
                           ("Migrations", r"/migrations?/")):
        files = {p for p in changed if re.search(pattern, p)}
        if files:
            examples = sorted(files, key=lambda p: (not REVIEW_FIRST.search(p), p))
            links = [f"[{brief([Path(p).name])}]({source}{p})" for p in examples[:2]
                     if p in new.files and re.fullmatch(r"[a-zA-Z0-9_./-]+", p)]
            lines.append(f"- **REVIEW** {label} — {len(files)} files touched. " + ", ".join(links))
    if "proxy_set_header Upgrade" not in nginx or "X-Forwarded-Proto" not in nginx:
        lines.append("- **REVIEW** Check forwarded protocol and WebSocket Upgrade headers.")
    if '--template=".env"' not in hooks["upgrade"]:
        lines.append("- **REVIEW** Upgrade does not render .env. Verify persisted settings, DATA_DIR ownership "
                     "and chat history after migration. Check change_url separately.")
    if "DATA_DIR" not in env or "DATA_DIR" not in new.reads:
        lines.append("- **REVIEW** Cannot trace the packaged DATA_DIR through the backend.")
    for name in ("backup", "restore"):
        if any('"$' + key + '"' not in hooks[name] for key in ("install_dir", "data_dir")):
            lines.append(f"- **REVIEW** Check directory coverage in scripts/{name}.")
    if old.skipped or new.skipped:
        lines.append(f"- **SKIPPED** Python files that could not be parsed — {brief(old.skipped + new.skipped)}.")
    migrations = sum("/migrations/" in path for path in changed)
    summary = [
        "| Check | Result |",
        "| --- | --- |",
        "| Manifest, PyPI wheel and source digests | PASS |",
        f"| Declared interpreter support | {result} |",
        f"| Linux x86-64 dependency resolution | {resolution} |",
        f"| Service command and port | {'PASS' if service else 'REVIEW'} (static) |",
        f"| Database changes | REVIEW · {migrations} migration files touched |",
        f"| Packaged environment | REVIEW · {brief(env & set.union(*reads))} |",
        "| YunoHost install, upgrade, LDAP, restore and removal | SKIPPED · requires a disposable guest |",
        "",
        "Check chat history, login and service readiness before merging.",
        "",
        "<details><summary>Configuration, dependencies and migration evidence</summary>",
        "", *lines, "", "</details>",
    ]
    return "\n".join(summary), "\n".join(details)
