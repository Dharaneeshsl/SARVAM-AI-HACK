FROM node:24-slim AS web
WORKDIR /app/frontend
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM ghcr.io/astral-sh/uv:python3.13-bookworm-slim
WORKDIR /app/backend
COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev
COPY backend/callpilot ./callpilot
COPY --from=web /app/frontend/dist /app/frontend/dist
ENV DATA_DIR=/data PORT=8000
VOLUME /data
EXPOSE 8000
CMD ["sh", "-c", "exec .venv/bin/uvicorn --factory callpilot.main:create_app --host 0.0.0.0 --port $PORT --proxy-headers --log-level warning"]
