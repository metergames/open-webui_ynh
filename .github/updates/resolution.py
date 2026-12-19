"""Check the stock Linux dependency graph without installing wheels or building sdists."""
import os
import re
import subprocess
import tempfile
from pathlib import Path

from manifest import number


def resolve(version, executable):
    number(version)
    results = []
    details = []
    with tempfile.TemporaryDirectory() as folder:
        root = Path(folder)
        source = root / "package.in"
        source.write_text(f"open-webui=={version}\n")
        for python in ("3.11", "3.12"):
            output = root / f"{python}.txt"
            cmd = [executable, "--no-config", "pip", "compile", str(source), "--quiet",
                   "--no-build", "--no-python-downloads", "--python-version", python,
                   "--python-platform", "x86_64-manylinux_2_36", "--output-file", str(output)]
            env = {k: v for k, v in os.environ.items() if k not in {"GH_TOKEN", "GITHUB_TOKEN"}}
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=180, env=env)
            if result.returncode:
                details.append(f"Python {python} resolution error\n{result.stderr[:2500]}")
                results.append(f"FAIL {python} (see job summary)")
                continue
            pins = [s for s in output.read_text().splitlines() if re.match(r"^[\w.-]+==", s)]
            if f"open-webui=={version}" not in pins:
                raise ValueError("Resolver omitted the candidate")
            gpu = [s for s in pins if s.startswith(("nvidia-", "cuda-", "triton=="))]
            results.append(f"PASS {python} ({len(gpu)} GPU packages)")
            details.append(f"Python {python} resolved {len(pins)} pins. GPU dependencies\n" + "\n".join(gpu))
    return " · ".join(results), "\n".join(details)
