# Specialist UI acceptance

`specs/specialist.spec.ts` covers the UI full chain for `E2E-SPEC-01`:

1. Create a custom expert in the real WorkSwarm UI.
2. Bind the `literature-searcher` skill and the non-default `sdliterature` connector.
3. Open the same expert from the expert card with 「使用」.
4. Select `WS_MODEL` (default `deepseek-v4.1-flash-1017`).
5. Assert that the model calls `mcp_sdliterature_search` and returns a final answer.

Prerequisites:

- WorkSwarm web UI at `WS_BASE_URL` (default `http://localhost:5173`)
- gateway WebSocket at `WS_WS_URL` (default `ws://127.0.0.1:19000/ws`)
- a running WorkSwarm with the Specialist package installed and `sdliterature` connected
- Playwright dependencies installed in this directory (`npm install`)

Run:

```bash
WS_MODEL=deepseek-v4.1-flash-1017 npm test
```

The test creates a temporary expert named `e2e-spec-01-*` and removes it through
`agent_templates.delete` in `finally`. It does not use a mock model or mock MCP.
