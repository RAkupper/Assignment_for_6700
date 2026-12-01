# Student Visa Guide

**Team:** Bryce Grover, Juncheng (Jeremy) Han, Kye Toussaint, Tianwei Shi and Tianyu
Zhao. DSAN 6700 (Georgetown), final project, fall 2026.

**Live:** https://team02.cis240466.projects.jetstream-cloud.org (when the TEAM02
instance is running). **Release:** v0.9.1 ([CHANGELOG.md](CHANGELOG.md)).

Answers to questions about U.S. student visa rules, from the regulations themselves.
An F, M or J student asks something like "How many hours can I work on campus?" and
gets a short answer in which every sentence cites the rule it comes from, with links
to the exact paragraph of the Code of Federal Regulations. When the rules indexed here
do not cover a question, it says so and points to the school's Designated School
Official instead of guessing.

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
`scripts/deploy.sh`, which runs a 26-question test set after every deploy (24 of 26
pass in v0.9.0; [evaluation.md](docs/evaluation.md)). Logs, metrics, a Grafana dashboard and an
SLO are in [observability.md](docs/observability.md); diagrams are in
[architecture.md](docs/architecture.md).

![Solution architecture](docs/architecture/solution-architecture.svg)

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
`model_unavailable`), `sources` (each with its citation, text and eCFR link), `check`
(each sentence checked against the passage it cites) and `model`.

## What is where

| Deliverable | In this repository |
| --- | --- |
| Python package, installable from `pyproject.toml` and `uv.lock` | [`src/myapp/`](src/myapp/): ingestion, vector search, generation, evaluation |
| FastAPI service and frontend | [`src/myapp/app.py`](src/myapp/app.py), [`src/myapp/web/`](src/myapp/web/) |
| Dockerfile, Compose, reverse proxy | [`Dockerfile`](Dockerfile), [`compose.yml`](compose.yml), [`caddy/Caddyfile`](caddy/Caddyfile) |
| Workflows and scripts to test, build, release, deploy, roll back, back up, restore | [`.github/workflows/ci.yml`](.github/workflows/ci.yml), [`scripts/deploy.sh`](scripts/deploy.sh) (deploy and roll back), [`scripts/backup.sh`](scripts/backup.sh), [`scripts/restore.sh`](scripts/restore.sh) |
| Example environment files, no real secrets | [`.env.local.example`](.env.local.example) (development), [`.env.production.example`](.env.production.example) (deployment) |
| Architecture diagrams, runbook, postmortems | [`docs/architecture.md`](docs/architecture.md), [`docs/runbook.md`](docs/runbook.md), [`docs/postmortems/`](docs/postmortems/) |
| Every other document | [`docs/README.md`](docs/README.md) |

## Quickstart (no model needed)

