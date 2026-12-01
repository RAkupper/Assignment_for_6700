# Configuration

Every setting is read from the environment (or `.env`) by typed Pydantic
Settings that fail at startup on a bad value. The paired examples,
`.env.local.example` (development) and `.env.production.example` (deployment), list
every setting in the same order.

## Service and model

`Settings` in `src/myapp/config.py` reads environment variables and the
`.env` file in the working directory. Environment variables take precedence over
`.env`; missing values use the defaults below.

| Variable | Default | Meaning and validation |
| -------- | ------- | ---------------------- |
| `APP_NAME` | `assignment-for-6700` | Application title; must not be empty or whitespace-only. |
| `APP_ENVIRONMENT` | `development` | Must be `development` or `production`. |
| `APP_DEBUG` | `false` | Boolean debug flag; must be `false` in production. |
| `APP_ADMIN_API_KEY` | unset | Key for `/admin` routes, sent as `X-Admin-Key`. Unset or blank turns them off (404). At least 32 characters; kept secret in logs and errors. |
| `APP_RATE_LIMIT_ASK_PER_MINUTE` | `10` | `/ask` requests per client address per minute, then 429. At least 1. |
| `APP_RATE_LIMIT_RETRIEVE_PER_MINUTE` | `30` | Same for `/retrieve`. |
| `APP_LOG_JSON` | `true` | One JSON object per log line; `false` for plain text when running locally. |
| `APP_LOG_LEVEL` | `INFO` | `DEBUG`, `INFO`, `WARNING` or `ERROR`. |

Model settings use the `LLM_` prefix and are read by `ModelSettings` in the same
file. The defaults need no model server (`LLM_PROVIDER=echo`), so tests and CI run
anywhere.

| Variable | Default | Meaning and validation |
| -------- | ------- | ---------------------- |
| `LLM_PROVIDER` | `echo` | `echo` (returns the prompt) or `openai` (any OpenAI-compatible server: Ollama, vLLM, hosted API). Must not be `echo` in production. |
| `LLM_BASE_URL` | `http://localhost:11434/v1` | Server root including `/v1`; must be a valid URL. |
| `LLM_MODEL` | `qwen2.5:1.5b-instruct` | Model name as the server knows it. |
| `LLM_API_KEY` | unset | Bearer token for hosted APIs; kept secret in logs and reprs. |
| `LLM_TIMEOUT_S` / `LLM_CONNECT_TIMEOUT_S` | `120` / `5` | Seconds; must be positive. `LLM_TIMEOUT_S` bounds a whole call, retries included. |
| `LLM_MAX_RETRIES` | `3` | Retries when nothing was generated: connection refused or never opened, or 429/502/503. Exponential backoff with full jitter. 0 to 5. |
| `LLM_RETRY_MAX_WAIT_S` | `10` | Longest wait between tries; a longer `Retry-After` means give up at once. |
| `LLM_MAX_TOKENS` | `512` | Must be positive. |
| `LLM_TEMPERATURE` | `0.0` | Between 0 and 2. |
| `LLM_DEVICE` | `cpu` | `cpu`, `cuda` or `auto`. Checked but not used: the CPU llama.cpp container ignores it. |
| `LLM_CACHE_DIR` | `/models` | Checked but not used: compose.yml sets llama.cpp's cache with `LLAMA_CACHE=/models`. |
| `LLM_PRIMARY_BASE_URL` | unset | Optional: a bigger model on another OpenAI-compatible server, tried first. Unset (as on TEAM02): only the model above. |
| `LLM_PRIMARY_MODEL` | `Qwen/Qwen2.5-14B-Instruct-AWQ` | The primary's model name. |
| `LLM_PRIMARY_TIMEOUT_S` / `LLM_PRIMARY_CONNECT_TIMEOUT_S` | `60` / `2` | Its limits; it is not retried, the fallback answers instead. |
| `LLM_PRIMARY_COOLDOWN_S` | `60` | After a failure, requests skip the primary for this long. |

Those are the code defaults. Under Compose they're set for the llama.cpp container
(`LLM_PROVIDER=openai`, `LLM_BASE_URL=http://llm:8080/v1`,
`LLM_MODEL=qwen2.5-1.5b-instruct`, `LLM_MAX_TOKENS=256`).

Model failures reach `/admin/generate` callers as `504` (timeout), `503` (server
unreachable or erroring, with `Retry-After: 30`) or `502` (malformed reply). `/ask`
does not fail when only the model does: it returns the retrieved passages with
`status: "model_unavailable"`. See
[docs/model-serving.md](model-serving.md) for where the model runs and why.

