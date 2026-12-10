"""Start Fence for the real-Gen3 test, with users, tokens and IndexD records.

Runs in the Fence image built from FENCE_SOURCE. It writes a local config, creates
a signing key, migrates the database, syncs e2e/real-gen3/user.yaml into Arborist,
writes one access token per test user to TOKENS_DIR, registers the synthetic
files in IndexD with their project authz, then serves Fence on port 8080.
"""

import json
import os
import pathlib
import subprocess
import sys
import time
import urllib.request
import uuid

import requests
from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

HERE = pathlib.Path(__file__).parent
CONFIG = pathlib.Path("/var/www/fence/fence-config.yaml")
KEYS = pathlib.Path("/fence/keys/e2e")
TOKENS = pathlib.Path(os.environ.get("TOKENS_DIR", "/tokens"))
USERS = ("alice", "bob", "carol")
ARBORIST = "http://arborist:8080"
INDEXD = "http://indexd:8080"
INDEXD_AUTH = ("fence", "fence-e2e-pass")


def wait(url):
    for _ in range(120):
        try:
            urllib.request.urlopen(url, timeout=5)
            return
        except OSError:
            time.sleep(2)
    sys.exit(f"{url} did not come up")


def signing_key():
    if (KEYS / "jwt_private_key.pem").exists():
        return
    KEYS.mkdir(parents=True, exist_ok=True)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    (KEYS / "jwt_private_key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.TraditionalOpenSSL,
            serialization.NoEncryption(),
        )
    )
    (KEYS / "jwt_public_key.pem").write_bytes(
        key.public_key().public_bytes(
            serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
        )
    )


def write_config():
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(
        json.dumps(
            {
                "BASE_URL": "http://localhost:3081/user",
                "DB": "postgresql://postgres:postgres@postgres:5432/fence",
                "ENCRYPTION_KEY": Fernet.generate_key().decode(),
                "DEBUG": False,
                "MOCK_AUTH": False,
                "ENABLE_DB_MIGRATION": True,
                "ENABLE_CSRF_PROTECTION": False,
                "SESSION_COOKIE_SECURE": False,
                "ENABLE_PROMETHEUS_METRICS": False,
                "ARBORIST": ARBORIST,
                "INDEXD": INDEXD,
                "INDEXD_USERNAME": INDEXD_AUTH[0],
                "INDEXD_PASSWORD": INDEXD_AUTH[1],
                "AWS_CREDENTIALS": {
                    "e2e-unused": {"aws_access_key_id": "", "aws_secret_access_key": ""}
                },
            }
        )
    )


def fence_create(*args):
    return subprocess.run(
        ["fence-create", *args], check=True, capture_output=True, text=True
    ).stdout


def seed_indexd(files):
    created = 0
    for f in json.loads(pathlib.Path(files).read_text()):
        body = {
            "did": "dg.MMRF/" + str(uuid.uuid5(uuid.NAMESPACE_URL, f["file_id"])),
            "form": "object",
            "size": f["file_size"],
            "file_name": f["file_name"],
            "hashes": {"md5": f["md5sum"]},
            "urls": [f"https://files.example.invalid/{f['file_name']}"],
            "authz": [f["auth_resource_path"]],
            "acl": ["*"],
        }
        r = requests.post(INDEXD + "/index/", json=body, auth=INDEXD_AUTH, timeout=30)
        if r.status_code == 200:
            created += 1
        elif r.status_code != 409:
            sys.exit(f"{f['file_id']}: {r.status_code} {r.text[:200]}")
    print(f"IndexD: registered {created} files", flush=True)


def main():
    signing_key()
    write_config()
    wait(ARBORIST + "/health")
    wait(INDEXD + "/_status")
    from alembic.config import main as alembic_main

    from fence import app, app_init

    app_init(app, config_path=str(CONFIG))
    alembic_main(["--raiseerr", "upgrade", "head"])
    fence_create("sync", "--arborist", ARBORIST, "--yaml", str(HERE / "user.yaml"))
    TOKENS.mkdir(parents=True, exist_ok=True)
    for user in USERS:
        out = fence_create(
            "token-create", "--type", "access_token", "--username", f"{user}@example.org",
            "--scopes", "openid,user,data", "--exp", "86400",
        )
        (TOKENS / user).write_text(out.strip().splitlines()[-1] + "\n")
    print("Fence: synced users and wrote tokens for", ", ".join(USERS), flush=True)
    seed_indexd("/data/files.json")
    app.run(host="0.0.0.0", port=8080, use_reloader=False)


if __name__ == "__main__":
    main()
