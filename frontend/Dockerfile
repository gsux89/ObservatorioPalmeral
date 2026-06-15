# Observatorio del Palmeral — frontend (Vite/React → nginx)
#
# Build arg:
#   VITE_API_BASE_URL  Base URL of the backend API.
#                      Leave empty ("") so nginx proxies /api/* at runtime.
#                      Set to an absolute URL (https://api.example.com) if the
#                      frontend and backend are served from different origins.

# ── Stage 1: build ────────────────────────────────────────────────────────────
FROM node:20-slim AS builder

WORKDIR /app

# Install deps first (cached layer; only re-runs when package files change)
COPY package.json package-lock.json ./
RUN npm ci

# Copy source and build
COPY index.html tsconfig.json tsconfig.node.json vite.config.ts ./
COPY src/ src/

ARG VITE_API_BASE_URL=""
ENV VITE_API_BASE_URL=$VITE_API_BASE_URL

RUN npm run build

# ── Stage 2: serve ────────────────────────────────────────────────────────────
FROM nginx:1.27-alpine AS runtime

# Replace the default nginx config with our SPA + proxy config
COPY nginx.conf /etc/nginx/conf.d/default.conf

# Copy the compiled Vite output
COPY --from=builder /app/dist /usr/share/nginx/html

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
    CMD wget -qO- http://localhost/index.html > /dev/null || exit 1
