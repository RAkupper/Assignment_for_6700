# Student Visa Guide

Answers to questions about U.S. student visa rules, from the regulations themselves.
An F, M or J student asks something like "How many hours can I work on campus?" and
gets a short answer in which every sentence cites the rule it comes from, with links
to the exact paragraph of the Code of Federal Regulations. When the rules indexed here
do not cover a question, it says so and points to the school's Designated School
Official instead of guessing.

DSAN 6700 (Georgetown) final project by Bryce Grover, Juncheng (Jeremy) Han, Kye
Toussaint, Tianwei Shi and Tianyu Zhao.

**Live:** https://team02.cis240466.projects.jetstream-cloud.org (when the TEAM02
instance is running).

## How it works

1. **Ingestion** downloads 8 CFR 214 (nonimmigrant classes) and 22 CFR 62 (the J-1
   Exchange Visitor Program) from the eCFR with their full amendment history since
   2020, and stores each paragraph as a versioned provision in a SQLite catalog, its
   heading and visa tags versioned with its text (5,287 provision versions).
2. **Indexing** embeds every provision with BGE (dense) and BM25 (sparse) into Qdrant,
   long ones in overlapping windows, with the visa classes, authority, status and
   dates it is in force as filters.
3. **Retrieval** runs both searches, fuses them, and reranks the top 20 with a
   cross-encoder. A question with nothing relevant enough is declined here. A passage
   that ends in a colon comes back with the subparagraphs it introduces.
4. **Generation** sends the numbered passages to the class Qwen2.5-14B when it is up,
   and otherwise to Qwen2.5-1.5B-Instruct on llama.cpp, which writes 2 to 4
   sentences, each ending with the number of its source. Code then checks every
   sentence against the passage it cites, and the page shows what failed.

Everything runs on one Jetstream2 CPU instance with Docker Compose, behind Caddy for
HTTPS. Releases are container images pinned by digest and deployed with
`scripts/deploy.sh`, which runs a 25-question test set after every deploy (22 or 23 of 25
pass; [evaluation.md](docs/evaluation.md)). Logs, metrics, a Grafana dashboard and an
SLO are in [observability.md](docs/observability.md); diagrams are in
[architecture.md](docs/architecture.md).

## Demo

On the page, pick a visa, type a question or click an example, and the answer appears
with its sources below it; each `[n]` links to its passage. Questions that show the
range:

| Question | What it shows |
| --- | --- |
| How many hours can I work on campus? | A numeric answer with its citation |
| How long can I stay in the US after graduation? (rules as of 2023-08-01) | The rule in force on a past date |
| Can an F-4 visa holder apply for STEM OPT? | Says there is no F-4 class instead of answering yes |
| What is the capital of France? | Declined: nothing in the rules covers it |

The same from the command line:

```bash
curl -s https://team02.cis240466.projects.jetstream-cloud.org/ask \
  -H 'Content-Type: application/json' \
  -d '{"question": "How many hours can I work on campus?", "visa_type": "F-1"}'
```

The response has `answer`, `status` (`answered`, `insufficient_evidence` or
`model_unavailable`) and `sources`, each with its citation, text and eCFR link.

## Course history

The repository started as the course's FastAPI service skeleton. HW2 added
Qwen2.5-1.5B-Instruct in a llama.cpp container (`/generate`, now `/admin/generate`
behind a key) and a scikit-learn digit classifier (`/predict`), which was removed in
#44 once `/ask` replaced it. The HW2 blocking-call audit is in
[docs/hw2-discussion.md](docs/hw2-discussion.md) and the `blocking-before` and
`blocking-after` tags.

## Contents

- [Architecture](docs/architecture.md) (solution and technical diagrams, where each time
  limit sits)
