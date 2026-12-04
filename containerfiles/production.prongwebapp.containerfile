# Containerfile for production deployment
FROM node:lts-alpine AS build-stage
WORKDIR /app
COPY /generator_web_app/package*.json ./
RUN npm install
COPY /generator_web_app/. .
RUN npm run build

# production stage
FROM nginx:stable-alpine AS production-stage
COPY --from=build-stage /app/dist /usr/share/nginx/html
COPY /generator_web_app/20-env.sh /docker-entrypoint.d/20-env.sh
RUN chmod +x /docker-entrypoint.d/20-env.sh
EXPOSE 6900
CMD ["nginx", "-g", "daemon off;"]
