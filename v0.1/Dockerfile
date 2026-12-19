FROM python:3.12-slim

COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

WORKDIR /app
COPY pyproject.toml ./
RUN uv pip install --system --no-cache .

COPY config/ ./config/
COPY src/ ./src/
COPY data/ ./data/
COPY nisma-feedback/ ./nisma-feedback/

ENV PORT=8080
ENV DATA_DIR=data
ENV ONTOLOGY_DB_PATH=data/ontologies/brevane_ontology.duckdb
ENV PERSISTENCE_BACKEND=firestore
ENV CRM_BACKEND=duckdb
ENV FIRESTORE_DATABASE=brevane-v01
EXPOSE 8080

CMD ["uvicorn", "src.app.api:app", "--host", "0.0.0.0", "--port", "8080"]
