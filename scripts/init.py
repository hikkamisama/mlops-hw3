"""Generate only local fixture credentials. Never write provider credentials."""

import os
import secrets
from pathlib import Path

path = Path(".env")
if not path.exists():
    with os.fdopen(
        os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w"
    ) as f:
        for name in [
            "DB_PASSWORD",
            "DOMAIN_KEY",
            "TOKEN_ALICE",
            "TOKEN_ANTON",
            "TOKEN_OLGA",
            "TOKEN_BORIS",
        ]:
            print(name + "=" + secrets.token_hex(24), file=f)
