# Daily Discipline — Trading Guard
FastAPI backend for tracking daily trading discipline rules, cycle resets, and lock status on Render.
## Endpoints
 * GET / — Dashboard
 * GET /health — Health check
 * GET /status — Current lock status and metrics
 * GET /calendar — Daily history & overrides
 * PUT /rules — Update rules (X-Admin-Key required)
 * POST /metrics — Update daily metrics (X-Admin-Key required)
 * POST /emergency-unlock — Emergency unlock (X-Admin-Key required)
