import os

from cryptography.fernet import Fernet

os.environ.update(
    DATABASE_URL="sqlite://",
    TOKEN_KEY=Fernet.generate_key().decode(),
    NOTION_PARENT_ID="d47e521c-30f3-4197-83d8-4ce63426c953",
    MAX_ATTEMPTS="3",
    BACKOFF_SECONDS="1",
    BROKER_URL="memory://",
)
