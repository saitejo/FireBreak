# Firebreak website

The public React site presents the self-hosted refund gateway and accepts design partner applications. The integration guide and operator console are served by the gateway at `/guide` and `/console`.

Run `npm install`, then `npm run dev` for local development. The Vite proxy forwards `/v1` to the gateway on port 8000. Build with `npm run build` and check with `npm run lint`.

The pilot form sends a JSON application to `POST /v1/pilots`. It requires a work email, company and workflow description. No payment or credentials are collected.

With the gateway serving the built site, run `FIREBREAK_URL=http://127.0.0.1:8000 node tests/dashboard.mjs` to check navigation, form behavior and responsive widths. The browser test requires Chrome.
