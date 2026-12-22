# Tasks: Model gateway

**Input**: [spec.md](./spec.md), [plan.md](./plan.md). Light testing mode.

- [X] T001 Limits, resting and day counts in `src/rag/shared/model_limits.py`, `configs/model_gateway.yaml`
- [X] T002 [US1] Ordered models, waiting and time budget in `src/rag/shared/llm.py`, `configs/models.yaml`
- [X] T003 [US1] Keys, wiring and the busy message in `src/rag/shared/settings.py`, `src/rag/assistant/`, `src/rag/api/main.py`
- [X] T004 [US2] Trace span, `/ops/models`, status page in `frontend/ops/`, `nginx/nginx.conf`, `docker-compose.yml`
- [X] T005 Security tests FR-008, FR-009
- [X] T006 Live check with 6 people at once (`scripts/parallel_chat_check.py`): 6 of 6, slowest 13.8 s; 12 of 12, slowest 62.9 s (2026-12-22, Gemini and Groq only)
- [X] T008 Load the injection classifier and the model client at startup (FR-010)
- [X] T007 With the NVIDIA key: 10 of 10, slowest 12.2 s; 20 of 20, slowest 28.2 s (2026-12-22)
- [X] T009 Mistral left out: no API access on its free plan (error 402)
