FROM node:20-alpine
WORKDIR /app
COPY package.json package-lock.json* ./
RUN if [ -f package-lock.json ]; then npm ci; else npm install; fi
COPY . .
EXPOSE 5173
# Serve the production build, not the Vite dev server: the dev client fails in the browser
# (ReferenceError: __SERVER_FORWARD_CONSOLE__), which left the page blank on PC and phone.
CMD ["sh", "-c", "npm run build && npm run preview"]
