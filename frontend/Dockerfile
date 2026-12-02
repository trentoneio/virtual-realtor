FROM node:22-alpine AS build
WORKDIR /app
COPY package.json package-lock.json ./
RUN npm ci
COPY . .
RUN npm run build

# Runs as the unprivileged nginx user (uid 101): 8080 for the LAN,
# 8081 for the Cloudflare tunnel (see nginx.conf).
FROM nginxinc/nginx-unprivileged:1.30-alpine
COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY realtor-site.conf /etc/nginx/realtor-site.conf
COPY --chmod=755 40-realtor-hosts.sh /docker-entrypoint.d/40-realtor-hosts.sh
COPY --from=build /app/dist /usr/share/nginx/html
EXPOSE 8080 8081
