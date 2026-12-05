# Builds one of the React apps (APP=pwa|admin) and serves it with nginx (non-root).
FROM node:22-alpine AS build
ARG APP=pwa
WORKDIR /src
RUN corepack enable
COPY package.json pnpm-workspace.yaml pnpm-lock.yaml ./
COPY apps ./apps
COPY e2e/package.json ./e2e/package.json
RUN pnpm install --frozen-lockfile && pnpm --filter @kural/${APP} build

FROM nginxinc/nginx-unprivileged:1.27-alpine
ARG APP=pwa
COPY --from=build /src/apps/${APP}/dist /usr/share/nginx/html
COPY infra/docker/nginx.conf /etc/nginx/conf.d/default.conf
EXPOSE 8080
