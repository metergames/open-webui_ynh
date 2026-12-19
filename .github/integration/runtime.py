"""Exercise the real upstream application with no network outside the test container."""
import json
import os
import secrets
import shutil
import subprocess
import sys
import time
from pathlib import Path

from guest import check_chat, request

PORT = 8080
DATA = Path("/lab/data")
FIXTURE = Path("/lab/fixture.json")


def ready(process):
    for _ in range(150):
        if process.poll() is not None:
            raise RuntimeError(f"Service exited with {process.returncode}")
        try:
            if request(PORT, "/ready")["status"] and request(PORT, "/health/db")["status"]:
                return
        except (OSError, RuntimeError):
            pass
        time.sleep(2)
    raise TimeoutError("Service was not ready in five minutes")


def exercise(mode):
    if mode == "restore":
        # Use a separate copy. Never replace the upgraded data.
        shutil.copytree("/lab/backup", "/lab/restored")
    data = {"restore": "/lab/restored", "fresh": "/lab/fresh"}.get(mode, str(DATA))
    env = dict(os.environ, DATA_DIR=data, OFFLINE_MODE="true", HF_HUB_OFFLINE="1",
               RAG_EMBEDDING_ENGINE="ollama", ENABLE_VERSION_UPDATE_CHECK="false",
               ENABLE_SIGNUP="false", FORWARDED_ALLOW_IPS="127.0.0.1",
               WEBUI_NAME="Open WebUI for YunoHost", ENV="prod")
    command = ["/lab/venv/bin/open-webui", "serve", "--host", "127.0.0.1", "--port", str(PORT)]
    with open("/tmp/service.log", "w") as log:
        service = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env)
        try:
            ready(service)
            print(f"{mode} readiness and database checks passed", flush=True)
            if mode == "fresh":
                return
            if mode == "seed":
                login = {"email": "fixture@example.com", "password": secrets.token_urlsafe(24) + "Ab1!"}
                session = request(PORT, "/api/v1/auths/signup", dict(login, name="Migration Fixture"))
                chat_id = check_chat(PORT, session["token"], mode, "")
                FIXTURE.write_text(json.dumps([login, chat_id]))
            else:
                login, chat_id = json.loads(FIXTURE.read_text())
                session = request(PORT, "/api/v1/auths/signin", login)
                check_chat(PORT, session["token"], mode, chat_id)
            print(f"{mode} local sign-in and chat verification passed", flush=True)
        except Exception:
            # Never publish the full service log or generated credentials.
            for line in Path("/tmp/service.log").read_text(errors="replace").splitlines()[-60:]:
                if line.startswith(("ImportError:", "ModuleNotFoundError:", "RuntimeError:", "OSError:")):
                    print(line[:200])
            raise
        finally:
            service.terminate()
            service.wait(timeout=30)
    if mode == "seed":
        shutil.copytree(DATA, "/lab/backup")


if __name__ == "__main__":
    exercise(sys.argv[1])
