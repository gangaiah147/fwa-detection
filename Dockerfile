# FWA Detection Agent API (spec 001). Synthetic data only; no API keys, no LLM.
FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app/src FWA_ROOT=/app \
    FWA_DB=/app/data/runtime/fwa.db FWA_AUDIT_LOG=/app/logs/audit.jsonl \
    FWA_SEED_HISTORY=/app/data/generated/claims_history.csv

WORKDIR /app
RUN pip install --no-cache-dir "numpy>=1.26" "scikit-learn>=1.4" "fastapi>=0.110" "uvicorn>=0.29" "python-multipart>=0.0.9"

COPY config/ config/
COPY data/reference/ data/reference/
COPY src/ src/

# Synthetic claim history (seed 42) for the peer and anomaly population (CL-03).
# Eval labels (fraud_label, scheme) are removed: they never ship in the runtime image (NFR-006).
RUN python -m fwa_agent.generate claims --reference data/reference --out data/generated --seed 42 \
 && rm data/generated/eval_labels.csv \
 && useradd --create-home --uid 10001 fwa \
 && mkdir -p data/runtime logs && chown -R fwa:fwa data/runtime logs

USER fwa
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/health').status==200 else 1)"
CMD ["uvicorn", "fwa_agent.api:app", "--host", "0.0.0.0", "--port", "8000"]
