# Development

How to work on the code: checks, tests, the CI pipeline and the project layout.

## Run the tests

```bash
uv run pytest
```

With a coverage report:

```bash
uv run pytest --cov=myapp
```

## Lint, format and type-check

These are the same checks CI runs:

```bash
uv run ruff check            # lint
uv run ruff format --check   # verify formatting (drop --check to auto-format)
uv run mypy src/             # static type checking
```

Auto-fix most lint issues with `uv run ruff check --fix`.

## Enable the pre-commit hook (once per clone)

```bash
uv run pre-commit install
```

Every `git commit` now runs ruff (lint + format) plus basic hygiene checks (large
files, private keys, trailing whitespace, end-of-file newlines). If a hook changes a
file, stage the change and commit again. Run all hooks on every file manually with:

```bash
uv run pre-commit run --all-files
```

## Add a dependency

```bash
uv add <package>             # runtime dependency
uv add --dev <pkg>           # development tool, in the dev group
```

Commit both `pyproject.toml` and the updated `uv.lock` so teammates and CI stay in
sync.

## Continuous integration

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

## Project layout

```text
Assignment_for_6700/
├── README.md                  # start here: team, aim, demo, quickstart, API with curl
├── CHANGELOG.md               # what changed for users in each release
├── pyproject.toml, uv.lock    # package, dependencies (dev group), tool config; pinned lockfile
├── Dockerfile                 # app image: uv sync --frozen, dependencies first, non-root, HEALTHCHECK
├── compose.yml                # app, llm, qdrant, caddy (proxy), prometheus + grafana (monitoring), jobs
├── caddy/Caddyfile            # HTTPS reverse proxy; only 80 and 443 are public
├── monitoring/                # Prometheus config, SLO rules, Grafana dashboard
├── .env.local.example         # every setting, development profile
├── .env.production.example    # every setting, deployment profile
├── .github/
│   ├── ISSUE_TEMPLATE/        # bug report, documentation, feature request
│   └── workflows/ci.yml       # lint, types, tests, gitleaks; build, smoke-test, publish the image
├── scripts/
│   ├── deploy.sh              # deploy a release, or roll back to an older one; writes deploy.log
│   ├── backup.sh, restore.sh  # back up the catalog and Qdrant to a GitHub release; verified restore
│   ├── smoke_image.sh         # smoke test CI runs on every image
│   ├── smoke_rag.py           # live check of the running stack
│   ├── bench_model.py         # model latency through the service's client
│   └── migrate_to_volumes.sh  # one-time move from bind mounts to named volumes (Nov 21)
├── src/myapp/
│   ├── app.py                 # FastAPI app: routes, response models, middleware, error mapping
│   ├── config.py              # typed Settings and ModelSettings from the environment
│   ├── model_client.py        # echo, OpenAI-compatible and fallback (an optional bigger model, then local) clients
│   ├── observability.py       # JSON logs, request IDs, Prometheus metrics
│   ├── ratelimit.py           # per-client sliding-window limits
│   ├── healthcheck.py         # the container's health check
│   ├── backup.py              # backups as GitHub data releases; verified restore
│   ├── llm_weights.py         # puts the pinned GGUF where llama.cpp loads it
│   ├── ingest/                # eCFR fetch, parse into catalog.sqlite, numbered migrations/
│   ├── vectordb/              # Qdrant collections, encoders, loader, hybrid search + reranker
│   ├── generation/            # /ask: schemas, prompt and model call, citation check
│   ├── evaluation/            # the fixed test set (questions.json), scoring, runner
│   └── web/                   # the page: HTML, CSS, JavaScript
├── tests/                     # pytest: API through TestClient, settings, fakes for the model, ...
│   ├── ingest/, vectordb/, generation/, evaluation/
│   └── fakes.py, conftest.py  # FakeModelClient and its fast and slow fixtures
└── docs/                      # architecture, runbook, postmortems and the rest: see docs/README.md
```

## Why it is structured this way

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
