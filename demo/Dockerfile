FROM node:22-bookworm-slim AS client
WORKDIR /build
COPY package.json package-lock.json ./
COPY apps/frontend/package.json apps/frontend/
RUN npm ci --no-audit --no-fund
COPY apps/frontend/ apps/frontend/
COPY apps/backend/app/questionnaires/registry.json apps/backend/app/questionnaires/
ENV EXPO_NO_TELEMETRY=1 EXPO_NO_DOTENV=1 EXPO_PUBLIC_DIARY_DEMO=1 \
    EXPO_PUBLIC_API_BASE_URL=http://127.0.0.1:8095/api
RUN npm exec --workspace apps/frontend -- expo export --platform web --max-workers 2

FROM python:3.12-slim
WORKDIR /app
COPY apps/backend/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY apps/backend/ ./
COPY --from=client /build/apps/frontend/dist/ web/
ENV PYTHONDONTWRITEBYTECODE=1
USER nobody
CMD ["python", "-m", "app.demo.server"]
