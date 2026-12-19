"""Run only in the throwaway package_check guest, with its synthetic LDAP user."""
import http.client
import json
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path


def request(port, path, data=None, token=None):
    # Loopback only. Do not follow redirects or print response bodies or credentials.
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    try:
        conn.request("POST" if data else "GET", path, json.dumps(data) if data else None, headers)
        result = conn.getresponse()
        if result.status != 200:
            if path == "/api/v1/auths/ldap":
                # Only static diagnostic categories may leave the guest.
                body = result.read(4096)
                for message in (b"User not found in the LDAP server", b"Application account bind failed",
                                b"LDAP authentication is not enabled", b"LDAP authentication failed.",
                                b"Authentication failed.",
                                b"User does not have a valid email", b"Failed to configure TLS"):
                    if message in body:
                        print(message.decode(), file=sys.stderr)
            raise RuntimeError(f"{path} returned HTTP {result.status}")
        return json.load(result)
    finally:
        conn.close()


def check_identity(user, password):
    """Verify the checker's synthetic account separately from application login."""
    dn = f"uid={user},ou=users,dc=yunohost,dc=org"
    with tempfile.NamedTemporaryFile() as secret:
        secret.write(password.encode())
        secret.flush()
        result = subprocess.run(["ldapwhoami", "-x", "-H", "ldap://127.0.0.1",
                                 "-D", dn, "-y", secret.name], capture_output=True)
    if result.returncode:
        print("Directory rejected fixture bind", file=sys.stderr)
        return False
    print("Directory accepted fixture bind", file=sys.stderr)
    return True


def probe(mode, user, password, chat_id):
    if mode == "identity":
        if not check_identity(user, password):
            raise SystemExit(1)
        return
    subprocess.run(["systemctl", "is-active", "--quiet", "open-webui.service"], check=True)
    settings = dict(line.split("=", 1) for line in Path("/var/www/open-webui/.env").read_text().splitlines()
                    if line.startswith("PORT="))
    port = int(settings["PORT"])
    deadline = time.monotonic() + 600
    while True:
        try:
            if request(port, "/ready")["status"] is True:
                break
        except (OSError, RuntimeError):
            pass
        if time.monotonic() >= deadline:
            raise TimeoutError("Open WebUI did not become ready")
        time.sleep(3)
    if not password:
        raise RuntimeError("Missing LDAP fixture password")
    try:
        session = request(port, "/api/v1/auths/ldap", {"user": user, "password": password})
    except RuntimeError:
        check_identity(user, password)
        app_log = Path("/var/log/open-webui/open-webui.log")
        if app_log.is_file():
            with app_log.open("rb") as stream:
                stream.seek(max(0, app_log.stat().st_size - 65536))
                for line in stream:
                    if b"LDAP authentication error:" in line:
                        for reason in (b"invalid attribute", b"invalid server address", b"invalid filter",
                                       b"connection refused", b"socket", b"constraint", b"has no attribute",
                                       b"unsupported hash", b"not supported", b"not found"):
                            if reason in line.lower():
                                print("LDAP exception", reason.decode(), file=sys.stderr)
        # Check the package filter with the same anonymous access as Open WebUI.
        query = (f"(&(uid={user})(objectclass=posixAccount)"
                 "(permission=cn=open-webui.main,ou=permission,dc=yunohost,dc=org))")
        result = subprocess.run(["ldapsearch", "-LLL", "-x", "-H", "ldap://127.0.0.1",
                                 "-b", "dc=yunohost,dc=org", query, "uid"], capture_output=True)
        if result.returncode:
            print("LDAP query failed", file=sys.stderr)
        elif b"uid: " in result.stdout:
            print("LDAP filter matched", file=sys.stderr)
        else:
            print("LDAP filter empty", file=sys.stderr)
        raise
    token = session["token"]
    if not token:
        raise RuntimeError("Expected bearer session for the disposable LDAP user")
    print(check_chat(port, token, mode, chat_id))


def check_chat(port, token, mode, chat_id):
    message = "YunoHost migration fixture"
    if mode == "seed":
        key = str(uuid.uuid4())
        entry = {"id": key, "parentId": None, "childrenIds": [], "role": "user",
                 "content": message, "timestamp": int(time.time())}
        chat = {"title": "Preservation test", "history": {"currentId": key, "messages": {key: entry}}}
        chat_id = request(port, "/api/v1/chats/new", {"chat": chat}, token)["id"]
    uuid.UUID(chat_id)
    result = request(port, f"/api/v1/chats/{chat_id}", token=token)
    messages = result["chat"]["history"]["messages"]
    if not any(item["content"] == message for item in messages.values()):
        raise RuntimeError("Existing chat message was lost")
    return chat_id


if __name__ == "__main__":
    probe(sys.argv[1], sys.argv[2], sys.stdin.readline().rstrip("\n"), sys.argv[3])
