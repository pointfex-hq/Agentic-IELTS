FROM node:22-bookworm-slim AS build
WORKDIR /web
COPY apps/web/package.json apps/web/pnpm-lock.yaml apps/web/pnpm-workspace.yaml ./
RUN npm install -g pnpm@11.20.0 && pnpm install --frozen-lockfile
COPY apps/web/src src
COPY apps/web/public public
COPY apps/web/next.config.ts apps/web/tsconfig.json apps/web/tailwind.config.ts ./
RUN pnpm build && pnpm prune --prod

FROM node:22-bookworm-slim
WORKDIR /web
COPY --from=build --chown=node:node /web /web
USER node
EXPOSE 3000
HEALTHCHECK CMD node -e "fetch('http://localhost:3000').then(r=>process.exit(r.ok?0:1)).catch(()=>process.exit(1))"
CMD ["node","node_modules/next/dist/bin/next","start","-H","0.0.0.0"]
