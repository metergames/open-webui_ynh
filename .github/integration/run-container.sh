#!/bin/bash
# Application-level checks only. Never mount the repository, credentials or the Docker socket.
set -euo pipefail
mode=$1
lab="$RUNNER_TEMP/owui-runtime"
mkdir -p "$lab"
container=(docker run --rm --cap-drop ALL --security-opt no-new-privileges
           --user "$(id -u):$(id -g)" --pids-limit 512 --memory 9g
           --volume "$lab:/lab")
case "$mode" in
    install)
        version=$2
        [[ $version =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]]
        if [[ ! -d "$lab/venv" ]]; then
            "${container[@]}" owui-test python -m venv venv
        fi
        "${container[@]}" owui-test venv/bin/pip install --no-cache-dir --quiet \
            --only-binary=:all: -r /probe/cpu.txt "open-webui==$version"
        "${container[@]}" --network none owui-test venv/bin/pip check
        "${container[@]}" --network none owui-test venv/bin/python -c '
import importlib.metadata as md
import torch
assert torch.version.cuda is None, "CUDA torch installed"
gpu = [d.name for d in md.distributions() if d.name.lower().startswith(("cuda-", "nvidia-", "triton"))]
if gpu:
    raise SystemExit(f"Unexpected GPU distributions: {gpu}")
print("Open WebUI", md.version("open-webui"), "torch", torch.__version__)'
        du -sh "$lab/venv"
        ;;
    seed|upgrade|restore|fresh)
        "${container[@]}" --network none owui-test venv/bin/python /probe/runtime.py "$mode"
        ;;
    *) exit 2 ;;
esac
