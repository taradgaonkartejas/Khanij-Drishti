# Build the landing page and the officer app, then serve both with nginx:
#   /      landing page (../landing, passed in as the "landing" build context by docker-compose.yml)
#   /app/  officer app (this folder)
#   /api/  proxied to the FastAPI container
FROM node:22-alpine AS landing-build
WORKDIR /landing
COPY --from=landing package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY --from=landing index.html tsconfig.json vite.config.ts ./
COPY --from=landing public ./public
COPY --from=landing src ./src
RUN npm run build

FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY . .
ARG VITE_TERRAIN_DEMO_ENABLED=true
ARG VITE_ARCGIS_API_KEY
ENV VITE_TERRAIN_DEMO_ENABLED=$VITE_TERRAIN_DEMO_ENABLED
ENV VITE_ARCGIS_API_KEY=$VITE_ARCGIS_API_KEY
RUN npm run build

FROM nginx:1.27-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=landing-build /landing/dist /usr/share/nginx/html
COPY --from=build /app/dist/app /usr/share/nginx/html/app
EXPOSE 80
