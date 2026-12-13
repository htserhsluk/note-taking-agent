"""Initialize local settings without printing a credential or overwriting existing settings."""

import base64
import secrets
from pathlib import Path

root = Path(__file__).resolve().parents[1]
key = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode()
with (root / ".env").open("x", encoding="utf-8") as out:
    out.write(
        (root / ".env.example").read_text().replace("TOKEN_KEY=", "TOKEN_KEY=" + key)
    )
print(
    "Created .env. Fill in the Notion credentials (and model key for hosted use) before starting the live stack."
)
