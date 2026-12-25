# AI Matchmaker — Implementation & Operations

Status: Phases 1–10 implemented. Provider is mocked in automated tests; a real
provider must be configured and smoke-tested before production claims.

## Architecture

`apps/ai/` owns all AI features. Business logic never calls a provider
directly — everything goes through `apps/ai/providers/configured_provider.py`,
which wraps `integrations/ai_provider.py` (Anthropic / Gemini / Neon AI
Gateway, ordered fallbacks) and records an `AIUsageEvent` per call
(tokens, latency, estimated cost).

```
apps/ai/
├── models.py            AIConversation, AIMessage, AIPreference, AIUserSettings,
│                        AIUsageEvent, AIRecommendation, DateSuggestion, DatePlan,
│                        DateFeedback, AIConfig
├── services/
│   ├── safety.py        input screen + shared guardrail prompt fragment
│   ├── memory.py        user-correctable AI preferences
│   ├── compatibility.py grounded compatibility scoring + explanations
│   ├── matchmaking.py   NL → filters → eligible candidates → ranked recs
│   ├── assistant.py     conversational matchmaker (intent routing)
│   ├── bio.py           profile bio suggestions
│   ├── conversation_coach.py  starters / suggest / coach / translate
│   ├── companion.py     relationship companion (non-clinical)
│   └── date_planner.py  ideas, venues, invitation lifecycle
├── providers/configured_provider.py   generate_text + generate_json + metering
└── views.py / serializers.py / urls.py
```

`integrations/places.py` is the venue adapter (Google Places API New, Text
Search). Venue facts come **only** from provider responses — the LLM never
invents names, addresses, ratings or hours.

## API surface (`/api/v1/ai/`)

| Method | Path | Purpose |
|---|---|---|
| GET | `status/` | provider readiness probe |
| POST | `assistant/` | conversational matchmaker |
| GET/DELETE | `conversations/`, `conversations/{id}/`, `conversations/{id}/delete/` | thread history |
| POST | `match-discovery/` | NL → validated filters → ranked, explained recommendations |
| POST | `compatibility/{user_id}/` | grounded compatibility explanation |
| GET/PATCH/DELETE | `preferences/` | AI memory + personalization controls |
| GET | `recommendations/` | past recommendations |
| POST | `recommendations/feedback/` | liked / passed / dismissed |
| POST | `bio-suggestions/` | profile bio rewrites (user approves before saving) |
| POST | `conversation-coach/starters/` | icebreakers for a match |
| POST | `conversation-coach/suggest/` | next-message suggestions (optional user-supplied context) |
| POST | `conversation-coach/coach/` | situation coaching |
| POST | `conversation-coach/translate/` | message translation (en es fr de it pt nl pl uk ru) |
| POST | `companion/` | relationship companion Q&A (private, disclaimed) |
| POST | `dates/suggest/` | date ideas + Places-verified venues for a match |
| POST | `dates/venues/` | Places text search scoped to shared coarse area |
| GET/POST | `dates/` | list / propose date plans |
| POST | `dates/{id}/respond/` | accept / decline (invitee only) |
| POST | `dates/{id}/confirm/` | mutual confirmation (requires accepted) |
| POST | `dates/{id}/cancel/` | cancel pre-confirmation plans |
| POST | `dates/{id}/feedback/` | post-date rating |

All LLM endpoints are throttled (`ai` scope, `AI_RATE_LIMIT_PER_MINUTE`,
default 20/min) and capped per user per 24h (`AI_DAILY_MESSAGE_LIMIT`).

Staff endpoints under `/api/v1/admin-api/ai/`: `stats/`, `health/`,
`config/`, `config/update/`. Read: admin + analytics_viewer. Write: admin
roles only, audited via `AuditLog`. Aggregates only — no conversation content.

## Safety model

- `safety.screen_input` refuses impersonation, fake profiles, send-as-user,
  harassment, explicit-media requests, payment manipulation and prompt
  injection **before** any provider call.
