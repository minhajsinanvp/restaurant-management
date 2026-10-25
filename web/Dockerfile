# Node 22 LTS (Node 20 is EOL; Vitest 5 needs >= 22.12, see package.json "engines").
FROM node:22-alpine AS deps
WORKDIR /app
COPY package.json package-lock.json* ./
RUN npm ci || npm install

FROM node:22-alpine AS builder
WORKDIR /app
# Empty API base = same-origin /api/v1 behind the reverse proxy (lib/apiCore.ts).
# Compose files pass the real value.
ARG NEXT_PUBLIC_API_BASE=
ARG NEXT_PUBLIC_TENANT_BASE_DOMAIN=
# Service-worker version + Sentry release (CI: commit SHA). Empty = build timestamp.
ARG NEXT_PUBLIC_BUILD_ID=
# Frontend error reporting; off when empty (docs/v2/types/pwa.md § Monitoring).
ARG NEXT_PUBLIC_SENTRY_DSN=
ARG NEXT_PUBLIC_SENTRY_ENVIRONMENT=
# Kill switch: 1 = this build unregisters any installed service worker.
ARG NEXT_PUBLIC_DISABLE_SW=
# 1 = `next build` skips its type check + lint (next.config.ts); the deploy script sets it.
ARG SKIP_BUILD_CHECKS=
ENV NEXT_PUBLIC_API_BASE=$NEXT_PUBLIC_API_BASE
ENV NEXT_PUBLIC_TENANT_BASE_DOMAIN=$NEXT_PUBLIC_TENANT_BASE_DOMAIN
ENV NEXT_PUBLIC_BUILD_ID=$NEXT_PUBLIC_BUILD_ID
ENV NEXT_PUBLIC_SENTRY_DSN=$NEXT_PUBLIC_SENTRY_DSN
ENV NEXT_PUBLIC_SENTRY_ENVIRONMENT=$NEXT_PUBLIC_SENTRY_ENVIRONMENT
ENV NEXT_PUBLIC_DISABLE_SW=$NEXT_PUBLIC_DISABLE_SW
ENV SKIP_BUILD_CHECKS=$SKIP_BUILD_CHECKS
ENV NEXT_TELEMETRY_DISABLED=1
COPY --from=deps /app/node_modules ./node_modules
COPY . .
RUN npm run build

FROM node:22-alpine AS runner
WORKDIR /app
ENV NODE_ENV=production
ENV NEXT_TELEMETRY_DISABLED=1
ENV PORT=3000
ENV HOSTNAME=0.0.0.0
COPY --from=builder /app/public ./public
COPY --from=builder --chown=node:node /app/.next/standalone ./
COPY --from=builder --chown=node:node /app/.next/static ./.next/static
# Run as the image's unprivileged `node` user (owns .next for the image cache).
USER node
EXPOSE 3000
CMD ["node", "server.js"]
