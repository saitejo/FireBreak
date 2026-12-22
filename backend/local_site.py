"""Start the website only, with an owner-only persistent local sales inbox."""
import os
import secrets
from pathlib import Path

import uvicorn

from backend.gateway import WEB, create_app


def main():
    if not (WEB / "index.html").is_file():
        raise SystemExit("Build the frontend first.")
    root = Path(".local-site").resolve()
    root.mkdir(mode=0o700, exist_ok=True)
    if root.stat().st_mode & 0o077:
        raise SystemExit("Make .local-site private to its owner before starting.")
    token = root / "inbox-token"
    if not token.exists():
        with os.fdopen(os.open(token, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            file.write(secrets.token_urlsafe(32))
    if token.is_symlink() or token.stat().st_mode & 0o077:
        raise SystemExit("The inbox-token file must be private to its owner.")
    app = create_app({"FB_MODE": "site", "DATA_DIR": root, "FB_INBOX_TOKEN": token.read_text().strip()})
    print(f"Website only. Private inbox token file: {token}")
    uvicorn.run(app, host="127.0.0.1", port=18396, proxy_headers=False, access_log=False)


if __name__ == "__main__":
    main()
