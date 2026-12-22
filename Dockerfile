FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

# OCR for scanned PDFs in the ingestion path (spec 008, FR-018): local tesseract only.
RUN apt-get update \
    && apt-get install -y --no-install-recommends tesseract-ocr \
    && rm -rf /var/lib/apt/lists/*

COPY pyproject.toml uv.lock ./
# --extra evals: the OpenInference/OpenTelemetry packages the live app needs to send
# traces to Phoenix (APP_TRACING=1); without them tracing silently stays off.
# --frozen: install exactly the versions in uv.lock (the ones the tests ran with), never a
# fresh resolve that may pull an incompatible release.
RUN uv sync --frozen --no-install-project --no-dev --extra evals

COPY src ./src
COPY configs ./configs

CMD ["uv", "run", "uvicorn", "src.rag.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