- System prompts forbid inventing users/venues/facts, sending messages as the
  user, and therapeutic claims. The companion always returns a non-therapy
  disclaimer.
- Eligibility: `base_candidate_queryset` excludes blocked, swiped, matched,
  incognito and non-public profiles; compatibility endpoint re-checks.
- Location privacy: date venue search uses coarse city/country labels only;
  exact coordinates are never read into prompts, stored on plans, or returned.
- Recommendations are deduplicated: candidates shown <7d ago or with
  liked/passed/dismissed feedback <30d ago are suppressed; feedback adjusts
  ranking (liked +15%, stale negatives −20%).

## Date plan lifecycle

`proposed → accepted → confirmed` (both participants must consent), or
`declined` / `cancelled`. Only the invitee may respond; confirmation requires
prior acceptance. Feedback is one rating per participant per plan.

## Configuration

```bash
# .env
AI_PROVIDER=anthropic            # anthropic | gemini | neon_ai_gateway | (empty=off)
ANTHROPIC_API_KEY=...
GEMINI_API_KEY=...
NEON_AI_GATEWAY_URL=... NEON_AI_GATEWAY_TOKEN=...
AI_PROVIDER_TIMEOUT=30
AI_RATE_LIMIT_PER_MINUTE=20
AI_DAILY_MESSAGE_LIMIT=200
AI_COST_PER_1M_INPUT_TOKENS=3.0
AI_COST_PER_1M_OUTPUT_TOKENS=15.0
PLACES_PROVIDER=google           # google | (empty = ideas only, no venues)
GOOGLE_PLACES_API_KEY=...
```

Runtime feature flags live in `AIConfig` (singleton) and are editable by
admins at `/admin-portal/ai` (audited).

## Testing

`tests/test_ai_matchmaker.py` (phases 1–4) and `tests/test_ai_phases_5_9.py`
(phases 5–9): 42 tests, provider mocked via `generate_text` patch, Places
adapter monkeypatched. Run:

```bash
cd backend && .venv/bin/python -m pytest tests/test_ai_matchmaker.py tests/test_ai_phases_5_9.py -q
```

## Known limitations / production blockers

- No real provider smoke test has been run in this environment — verify
  `AI_PROVIDER` + key, then hit `/api/v1/ai/status/` and one assistant call.
- Places integration is code-complete but unverified against live Google
  Places; requires `PLACES_PROVIDER=google` + `GOOGLE_PLACES_API_KEY`.
- No calendar/availability integration; `scheduled_for` is user-entered.
- Translation covers 10 languages via the configured LLM, not a dedicated MT API.
- Admin "safety review" of conversations is intentionally not implemented —
  conversations are private; only aggregates are exposed.

## Production acceptance checklist

- [ ] `AI_PROVIDER` + credentials set; `/api/v1/ai/status/` reports `ready: true`
- [ ] One real assistant call and one match-discovery call verified manually
- [ ] `PLACES_PROVIDER=google` + `GOOGLE_PLACES_API_KEY` set; `/api/v1/ai/dates/venues/` returns real venues for a shared-area match
- [ ] `pytest tests/` green on staging DB; migrations applied and rollback-tested (`migrate ai zero` on a scratch DB)
- [ ] OpenAPI schema generates with no new errors (`manage.py spectacular`)
- [ ] Admin portal `/admin-portal/ai` loads for admin + analytics_viewer; config toggle writes an AuditLog entry
- [ ] Frontend: `tsc --noEmit`, `eslint`, `next build` clean
- [ ] Cookie policy verified for the production frontend origin (SameSite/Secure)
- [ ] `AI_DAILY_MESSAGE_LIMIT` / `AI_RATE_LIMIT_PER_MINUTE` tuned for expected load; `AIUsageEvent` cost rates set for real budgets
- [ ] Privacy review: no precise coordinates in prompts/responses; admin sees aggregates only
