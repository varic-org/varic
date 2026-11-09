# Dev image for the Vite frontend. Built from the REPO ROOT context (see
# docker-compose.yml) because @varic/ui is a source-only npm-workspace package
# hoisted to the root node_modules — a ./frontend-only context can't resolve it.
FROM node:20-alpine

WORKDIR /app

# Copy manifests first so npm install is cached independently of source changes.
COPY package.json package-lock.json ./
COPY apps/frontend/package.json apps/frontend/package.json
COPY apps/control-panel/package.json apps/control-panel/package.json
COPY packages/shared/package.json packages/shared/package.json
COPY packages/ui/package.json packages/ui/package.json

RUN npm ci

COPY . .

EXPOSE 5173

CMD ["npm", "run", "dev", "--workspace", "apps/frontend", "--", "--host"]
