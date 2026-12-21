
FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /srv
COPY pyproject.toml uv.lock ./
COPY libs/core libs/core
COPY apps/pipeline apps/pipeline
COPY apps/api/pyproject.toml apps/api/
COPY apps/review/pyproject.toml apps/review/
RUN uv sync --locked --no-dev --no-editable --package listening-pipeline

FROM python:3.12-slim-bookworm

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /srv
COPY --from=build /srv/.venv .venv
COPY --from=build /srv/apps/pipeline apps/pipeline
ENV PATH="/srv/.venv/bin:$PATH"
USER 65532:65532
HEALTHCHECK CMD python -c "import listening_core"
ENTRYPOINT ["python"]
