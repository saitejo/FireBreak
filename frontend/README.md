# Firebreak website

The public React site presents the self-hosted agent tool gateway, a local tool-registry configuration builder, an optional Stripe refund calculator, and a design pilot application. The integration guide and operator console are served by the gateway at `/guide` and `/console`.

Run `npm ci`, then `npm run dev` for local development. The Vite proxy forwards `/v1` to the gateway on port 8000. Build with `npm run build` and check with `npm run lint`.

## Tool registry builder

The builder creates a JSON template for `FB_TOOLS` in browser memory. Add tools, set their fixed HTTPS handler URLs, effects and versions, then copy or download the template. It accepts no handler credentials and sends no configuration to the server. Replace every token placeholder with a distinct random credential through your secret manager. Use a trusted backend to issue scoped grants after deployment.

A private read advances the run’s private-read generation. A later external action in that run requires a one-call operator approval, valid for up to five minutes and invalidated by another private read.

The optional Stripe calculator sizes limits for the separate refund adapter.

## Pilot application and checks

The pilot form sends a JSON application to `POST /v1/pilots` with email, company and workflow. No payment or credentials are collected.

With the gateway serving the built site, run `FIREBREAK_URL=http://127.0.0.1:8000 node tests/dashboard.mjs` to check navigation, builder validation, form behavior and responsive widths. The browser test requires Chrome. The isolated release test uses the environment variables documented in its runner.
