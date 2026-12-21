FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

# OCR for scanned PDFs in the ingestion path (spec 008, FR-018): local tesseract only.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml ./
# --extra evals: the OpenInference/OpenTelemetry packages the live app needs to send
# traces to Phoenix (APP_TRACING=1); without them tracing silently stays off.
RUN uv sync --no-dev --extra evals || true

COPY src ./src
COPY configs ./configs

CMD ["uv", "run", "uvicorn", "src.rag.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
