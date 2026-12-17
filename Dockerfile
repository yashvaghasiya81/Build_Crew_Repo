FROM python:3.12-slim

WORKDIR /app

RUN pip install --no-cache-dir uv

COPY pyproject.toml ./
RUN uv sync --no-dev || true

COPY src ./src
COPY configs ./configs

CMD ["uv", "run", "uvicorn", "src.rag.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