Needs Git and [uv](https://docs.astral.sh/uv/), which installs Python 3.13 for you:
`curl -LsSf https://astral.sh/uv/install.sh | sh` on macOS or Linux, or
`powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"`
on Windows. Restart the terminal, then `uv --version` should print a version.

```bash
git clone https://github.com/RAkupper/Assignment_for_6700.git
cd Assignment_for_6700
uv sync --frozen                   # exact versions from uv.lock, with the dev group
cp .env.local.example .env         # development settings: the echo model, no server needed
uv run uvicorn myapp.app:app --reload
```

`--frozen` installs the exact versions pinned in `uv.lock`, so every teammate and
the CI runner get the same environment; the `dev` group (ruff, pytest, mypy,
pre-commit) comes with it, and the Docker image leaves it out. Uvicorn prints
`Uvicorn running on http://127.0.0.1:8000`. In a second terminal,
`curl http://127.0.0.1:8000/health` returns `{"status":"ok","version":"0.9.1"}`, the
API docs are at <http://127.0.0.1:8000/docs>, and `uv run pytest` runs the test suite,
which passes without a model server. `Ctrl+C` stops the server. Answers need the full
stack below.

## Run with Docker Compose

The whole stack (app, llama.cpp with Qwen2.5-1.5B, Qdrant) from a fresh clone, on any
Linux machine with Docker Compose 2.24 or newer and about 6 GB of free disk:

```bash
git clone https://github.com/RAkupper/Assignment_for_6700.git
cd Assignment_for_6700
docker compose up -d
docker compose ps                  # wait until app, llm and qdrant are healthy
```

Without a local `.env`, Compose uses the deployment settings in
`.env.production.example`; a `.env` is only for intentional overrides. If you followed
the Quickstart, stop its server and move its `.env` aside first
(`mv .env .env.local-backup`, and back after `docker compose down`): it selects the echo
model, so nothing would call llama.cpp. The first start downloads the pinned model
weights (1.1 GB) into a volume, so later starts are quick.

The regulations are not in Git. Build them from eCFR into the named volumes once:

```bash
docker compose run --rm jobs python -m myapp.ingest.catalog migrate
docker compose run --rm jobs python -m myapp.ingest fetch      # 8 CFR 214 and 22 CFR 62
docker compose run --rm jobs python -m myapp.ingest parse
docker compose run --rm jobs python -m myapp.vectordb.loader --activate
```

**How long a rebuild takes:** about 25 minutes from nothing on one CPU, almost all of
it embedding: the first build of 8 CFR 214 (3,882 provision versions) took 23 minutes.
On TEAM02 on Nov 30, re-parsing and adding 22 CFR 62 took a minute and the loader
13 minutes for 5,489 points on two CPUs, while the old index kept serving. Restoring a
backup takes seconds instead ([runbook](docs/runbook.md#back-up-and-restore)).

Day to day: `docker compose logs -f app` follows the app's logs, `docker compose down`
stops the stack and keeps every volume (the model, the index, the catalog), and
`docker compose up -d` starts it again. The containers also come back by themselves
after a reboot or an unshelve (`restart: unless-stopped`). `/ready` answers 503 until
the index is built, while `/health` already answers 200.

On TEAM02 the stack also runs Caddy for HTTPS and Prometheus with Grafana, and a
release is deployed, or rolled back, with one command: `scripts/deploy.sh v0.9.1`. The
[runbook](docs/runbook.md) has the exact commands and outputs for a fresh install, a
deploy, a rollback, a backup, a restore and a reboot.

## API

Every endpoint is also documented live at `/docs`; details are in
[docs/api.md](docs/api.md). Set the address first (or use `http://127.0.0.1:8000`
locally):

```bash
HOST=https://team02.cis240466.projects.jetstream-cloud.org
```

| Endpoint | What it does |
| --- | --- |
| `GET /` | The page: ask, read the answer and its evidence, vote |
| `POST /ask` | Answer a question from the regulations, with sources and a check of each sentence |
| `POST /retrieve` | The matching passages only, no model |
| `POST /feedback` | A thumbs up or down on one answer |
| `GET /health` | The process is up, and its version |
| `GET /ready` | The model and the index are ready, and how current the data is |
| `GET /docs` | The OpenAPI page |
| `POST /admin/generate` | Send a prompt straight to the model; needs `X-Admin-Key` |
| `GET /metrics` | Prometheus metrics; on the instance only, not through Caddy |

Ask a question (`visa_type`, `as_of` and `k` are optional):

```bash
curl -s $HOST/ask -H 'Content-Type: application/json' \
  -d '{"question": "How long can I stay in the US after graduation?", "visa_type": "F-1", "as_of": "2023-08-01"}'
```

The passages alone:

```bash
curl -s $HOST/retrieve -H 'Content-Type: application/json' \
  -d '{"question": "Can my F-2 spouse work?", "visa_type": "F-2"}'
```

Vote on an answer, using the `X-Request-ID` header its `/ask` response carried (204,
no body):

```bash
curl -si $HOST/ask -H 'Content-Type: application/json' \
  -d '{"question": "Can I work off campus?"}' | grep -i '^x-request-id'
curl -i $HOST/feedback -H 'Content-Type: application/json' \
  -d '{"request_id": "<the id from above>", "vote": "up"}'
```

Health, readiness and how current the data is:

```bash
curl -s $HOST/health    # {"status":"ok","version":"0.9.1"}
curl -s $HOST/ready     # {"status":"ready","data_as_of":"2026-11-17","checked_on":"2026-11-30"}
```

The admin route, with the key from `.env` (404 when no key is set, 401 for a wrong one):

```bash
curl -s $HOST/admin/generate -H 'Content-Type: application/json' \
  -H "X-Admin-Key: $APP_ADMIN_API_KEY" -d '{"prompt": "What is OPT?"}'
```

Metrics, from a shell on the instance:

```bash
curl -s http://127.0.0.1:8000/metrics | grep '^app_answers_total'
```

Status codes mean what they say: 422 with a reason for input that can't be used (an
empty question, "?", a future date, an unknown field), 429 with `Retry-After` past
the rate limit (10 `/ask` and 30 `/retrieve` or `/feedback` a minute per client), 503
with `Retry-After` when the search index is down. When only the model fails, `/ask`
still answers 200 with the passages and `status: "model_unavailable"`.

## Documentation

| Read this | For |
| --- | --- |
| [docs/architecture.md](docs/architecture.md) | Solution and technical diagrams, time limits, running two copies (Kubernetes) |
| [docs/runbook.md](docs/runbook.md) | Exact commands and expected output for each routine task |
| [docs/postmortems/](docs/postmortems/) | Three incidents: what users saw, why, what changed |
| [docs/evaluation.md](docs/evaluation.md) | The fixed test set and every release's results |
| [docs/observability.md](docs/observability.md) | JSON logs, request IDs, metrics, Grafana, the `/ask` SLO |
| [docs/security.md](docs/security.md) | Open ports, HTTPS, the admin key, rate limits, untrusted input, pinning |
| [docs/configuration.md](docs/configuration.md) | Every setting, and swapping the model with `.env` and a restart |
| [docs/README.md](docs/README.md) | Every other document: ingestion, search, model serving, deployment, development, history |

## Development

```bash
uv run pytest                                 # the test suite
uv run ruff check && uv run ruff format --check
uv run mypy src/
uv run pre-commit install                     # ruff, gitleaks and hygiene checks on each commit
```

CI runs the same on every push and pull request, then builds, smoke-tests and
publishes the image. More in [docs/development.md](docs/development.md).

## Course history

The repository started as the course's FastAPI skeleton. HW2 added the model server
and a blocking-call audit, Deliverable 2 the first retrieval prototype, and HW3 the
user brief our testers worked from. Those files are kept in
[docs/history/](docs/history/); the HW3 findings and our replies are issues #46 to
#49, and the fixes are tracked in #57.
