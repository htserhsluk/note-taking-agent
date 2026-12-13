FROM node:22-bookworm-slim AS js
FROM python:3.13-slim-bookworm
COPY --from=js /usr/local/bin/node /usr/local/bin/node
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd -m runner
COPY notes notes
COPY migrations migrations
COPY alembic.ini .
USER runner
ENV PYTHONUNBUFFERED=1
