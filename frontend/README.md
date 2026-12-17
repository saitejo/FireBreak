# Firebreak dashboard

React 19 + Vite + Tailwind 4. The API serves the built files from `dist/`, so in production there is one container.

```bash
npm ci
npm run dev      # http://localhost:5173, proxies /api, /v1 and /ws to the API on :8000
npm run build    # type-checks, then builds to dist/
```

| Path | What it is |
|---|---|
| `src/App.tsx` | navigation, theme, live WebSocket, boot screen |
| `src/pages/` | one file per page: Overview, Live agent, Threats, Immune lab, Policies, Memory lab, Audit log, Connect |
| `src/components/SystemMap.tsx` | the live architecture map; packets are animated along SVG paths with `requestAnimationFrame` |
| `src/components/IncidentReplay.tsx` | real incidents replayed with and without Firebreak |
| `src/api.ts`, `src/types.ts` | typed client for the HTTP API |

Colours come from CSS variables in `src/index.css`, so light, dark and system themes share one set of components.