## Vector database and search

`QdrantSettings` in `src/myapp/vectordb/collection.py` reads the `QDRANT_` prefix.

| Variable | Default | Meaning and validation |
| -------- | ------- | ---------------------- |
| `QDRANT_URL` | `http://localhost:6333` | Qdrant server; must be a valid URL. Under Compose this will be `http://qdrant:6333`. |
| `QDRANT_API_KEY` | unset | Kept secret in logs and reprs. |
| `QDRANT_ALIAS` | `provisions` | The name the app queries; versioned collections are `<alias>_v<N>`. |
| `QDRANT_TIMEOUT_S` | `5` | Seconds before any request to Qdrant gives up (1 to 300). The jobs container uses 60 for bulk loads and snapshots (`QDRANT_JOBS_TIMEOUT_S`). |

`EmbeddingSettings` in `src/myapp/vectordb/encoders.py` reads the `EMBED_` prefix.
Changing the model is a setting change plus a rebuild into a new collection version.

| Variable | Default | Meaning and validation |
| -------- | ------- | ---------------------- |
| `EMBED_DENSE_MODEL` | `BAAI/bge-small-en-v1.5` | Dense model (fastembed, ONNX, no PyTorch). The collection's vector size is read from the model. |
| `EMBED_SPARSE_MODEL` | `Qdrant/bm25` | Sparse keyword model; Qdrant applies IDF at query time. |
| `EMBED_CACHE_DIR` | unset | Where model weights are cached; a volume under Docker. |
| `EMBED_BATCH_SIZE` | `64` | Must be positive. |

`SearchSettings` in `src/myapp/vectordb/search.py` reads the `SEARCH_` prefix.

| Variable | Default | Meaning and validation |
| -------- | ------- | ---------------------- |
| `SEARCH_K` | `3` | Hits returned when the caller gives no `k`; must be positive. |
| `SEARCH_CANDIDATE_K` | `50` | Candidates each of dense and BM25 contributes before fusion. |
| `SEARCH_MIN_RELEVANCE` | `0.65` | With reranking off: drop hits whose cosine to the question is below this. Tuned on 8 CFR 214: correct hits scored 0.66 to 0.85, off-topic questions mostly below 0.65. |
| `SEARCH_RERANK_MODEL` | `Xenova/ms-marco-MiniLM-L-6-v2` | Cross-encoder (fastembed, ONNX, about 80 MB) that reorders the candidates. Empty turns reranking off. |
| `SEARCH_RERANK_CANDIDATES` | `20` | Fused candidates the reranker reads (1 to 100). Each costs CPU: 20 add about 3 s per question on 2 CPUs. |
| `SEARCH_MIN_RERANK` | `-1.0` | Drop hits the reranker scores below this (-20 to 20). Tuned on the test set: vague and off-topic questions scored -1.8 or lower. |
| `SEARCH_ALL_MEANS_STUDENTS` | `true` | With no visa type, search F, J and M rules plus untagged sections, not the other classes in 8 CFR 214. |
| `SEARCH_EXPAND_CHARS` | `3000` | How much of the subparagraphs to return with a hit that ends in a colon; 0 turns it off. |

The Qdrant payload indexes follow the handoff contract in `docs/ingestion.md`:
`provision_id`, `parent_id`, `source`, `authority`, `status`, `visa_types` (keyword)
and `valid_from`, `valid_to` (datetime). "In force now" is the filter `valid_to` is
null.

## Using a different model server

To replace the model, point `LLM_BASE_URL` and `LLM_MODEL` in `.env` at any
OpenAI-compatible server (another llama.cpp or vLLM server, Ollama, a hosted API with
`LLM_API_KEY`). For example, for Ollama on the same machine:

```bash
LLM_BASE_URL=http://localhost:11434/v1
LLM_MODEL=qwen2.5:1.5b-instruct
```

To try a bigger model first and keep the local one as a fallback, set
`LLM_PRIMARY_BASE_URL` instead (see the table above). TEAM02 sets neither.

Then run `docker compose up -d` again. See [docs/model-serving.md](model-serving.md).

## Run against a local model

```bash
ollama pull qwen2.5:1.5b-instruct     # once; needs https://ollama.com installed
LLM_PROVIDER=openai uv run uvicorn myapp.app:app --reload
LLM_PROVIDER=openai uv run python scripts/bench_model.py   # latency check
```
