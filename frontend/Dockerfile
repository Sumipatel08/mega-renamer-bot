FROM node:24-bookworm-slim AS build
WORKDIR /app
COPY package.json ./
RUN corepack enable && corepack yarn install --no-lockfile --non-interactive
COPY . .
RUN corepack yarn build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/build /usr/share/nginx/html
