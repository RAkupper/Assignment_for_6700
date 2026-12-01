# API reference

The README lists every endpoint with a copy-pasteable `curl`. This page has the
request and response details. The same is served live at `/docs`.

| Method | Path      | Response model   | Description                              |
| ------ | --------- | ---------------- | ---------------------------------------- |
| GET    | `/` | HTML | English prototype interface with clickable evidence citations |
| GET    | `/health` | `HealthResponse` | Liveness check with service version     |
| GET    | `/ready` | `ReadyResponse` | Configured model and enabled retrieval dependencies |
| POST   | `/admin/generate` | `GenerateResponse` | Model completion for a prompt; needs `X-Admin-Key` |
| POST   | `/retrieve` | `list[Hit]` | Team hybrid retrieval; generation must be enabled |
| POST   | `/ask` | `Answer` | Retrieved evidence → LLM answer with sources and a check of each sentence |
| POST   | `/feedback` | 204 | A thumbs up or down on one answer, by its `X-Request-ID` |
| GET    | `/metrics` | Prometheus text | Request, answer, model and retrieval metrics; not served through Caddy |
| GET    | `/docs`   | HTML             | Auto-generated Swagger UI (FastAPI)      |

`HealthResponse` fields:

| Field     | Type          | Example   |
| --------- | ------------- | --------- |
| `status`  | `"ok"`        | `"ok"`    |
| `version` | `str`         | `"0.9.1"` |

`/health` only says the app process is up, so a container can use it as a liveness
probe without depending on the model. `/ready` checks that the configured model
appears in `/models`, using `LLM_CONNECT_TIMEOUT_S` for the request timeout.
When `GENERATION_ENABLED=true`, it also requires an initialized encoder and an
activated, nonempty Qdrant index with matching dense/sparse configuration and
embedding model. It reads a single evidence record without logging its text.
These checks do not generate answers, run embeddings, download models, or load data.
Missing dependencies return 503, model-list timeouts 504, and malformed model
listings 502; `/health` remains available. Success is `{"status":"ready"}` plus
`data_as_of` (the newest eCFR amendment in the index) and `checked_on` (when eCFR was
last checked), which the page shows.
With generation disabled, only the configured model is checked; the development
echo backend remains usable in that mode. Generation readiness rejects echo.
Readiness is a dependency probe, not a replacement for a real-model smoke test:

```bash
curl http://127.0.0.1:8000/ready
```

`POST /admin/generate` takes a `GenerateRequest` body and returns a
`GenerateResponse`. It sends any prompt straight to the model server, so it needs the
`X-Admin-Key` header: 404 when `APP_ADMIN_API_KEY` is unset, 401 for a missing or
wrong key. The model call runs in a worker thread, so `/health` keeps answering while
a slow generation is in flight.

`POST /ask` accepts `question` and optional `k`, `as_of`, `visa_type`, `sources`,
and `include_proposed`. It returns `answer` and `sources`; citation `[1]` refers to
the first source. `POST /retrieve` accepts the same request and returns passages
without generating. Compose enables `GENERATION_ENABLED=true` by default. Both
answer 429 with `Retry-After` once a client goes over its limit, and both send
`Cache-Control: no-store`.
See the [RAG guide](rag-quickstart.md) for configuration and examples.

Open `http://localhost:8000/` for the prototype UI. It uses the same API origin,
displays readiness/errors, and opens source excerpts when a citation is selected.
`/ask` also returns `status`: `answered`, `insufficient_evidence` or
`model_unavailable`. An insufficient-evidence answer says the indexed rules do not
cover the question and points to the school's DSO (or the J-1 Responsible Officer),
without calling the model. When the model is down, times out, or every answer slot
stays busy for `GENERATION_QUEUE_TIMEOUT_S`, the answer says so and `sources` holds
the retrieved passages, so the user still sees the evidence. Only a retrieval
failure is an error (503 with `Retry-After`). Each eCFR source has a `url` to its paragraph on ecfr.gov, dated to `as_of`
when the question is historical.
The prompt asks for a source number on every sentence. The answer is not retried
when one is missing; instead `check` lists every sentence with what code found wrong
with it (`no_source`, `unknown_source`, or `number_not_in_source`), and the page
shows the sentences that failed. A sentence without a number of its own is backed by
the next number in its paragraph (the one before it when the answer puts numbers
first), and its figures are checked against that source; `sources` on each check
lists the numbers behind it. `model` names the model that wrote the answer. The
UI links valid `[N]` labels to evidence cards.

`POST /feedback` takes `{"request_id": "<X-Request-ID of the answer>", "vote":
"up" | "down"}` and answers 204. Only the vote is kept, as the
`app_answer_feedback_total` metric and one log line with the request ID; anything
else in the body is a 422. It shares the `/retrieve` rate limit.

Run `python scripts/smoke_rag.py` against the running Docker stack for a focused
live test. Runtime data lives in named Docker volumes and private `.env` files are gitignored;
committing application code does not include these files.

| Model | Field | Type | Validation or example |
| --- | --- | --- | --- |
| `GenerateRequest` | `prompt` | `str` | Leading and trailing whitespace stripped; 1 to 4,000 characters, otherwise `422` |
| `GenerateResponse` | `completion` | `str` | `"OPT is a period of practical training..."` |

```bash
curl -X POST http://127.0.0.1:8000/admin/generate \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: $APP_ADMIN_API_KEY" \
  -d '{"prompt": "What is OPT?"}'
```

With the default `LLM_PROVIDER=echo` the completion is the prompt itself, which
confirms the wiring without a model server. Model failures return `504`, `503` or
`502` as described under [Configuration](configuration.md).
