FROM node:24.24.0-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci
COPY web ./
RUN npm run build

FROM caddy:2.11.9-alpine
COPY gateway/Caddyfile /etc/caddy/Caddyfile
COPY --from=web /web/dist /srv/web
