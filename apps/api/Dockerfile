FROM ghcr.io/astral-sh/uv:python3.12-bookworm-slim AS build
WORKDIR /srv
COPY pyproject.toml uv.lock ./
COPY libs/core libs/core
COPY apps/api apps/api
COPY apps/review/pyproject.toml apps/review/
COPY apps/web/package.json apps/web/
COPY apps/pipeline/pyproject.toml apps/pipeline/
RUN uv sync --locked --no-dev --no-editable --package listening-api

FROM python:3.12-slim-bookworm
WORKDIR /srv
COPY --from=build /srv/.venv .venv
COPY --from=build /srv/apps/api apps/api
COPY infra/asgi.py infra/asgi.py
ENV PATH="/srv/.venv/bin:$PATH" PYTHONPATH="/srv/apps/api:/srv"
USER 65532:65532
EXPOSE 8000
HEALTHCHECK CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/health',timeout=3)"
CMD ["uvicorn","infra.asgi:app","--host","0.0.0.0","--no-access-log","--no-proxy-headers"]
