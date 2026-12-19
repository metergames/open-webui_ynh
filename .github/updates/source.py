"""Read upstream definitions as data, without extraction or imports."""
import ast
import hashlib
import re
import tarfile
import tomllib
from collections import defaultdict
from dataclasses import dataclass, field

BACKEND = "backend/open_webui/"
KEY = re.compile("[A-Z][A-Z0-9_]*")


def env_key(node):
    if isinstance(node, ast.Call) and node.args and isinstance(node.func, (ast.Attribute, ast.Name)):
        if ast.unparse(node.func) not in {"os.getenv", "getenv", "os.environ.get", "environ.get",
                                        "os.environ.setdefault", "environ.setdefault"}:
            return None
        key = node.args[0]
    elif (isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load)
          and ast.unparse(node.value) in {"os.environ", "environ"}):
        key = node.slice
    else:
        return None
    if isinstance(key, ast.Constant) and isinstance(key.value, str) and KEY.fullmatch(key.value):
        return key.value
    return None


@dataclass
class Snapshot:
    version: str
    project: dict = field(default_factory=dict)
    files: dict = field(default_factory=dict)
    reads: dict = field(default_factory=lambda: defaultdict(set))
    defaults: dict = field(default_factory=lambda: defaultdict(set))
    bindings: dict = field(default_factory=lambda: defaultdict(set))
    config: dict = field(default_factory=dict)
    fallbacks: dict = field(default_factory=dict)
    evidence: dict = field(default_factory=dict)
    skipped: list = field(default_factory=list)
    cli: bool = False
    ready: bool = False
    markers: set = field(default_factory=set)

    def examine(self, name, code, markers=()):
        self.markers.update(m for m in markers if m in code)
        if name.endswith(".sh"):
            for key, default in re.findall(r"\$\{([A-Z][A-Z0-9_]+)([^}]*)\}", code):
                self.reads[key].add(default)
            return
        try:
            tree = ast.parse(code)
        except (SyntaxError, ValueError):
            self.skipped.append(name)
            return
        if name == BACKEND + "__init__.py":
            self.cli = any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
                           and n.name == "serve" and any(a.arg == "port" for a in n.args.args)
                           for n in tree.body)
        if name == BACKEND + "main.py":
            self.ready = bool(re.search(r"""@app\.get\(['"]/ready['"]""", code))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict) and name.endswith("/config.py"):
                for k, v in zip(node.keys, node.values):
                    if isinstance(k, ast.Constant) and isinstance(k.value, str) and "." in k.value:
                        self.config[k.value] = ast.unparse(v)
            if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name):
                target = node.targets[0].id
                if KEY.fullmatch(target):
                    for child in ast.walk(node.value):
                        if key := env_key(child):
                            self.bindings[name, target].add(key)
                            self.reads[key].add(ast.unparse(node.value))
            if key := env_key(node):
                if isinstance(node, ast.Call) and len(node.args) > 1:
                    default = node.args[1]
                    if isinstance(default, ast.Constant):
                        self.defaults[key].add(repr(default.value))
                    fallback = env_key(default)
                    if fallback:
                        self.fallbacks[fallback] = key
                self.reads[key].add(ast.unparse(node))
                self.evidence.setdefault(key, (name, node.lineno))


def inspect(path, version, markers):
    snapshot = Snapshot(version)
    prefix = f"open-webui-{version}/"
    budget = 256 * 1024 * 1024
    with tarfile.open(path, "r|gz") as tar:
        for entry in tar:
            budget -= entry.size
            if budget < 0:
                raise ValueError("Uncompressed archive exceeds review budget")
            if not entry.isfile():
                continue
            name = entry.name.removeprefix(prefix)
            if not entry.name.startswith(prefix) or ".." in name.split("/") or name in snapshot.files:
                raise ValueError("Unexpected archive layout")
            if not (name in {"pyproject.toml", ".env.example", "backend/requirements.txt", "LICENSE"}
                    or name.startswith("backend/") and name.endswith((".py", ".sh", ".sql"))):
                continue
            raw = tar.extractfile(entry).read()
            snapshot.files[name] = hashlib.sha256(raw).digest()
            if name == "pyproject.toml":
                snapshot.project = tomllib.loads(raw.decode())["project"]
            if name.endswith((".py", ".sh")):
                snapshot.examine(name, raw.decode(), markers)
    if not snapshot.project or not snapshot.reads:
        raise ValueError("Source layout changed. Review manually.")
    return snapshot