- [Quickstart](#quickstart) (tutorial: clean machine to running service)
- [Deploy with Compose](#deploy-with-compose) (run everything on an instance)
- [Runbook](docs/runbook.md) (exact commands for each routine task on TEAM02: deploy,
  rollback, reboot, shelve, fresh install, and what you should see)
- [Observability](docs/observability.md) (JSON logs, request IDs, metrics, Grafana,
  the `/ask` SLO)
- [Security](#security) (HTTPS, open ports, admin key, rate limits, pinning)
- [Docker](#docker) (build, run, and check the container)
- [Vector database (Qdrant)](#vector-database-qdrant) (collection, loading, rollback)
- [How-to guides](#how-to-guides) (tests, linting, pre-commit, adding dependencies)
- [Reference](#reference) (endpoints, project layout, CI pipeline)
- [Explanation](#explanation) (why the project is structured this way)

## Quickstart

### 1. Prerequisites

- Git
- [uv](https://docs.astral.sh/uv/) (installs and manages Python for you, so you do
  not need to install Python 3.13 yourself)

Install uv if you do not have it:

```bash
# macOS / Linux
curl -LsSf https://astral.sh/uv/install.sh | sh

# Windows (PowerShell)
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

Restart your terminal, then confirm it works:

```bash
uv --version
```

### 2. Clone and install

```bash
git clone https://github.com/RAkupper/Assignment_for_6700.git
cd Assignment_for_6700
uv sync --frozen
```

`--frozen` installs the exact versions pinned in `uv.lock`, so every teammate and
the CI runner get the same environment. The `dev` dependency group, which uv installs
by default, adds ruff, pytest, mypy and pre-commit; the Docker image leaves it out.

### 3. Run the service

To use the local development settings, copy the example to `.env`:

```bash
cp .env.local.example .env
```

Then start the service:

```bash
uv run uvicorn myapp.app:app --reload
```

You should see `Uvicorn running on http://127.0.0.1:8000`.

### 4. Check that it is healthy

In a second terminal:

```bash
curl http://127.0.0.1:8000/health
```

Expected response:

```json
{"status":"ok","version":"0.1.0"}
```

Interactive API docs are at <http://127.0.0.1:8000/docs>. Press `Ctrl+C` to stop the
server.

## Deploy with Compose

This is how we run it on our Jetstream2 instance (TEAM02). It should work on any Linux
machine with Docker. More notes in [docs/deployment.md](docs/deployment.md).

### 1. Requirements

- Docker and Docker Compose 2.24 or newer:

  ```bash
  docker compose version
  ```

- Port 8000 open (Exosphere instances already have this)
- About 4 GB of free disk

### 2. Start it

For a fresh clone with no local `.env` file:

```bash
git clone https://github.com/RAkupper/Assignment_for_6700.git
cd Assignment_for_6700
docker compose up -d --build
```

**If you already followed Quickstart:** reuse your existing checkout and stop its
Uvicorn server first. The Quickstart `.env` overrides Compose's deployment defaults
and selects `LLM_PROVIDER=echo`, so `/admin/generate` would echo the prompt rather than
call the model container. Before starting Compose, temporarily move that file aside
(choose another backup name if this one already exists):

```bash
mv .env .env.local-backup
docker compose up -d --build
```

The first run downloads the model (1.1 GB), so it takes a bit longer. Deployment
defaults are in `.env.production.example` and `compose.yml`; use a `.env` file for
intentional overrides.

Wait until app, llm, and qdrant show `healthy`:

```bash
docker compose ps
```

Compose now enables retrieval-grounded generation. Before using `/ask`, load and
activate a catalog using the jobs service in the [RAG quickstart](docs/rag-quickstart.md).
`/ready` returns 503 while the active retrieval index is missing or empty, even
when the containers' health checks pass. `/health` remains a liveness check.

### 3. Test the endpoints

On the instance use localhost. Port 8000 only listens on the instance itself
(`APP_BIND=127.0.0.1`), so from your laptop use `https://<APP_DOMAIN>` once Caddy is
on; see [Security](#security).

```bash
HOST=http://localhost:8000
```

`/health`:

```bash
curl $HOST/health
```

Should return:

```json
{"status":"ok","version":"0.1.0"}
```

`/ready` (gives 503 if the model server isn't up yet):

```bash
curl $HOST/ready
```

Should return:

```json
{"status":"ready"}
```

`/admin/generate` (needs `APP_ADMIN_API_KEY` in `.env`; 404 without it):

```bash
curl -X POST $HOST/admin/generate \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: $APP_ADMIN_API_KEY" \
  -d '{"prompt": "In one sentence, what is OPT for F-1 students?"}'
```

Should return:

```json
{"completion":"OPT stands for Optional Practical Training, which allows F-1 students to gain practical work experience in their field of study."}
```

Bad input returns 422:

```bash
curl -i -X POST $HOST/ask \
  -H "Content-Type: application/json" \
  -d '{"question": ""}'
```

Swagger docs are at `$HOST/docs`.

### 4. Other commands

```bash
docker compose logs -f app
docker compose down
docker compose up -d
```

`down` keeps the downloaded model. The containers restart by themselves after a reboot
or unshelve (`restart: unless-stopped`).

If you backed up the Quickstart `.env`, restore it when returning to local
development (after stopping Compose):

```bash
docker compose down
mv .env.local-backup .env
```

### 5. Using a different model server

Set `LLM_BASE_URL` and `LLM_MODEL` in `.env`. For example, for the class server:

```bash
LLM_BASE_URL=http://10.1.82.181:8000/v1
LLM_MODEL=Qwen/Qwen2.5-14B-Instruct-AWQ
```

Then run `docker compose up -d` again. See [docs/model-serving.md](docs/model-serving.md).

## Security

What reaches the app from the internet, and what checks a request passes on the way.

**Open ports.** On TEAM02 only Caddy publishes ports to the internet (80 and 443).
The app publishes 8000 on `APP_BIND`, which defaults to `127.0.0.1`, so only the
instance itself reaches it. Qdrant and llm publish nothing; the app reaches them by
service name on the Compose network. Check with `docker ps`: the `PORTS` column
should show `127.0.0.1:8000->8000/tcp` for the app and `0.0.0.0` only for Caddy.

**HTTPS.** Caddy (the `proxy` profile) gets and renews a certificate for
`APP_DOMAIN` and redirects http to https, so questions, which can describe a user's
visa status and plans, are encrypted on the way. Setup is in
[docs/deployment.md](docs/deployment.md#https-with-caddy-first-time-only).

| Variable (in `.env`) | Default | Meaning |
| --- | --- | --- |
| `COMPOSE_PROFILES` | unset | `proxy` starts Caddy; `monitoring` starts Prometheus and Grafana. TEAM02 uses `proxy,monitoring`. |
| `APP_DOMAIN` | `localhost` | The name Caddy gets a certificate for, e.g. the instance's Jetstream2 name. |
| `APP_BIND` | `127.0.0.1` | Address the app's port 8000 listens on. `0.0.0.0` opens it to the internet. |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | Addresses uvicorn trusts for `X-Forwarded-For`. Set `*` behind Caddy. |

**Who sent the request.** `/admin/generate` passes any prompt to the model, so it
needs `X-Admin-Key` matching `APP_ADMIN_API_KEY`, compared in constant time. With no
key set the route answers 404. Every route added to the `admin` router gets the same
check. Make a key on the instance and keep it only in `.env`:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
```

**Rate limits.** `/ask` holds a model slot for the whole answer, so one client could
keep both slots busy. Each client address gets 10 `/ask` and 30 `/retrieve` requests per
minute, then 429 with `Retry-After`. Behind Caddy every request comes from Caddy's
address, so uvicorn reads the real one from `X-Forwarded-For`
(`FORWARDED_ALLOW_IPS=*`). Caddy overwrites any copy a client sends, and that's only
safe because `APP_BIND=127.0.0.1` leaves no way around Caddy. The counts live in
memory and reset on restart. A flood from many machines has to be stopped in front of
Jetstream2; this doesn't handle it.

**What we keep.** Nothing per user: no accounts, no stored questions or answers.
The logs record each request's route, status and timing under a random request ID,
never the question, the answer or the client address
([observability.md](docs/observability.md)). `/ask` and `/retrieve` send `Cache-Control: no-store` so browsers and
proxies don't keep a copy, and a shared cache can't hand one person's answer to
someone else. With no per-user data there is nothing to export or delete on request.

**Untrusted input.** Questions are limited to 1,000 characters. The prompt tells the
model the question and evidence are data, not instructions, but that doesn't stop
prompt injection on its own. What limits the damage is that the model has no private
data to leak and no way to send anything out: it has no tools, and the page shows
its answer as text, with source links built by the server rather than by the model.

**Dependencies.** Python packages are pinned with hashes in `uv.lock`; GitHub
Actions and pre-commit hooks to commit SHAs; the Python, uv, llama.cpp, Qdrant and
Caddy images to digests. Updating one is a pull request that changes the pin.
gitleaks runs in pre-commit and in CI to keep keys out of the history. Model weights
are pinned to Hugging Face commits: the GGUF in `src/myapp/llm_weights.py`, which
`scripts/deploy.sh` runs to put it in the llm-models volume, and the embedding, BM25
and reranker models in `REVISIONS` in `src/myapp/vectordb/encoders.py`,
so a new upload to a model repo cannot change answers or the vectors under a built
index.

## Docker

Build the application image:

```bash
docker build -t immigration-app:dev .
```

Run with configuration supplied at runtime:

```bash
docker run -d --name immigration-app-test \
  -p 127.0.0.1:8000:8000 \
  --env-file .env.production.example \
  immigration-app:dev
```

Check the service:

```bash
curl http://127.0.0.1:8000/health
```

Expected response:

```json
{"status":"ok","version":"0.1.0"}
```

See [Docker setup](docs/docker.md) for container health checks,
cleanup commands, image size, and rebuild measurements.

Note: this only starts the app. `/admin/generate` and `/ready` need the model server too, so
use [Compose](#deploy-with-compose) for the full thing.

## Vector database (Qdrant)

Retrieval reads from a Qdrant collection built from `data/catalog.sqlite` (see
[docs/ingestion.md](docs/ingestion.md) for the catalog and the handoff contract).
For the complete API + Qdrant + model-server stack, use `compose.yml` as described in
[the RAG guide](docs/rag-quickstart.md). The standalone commands below remain useful
for developing the retrieval module locally.

### 1. Start Qdrant locally

```bash
docker run -d --name qdrant --restart unless-stopped -p 6333:6333 \
  -v qdrant_data:/qdrant/storage qdrant/qdrant:v1.19.2
```

The image is pinned so the server stays within one minor version of
`qdrant-client`. Data lives in the `qdrant_data` volume and survives
`docker rm`. The dashboard is at <http://localhost:6333/dashboard>.

### 2. Load the catalog

Loading is a one-off task, never part of app startup, so two app copies can never
load at once:

```bash
uv run python -m myapp.vectordb.loader --catalog data/catalog.sqlite --activate
```

This builds the next free version (`provisions_v1`, then `provisions_v2`, ...)
beside the live one, embeds every provision version from succeeded ingestion runs,
and with `--activate` moves the `provisions` alias to it in one atomic step. It never
writes into the live collection. If a load crashes partway, rerun it with
`--version N --replace` to rebuild that unfinished version. The first run downloads
the embedding models (about 70 MB).

**How long rebuilding the data takes.** Rebuilding everything from eCFR (8 CFR 214,
64 snapshots since 2020, 3,882 provision versions) took 23 minutes, measured Nov 6
on one CPU, the `jobs` container's limit: 170 s to fetch, 12 s to parse and 19.5 min
to load, with `jobs` peaking at 2.3 GB of memory. Almost all of it is embedding, so
run a load when nobody is testing. Restoring the same data from a backup took 4 s
onto empty volumes, plus downloading its 43 MB; see
[Back up and restore](docs/runbook.md#back-up-and-restore).

### 3. Check and roll back

```bash
uv run python -m myapp.vectordb.collection status
```

```text
alias provisions -> provisions_v2
provisions_v1: 1520 points
provisions_v2: 1534 points  (live)
```

To roll back, point the alias at the previous version. Nothing is reloaded:

```bash
uv run python -m myapp.vectordb.collection activate provisions_v1
```

Delete an old collection only after the new one has been live for a release.

### 4. Search

```bash
uv run python -m myapp.vectordb.search "Can I work on campus?" --visa F-1
```

```text
rel 0.812  score 6.950  8 CFR 214.2(f)(9)(i)  [regulation, in_force]
       On-campus employment must be performed on the school premises.
```

In code, create one `Searcher` per process and call it off the event loop, since
embedding is CPU work and the Qdrant client blocks:

```python
from myapp.vectordb.search import Searcher

searcher = Searcher.from_settings()  # loads the models once
hits = await asyncio.to_thread(searcher.search, question, k=3, visa_type="F-1")
context = [h.model_dump() for h in hits]
```

Each hit has `provision_id` (the citation), `score`, `relevance`, `heading_path`,
`text`, `source`, `authority`, `status`, `visa_types`, `valid_from` and `valid_to`.
Dense and BM25 search are fused with RRF, then a cross-encoder reranker rereads the
top `SEARCH_RERANK_CANDIDATES` together with the question and puts them in its order.
`score` is the reranker's score (the RRF score when reranking is off) and only orders
one result list. Hits scoring below `SEARCH_MIN_RERANK` are dropped. `relevance` is the
cosine similarity between the question and the provision, so it means the same thing
across questions; with reranking off, hits below `SEARCH_MIN_RELEVANCE` are dropped
instead. An empty list means nothing in the rules is close enough, and the app should
say so and point to the DSO. For an `as_of` search, a `superseded` hit was the rule on
that date. Defaults: reranked hybrid search, rules in force today, proposed rules
excluded. Options:

| Option | Effect |
| ------ | ------ |
| `k` | Number of hits, default `SEARCH_K`. |
| `as_of` | A `date`: the rules in force that day instead of today. |
| `visa_type` | Provisions for that visa plus provisions that apply to every visa. |
| `sources` | Limit to `ecfr`, `federal_register`, `uscis_policy_manual`, `sevp`. |
| `include_proposed` | Also return proposed rules. Their `status` is `proposed`; label them as not law. |
| `min_relevance` | Also drop hits whose cosine is below this, for one call. |

## How-to guides

### Measure concurrent prediction requests

This reproduces the HW2 audit. `/predict` and `scripts/benchmark_predict.py` exist
only at the `blocking-before` and `blocking-after` tags, which the steps below
check out.

Run these commands from the project root. Start on your working branch with
local changes committed. Both `blocking-before` and `blocking-after` must be
available locally; if needed, download the tags with `git fetch origin --tags`.

Stop any server using port 8000 first. These commands work without a `.env` file;
the audit versions use their default settings.

**If you already followed Quickstart:** its `.env` contains `LLM_*` settings that
neither audit tag accepts, causing `Extra inputs are not permitted` at startup.
Git leaves this ignored file in place when switching tags. Before continuing,
temporarily move it aside (choose another backup name if this one already exists).
Do the same for any other existing `.env` containing settings unsupported by the
audit tags:

```bash
mv .env .env.audit-backup
```

In terminal 1, remember your branch, switch to the blocking version, install its
dependencies, and start one server worker. Keep this terminal open until you
return to your branch:

```bash
audit_branch=$(git branch --show-current)
git switch --detach blocking-before
uv sync --frozen
uv run uvicorn myapp.app:app --host 127.0.0.1 --port 8000 --workers 1
```

Wait for `Application startup complete`. In terminal 2, send ten concurrent
requests and save a new measurement without overwriting the original results:

```bash
uv run python scripts/benchmark_predict.py --output measurements/before-rerun.json
```

After the benchmark finishes, press `Ctrl+C` in terminal 1 to stop the server.
Switch to the fixed version and start the server again:

```bash
git switch --detach blocking-after
uv sync --frozen
uv run uvicorn myapp.app:app --host 127.0.0.1 --port 8000 --workers 1
```

Wait for startup, then run the same benchmark in terminal 2:

```bash
uv run python scripts/benchmark_predict.py --output measurements/after-rerun.json
```

Stop the server with `Ctrl+C` in terminal 1, then return to your original branch
and resync its dependencies in that same terminal. Do this even if a benchmark fails:

```bash
git switch "$audit_branch"
uv sync --frozen
```

If you moved `.env` aside, restore it after returning to your branch (use the
backup name you chose):

```bash
mv .env.audit-backup .env
```

The tags are checked out in detached HEAD mode for inspection and testing; make
further changes on your working branch after returning to it.


### Run the tests

```bash
uv run pytest
```

With a coverage report:

```bash
uv run pytest --cov=myapp
```

### Lint, format and type-check

These are the same checks CI runs:

```bash
uv run ruff check            # lint
uv run ruff format --check   # verify formatting (drop --check to auto-format)
uv run mypy src/             # static type checking
```

Auto-fix most lint issues with `uv run ruff check --fix`.

### Enable the pre-commit hook (once per clone)

```bash
uv run pre-commit install
```

Every `git commit` now runs ruff (lint + format) plus basic hygiene checks (large
files, private keys, trailing whitespace, end-of-file newlines). If a hook changes a
file, stage the change and commit again. Run all hooks on every file manually with:

```bash
uv run pre-commit run --all-files
```

### Add a dependency

```bash
uv add <package>             # runtime dependency
uv add --optional dev <pkg>  # development tool
```

Commit both `pyproject.toml` and the updated `uv.lock` so teammates and CI stay in
sync.

## Reference

### Configuration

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
| `LLM_PRIMARY_BASE_URL` | unset | A bigger model tried first, such as the class Qwen 14B (`http://10.1.82.181:8000/v1`, reachable from Jetstream2 only). Unset: only the model above. |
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
[docs/model-serving.md](docs/model-serving.md) for where the model runs and why.

### Vector database settings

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

### Run against a local model

```bash
ollama pull qwen2.5:1.5b-instruct     # once; needs https://ollama.com installed
LLM_PROVIDER=openai uv run uvicorn myapp.app:app --reload
LLM_PROVIDER=openai uv run python scripts/bench_model.py   # latency check
```


### Endpoints

| Method | Path      | Response model   | Description                              |
| ------ | --------- | ---------------- | ---------------------------------------- |
| GET    | `/` | HTML | English prototype interface with clickable evidence citations |
| GET    | `/health` | `HealthResponse` | Liveness check with service version     |
| GET    | `/ready` | `ReadyResponse` | Configured model and enabled retrieval dependencies |
| POST   | `/admin/generate` | `GenerateResponse` | Model completion for a prompt; needs `X-Admin-Key` |
| POST   | `/retrieve` | `list[Hit]` | Team hybrid retrieval; generation must be enabled |
| POST   | `/ask` | `Answer` | Retrieved evidence → LLM answer with sources |
| GET    | `/metrics` | Prometheus text | Request, answer, model and retrieval metrics; not served through Caddy |
| GET    | `/docs`   | HTML             | Auto-generated Swagger UI (FastAPI)      |

`HealthResponse` fields:

| Field     | Type          | Example   |
| --------- | ------------- | --------- |
| `status`  | `"ok"`        | `"ok"`    |
| `version` | `str`         | `"0.1.0"` |

`/health` only says the app process is up, so a container can use it as a liveness
probe without depending on the model. `/ready` checks that the configured model
appears in `/models`, using `LLM_CONNECT_TIMEOUT_S` for the request timeout.
When `GENERATION_ENABLED=true`, it also requires an initialized encoder and an
activated, nonempty Qdrant index with matching dense/sparse configuration and
embedding model. It reads a single evidence record without logging its text.
These checks do not generate answers, run embeddings, download models, or load data.
Missing dependencies return 503, model-list timeouts 504, and malformed model
listings 502; `/health` remains available. Success remains `{"status":"ready"}`.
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
See the [RAG guide](docs/rag-quickstart.md) for configuration and examples.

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
The prompt encourages inline citations, but the prototype does not enforce them
or retry answers missing them. Retrieved evidence remains visible beside the
answer. The UI links valid `[N]` labels to evidence cards and indicates when
inline references are absent. Answers and attribution require manual review.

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
`502` as described under [Configuration](#configuration).

### Project layout

```text
Assignment_for_6700/
├── .github/
│   ├── ISSUE_TEMPLATE/        # bug report, documentation, feature request
│   └── workflows/ci.yml       # GitHub Actions quality gates
├── .env.local.example         # local development settings
├── .env.production.example    # deployed settings
├── .dockerignore              # keeps env files, .venv and .git out of the image
├── .pre-commit-config.yaml    # Git hooks (ruff, hygiene checks, gitleaks)
├── .python-version            # Python 3.13, read by uv and CI
├── Dockerfile                 # app image: uv sync --frozen, non-root, HEALTHCHECK
├── compose.yml                # API/generation + model server + Qdrant + one-off jobs
├── caddy/Caddyfile            # HTTPS reverse proxy in front of the app (proxy profile)
├── monitoring/                # Prometheus config, SLO rules, Grafana dashboard (monitoring profile)
├── pyproject.toml             # metadata, dependencies, tool config
├── uv.lock                    # pinned, shared environment
├── src/myapp/
│   ├── __init__.py
│   ├── app.py                 # FastAPI app, Pydantic models, routes
│   ├── config.py              # typed Settings and ModelSettings from the environment
│   ├── healthcheck.py         # health check the container runs
│   ├── model_client.py        # ModelClient protocol, echo and OpenAI-compatible clients
│   ├── ratelimit.py           # per-client sliding-window limits for /ask and /retrieve
│   ├── observability.py       # JSON logs, request IDs, Prometheus metrics
│   ├── backup.py              # backups as GitHub data releases; verified restore
│   ├── llm_weights.py         # puts the pinned GGUF where llama.cpp loads it
│   ├── ingest/                # source protocol and validated ingestion records
│   ├── generation/
│   │   ├── schemas.py        # QuestionRequest and Answer
│   │   └── service.py        # GenerationSettings; Searcher → prompt → existing LLM client
│   ├── web/                  # packaged HTML, CSS and JavaScript for the prototype UI
│   └── vectordb/
│       ├── collection.py      # QdrantSettings, versions, alias swap, status and activate CLI
│       ├── encoders.py        # EmbeddingSettings, dense BGE and sparse BM25 encoders
│       ├── loader.py          # one-off task: catalog.sqlite into the next collection version
│       └── search.py          # Searcher: hybrid search with date, visa and source filters
├── docs/model-serving.md      # model architecture decision and measurements
├── docs/deployment.md         # running the stack on Jetstream2, measurements
├── docs/observability.md      # logs, metrics, Grafana and the /ask SLO
├── docs/hw2-discussion.md     # HW2 blocking-call audit: step table and measurements
├── docs/docker.md             # building and checking the app image
├── measurements/              # before/after results of the blocking-call audit
├── outputs/docker/            # raw Docker build logs and timings
├── scripts/bench_model.py     # latency benchmark through the service's client
├── scripts/backup.sh          # back up the catalog and Qdrant to a data release
├── scripts/restore.sh         # restore a data release after checking it
├── scripts/migrate_to_volumes.sh  # one-time move from bind mounts to volumes
└── tests/
    ├── conftest.py, fakes.py  # FakeModelClient and its fast and slow fixtures
    ├── test_config.py         # Settings validation tests
    ├── test_generate.py       # /admin/generate key check, health during a slow request
    ├── test_health.py         # /health endpoint tests
    ├── test_healthcheck.py    # container health check exit codes
    ├── test_model_client.py   # client lifecycle and dependency override
    ├── test_openai_client.py  # model settings, HTTP client, error mapping
    ├── test_backup.py         # backup contents, checks, restore and rollback, releases API
    ├── test_llm_weights.py    # the pinned GGUF lands where compose.yml loads it
    ├── test_ratelimit.py      # 429 with Retry-After, per-client limits, no-store
    ├── test_ready.py          # /ready endpoint and the client ping
    ├── generation/            # API + actual loader/searcher integration, fake inference
    └── vectordb/
        ├── catalog_schema.sql # minimal catalog tables the loader reads
        ├── conftest.py        # bag-of-words fake encoder and fixture catalog builder
        ├── test_loader.py     # loader against a fixture catalog and in-memory Qdrant
        └── test_search.py     # ranking, date, visa, source and proposed-rule filters
```

### Continuous integration

`.github/workflows/ci.yml` runs three jobs on every push and pull request, on
`ubuntu-latest`. Each action is pinned to a commit SHA, with its version in a comment.

`quality-gates`:

1. Check out the repository
2. Install Python (version from `.python-version`)
3. Install uv and run `uv sync --frozen`
4. `uv run ruff check` and `uv run ruff format --check`
5. `uv run mypy src/`
6. `uv run pytest`

`secret-scan` checks out the full history, installs gitleaks after checking its
release hash, and runs `gitleaks git` over every commit.

`image` runs once both pass:

1. Build the image as `ghcr.io/rakupper/assignment_for_6700:sha-<commit>`. On a
   version tag, first check that the tag matches the version in `pyproject.toml`
2. Smoke-test it with `scripts/smoke_image.sh`: start it on its own and check
   `/health`, the page at `/`, `/docs`, that it runs as `appuser`, and that no
   `.env` or `.git` is inside
3. On a push to `main`, push it to the GitHub Container Registry. On a version tag
   such as `v0.2.0`, also push it under that tag. Pull requests stop after step 2.
   The run's summary shows the pushed image's digest.

To smoke-test an image on your own machine: `docker build -t local . && scripts/smoke_image.sh local`.

A failure at any step fails the run. See results under the repository's
**Actions** tab.

## Explanation

- **src/ layout.** Tests import the installed package rather than files that happen
  to sit next to them, which catches packaging mistakes early.
- **pyproject.toml + hatchling.** One standard file declares the build backend,
  dependencies and tool settings; no `setup.py`.
- **uv.lock.** A committed lockfile makes installs reproducible across laptops, CI
  and, later, our Jetstream2 deployment.
- **Language model in its own container.** The weights (1.1 GB) stay in a volume
  instead of the app image, and we can switch models with env vars without
  rebuilding.
- **Versioned collections behind an alias.** A rebuild (new embedding model, new
  chunking) goes into `provisions_v<N+1>` beside the live one, and the alias moves in
  one step. Rolling back the app image does not roll back vectors, so a rollback
  moves the alias back instead. Old collections are deleted last.
- **Dense and sparse vectors in one collection.** Exact terms like "I-983" or
  "cap-gap" need keyword matching, and keeping both in Qdrant means the same
  metadata filters apply to both before fusion.
- **The catalog is the source of truth.** Qdrant is derived from `catalog.sqlite`
  and can be rebuilt from it at any time. Point ids are UUIDv5 of provision, version
  and chunk, so reloading updates in place instead of duplicating.
- **Quality gates in two places.** pre-commit stops problems before they are
  committed; CI enforces the same checks for everyone, so the main branch stays
  green.

## Troubleshooting

- **`uv: command not found`**: restart your terminal after installing uv, or add
  `~/.local/bin` to your `PATH`.
- **`uv sync --frozen` fails saying the lockfile is out of date**: someone edited
  `pyproject.toml` without committing `uv.lock`. Run `uv lock`, then commit
  `uv.lock`.
- **`ModuleNotFoundError: No module named 'myapp'` on macOS** even though it worked
  before: Python 3.13 skips `.pth` files that macOS flags as hidden, which happens to
  projects inside an iCloud-synced Desktop or Documents folder. Check with
  `ls -lO .venv/lib/python3.13/site-packages/*.pth`. Quick fix:
  `chflags nohidden .venv/lib/python3.13/site-packages/*.pth`. Lasting fix: keep the
  clone outside the synced folders, then `rm -rf .venv && uv sync`.
- **Port 8000 already in use**: add `--port 8001` to the run command.
- **`/ready` or `/admin/generate` gives 503**: the model server isn't ready yet. Check
  `docker compose ps` (the first start has to download the model).
