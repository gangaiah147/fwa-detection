# SQL console for the FWA agent's database (spec 006 FR-621). Runs as a sidecar in the fwa-agent pod.
#   Browser: sqlite-web on port 8080 (NodePort 30801), Query tab runs any SQL.
#   Terminal: kubectl exec -it deploy/fwa-agent -n fwa-poc -c db-console -- sqlite3 /app/data/runtime/fwa.db
# Local POC tool only: no login. Synthetic data only.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 HOME=/tmp

RUN apt-get update \
 && apt-get install -y --no-install-recommends sqlite3 \
 && rm -rf /var/lib/apt/lists/* \
 && pip install --no-cache-dir "sqlite-web==0.8.2" \
 && useradd --create-home --uid 10001 fwa

USER 10001
EXPOSE 8080
CMD ["sqlite_web", "/app/data/runtime/fwa.db", "--host", "0.0.0.0", "--port", "8080", "--no-browser"]
