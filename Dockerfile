FROM node:22-alpine
WORKDIR /app/frontend
COPY --chown=node:node frontend/package.json ./
COPY --chown=node:node frontend/public/ ./public/
COPY --chown=node:node frontend/server/ ./server/
RUN mkdir .local && chown node:node .local
USER node
ENV HOST=0.0.0.0 PORT=3000
EXPOSE 3000
CMD ["node", "server/index.mjs"]
