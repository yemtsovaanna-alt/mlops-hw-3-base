"""Create local test credentials once. Never print their values."""
import os
import secrets
from pathlib import Path

path = Path(__file__).resolve().parents[1] / ".nimbus.env"
try:
    descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
except FileExistsError:
    pass
else:
    with os.fdopen(descriptor, "w") as stream:
        for actor in ("ALICE", "ANTON", "OLGA", "BORIS"):
            stream.write(f"NIMBUS_TOKEN_{actor}={secrets.token_urlsafe(32)}\n")
