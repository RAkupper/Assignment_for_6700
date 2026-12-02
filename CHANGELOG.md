# Changelog

What changed for users in each release. The version lives in `pyproject.toml`;
each release is a Git tag (`v0.2.0`) and an image in the GitHub Container Registry
under the same tag. How to cut and deploy one: [docs/deployment.md](docs/deployment.md#release-and-deploy).

## 0.9.2

### Fixed
- Selecting a citation in an answer ("[1]") cleared the answer and the question:
  the link added a history entry with no question in it, and the handler that
  brings a question back on Back or reload emptied the page. The citation now opens
  and scrolls to its passage without leaving a history entry.
- The model sometimes copied one passage and gave it another passage's number, so
  the page warned that a figure was "not in source [1]". A sentence that copies a
  passage it does not cite, or states a figure only another passage has, now cites
  that passage.
- An answer cut off by the token limit ended mid-sentence ("... will be allowed a
  15-day"). The unfinished last sentence is now dropped when a finished one comes
  before it.
- A source number alone in the last paragraph ("...five years.\n\n[1]") backed
  nothing, so every sentence above it was flagged as having no source. It now joins
  the paragraph it belongs to.

### Documentation
- The docs no longer describe the class Qwen 14B as part of the stack: it never
  answered when we checked, and TEAM02 no longer sets `LLM_PRIMARY_BASE_URL` (removed
  on Dec 1). The optional primary model stays in the code, documented as a setting.

## 0.9.1

### Fixed
- When the model put source numbers before its sentences ("[1] First. [2]
  Second."), the citation check credited each number to the sentence before it, so
  the page flagged the wrong sentences. An answer that opens with a number is now
  read that way.
- The 1.5B model sometimes numbered its sentences [1] to [8] when there was one
  source, and the page warned on every sentence. The prompt now says which numbers
  exist ("The only source number you may cite is [1]") and to put each at the end of
  its sentence: on the test set, answers with inline citations went from 19 to 21 of
  21.

### Changed
- A sentence without a number of its own is backed by the next number in its
  paragraph ("A. B [1]." puts both on [1]), and its figures are checked against that
  source. Before, the first sentence was flagged even though one citation for two
  sentences from the same rule is ordinary writing. Locally, sentences backed by
  their source went from 26 of 58 to 36 of 44; the eight still flagged have a figure
  their source lacks or no number in their paragraph.
- `docker compose up -d` on a fresh clone now starts the whole stack: a one-off
  `llm-weights` service puts the pinned GGUF in the llm-models volume before llama.cpp
  starts. Since 0.7.2 only `scripts/deploy.sh` did that, so a plain `up` left llm
  without its model.

### Documentation
- The README follows the Deliverable 3 checklist, with every endpoint and a `curl`
  for each; its reference sections moved to `docs/` (security, configuration, api,
  development, vector-database), indexed in `docs/README.md`. HW2, Deliverable 2 and
  HW3 files moved to `docs/history/`.
- Every function, method and class has a docstring, and a test keeps it that way.

## 0.9.0

The root causes behind the Homework 3 findings (#57, causes 1, 2, 4, 5 and 6). This
release needs a catalog migration and a new index; see
[the runbook](docs/runbook.md#rebuild-the-index-for-090).

### Added
- 22 CFR 62, the J-1 Exchange Visitor Program, is indexed, with every amendment
  since 2020 (#57 cause 2, #46.5). Most J-1 rules, such as how long a research
  scholar may stay, are there rather than in 8 CFR 214.
- When the class Qwen 14B server is set (`LLM_PRIMARY_BASE_URL`), answers come from
  it, and from the local 1.5B whenever it fails; after a failure it is skipped for a
  minute (#57 cause 4). The page says which model wrote each answer.
- Every answer is checked in code: each sentence needs a source number that exists,
  and every number in it ("20 hours", "60 days") must appear in the passage it
  cites. The page lists any sentence that fails (#57 cause 4, #47.5).
- Thumbs up and down on each answer. Only the vote is kept, as the
  `app_answer_feedback_total` metric and a log line with the answer's request ID
  (#57 cause 6, #48.7).
- The page says how current the regulations are: the newest amendment in the index
  and when eCFR was last checked, from `/ready` (#57 cause 5, #48.4).

### Changed
- A passage that ends in a colon comes back with the subparagraphs it introduces,
  as they read on the date asked about, so evidence no longer stops at "...if:"
  (#57 cause 1, #47.3). A provision too long for the embedding model (over 200
  words) is indexed as overlapping 150-word windows, so a rule deep in a long
  paragraph can be found, and the model's excerpt is cut around the part that
  matched: "How many hours can I work on campus?" now ranks the on-campus rule
  first instead of third.
- "All visa types" is now "All student visas": F, J and M plus the sections that
  apply to everyone, not the H, L, O, Q and other classes that make up most of
  8 CFR 214 (#57 cause 2, #48.3, #46.6).
- F, J and M rules are tagged for the student only unless they are about the
  spouse or children, so an M-2 or F-2 asker no longer gets the student's own
  work rules (#57 cause 4, #46.2).
- Headings, visa tags and parents are versioned with the text: a question about
  August 2023 shows (f)(5)(iv) as "Preparation for departure", its heading then,
  not "Annual vacation", its heading since the 2026 rule (#57 cause 5, #48.10).
- `INGEST_ECFR_PARTS` defaults to the two indexed parts, 8 CFR 214 and 22 CFR 62.

## 0.8.0

Fixes for what the Homework 3 testers found on the page (#46–#49, tracked in #57).

### Added
- A "Not legal advice" notice under the intro and under every answer, pointing to the
  DSO or an immigration attorney (#48.6).
- The intro says who the app is for, where the rules come from, and that questions
  and answers are not stored (#48.5, #49.7).
- While an answer is on its way, the page counts the seconds (#46.1), and when it
  arrives the page scrolls to it (#49.5).
- Each answer says which question, visa type and date it is for, and a note appears
  when you change any of them (#49.10).
- The back button and a reload bring back the last question. It is kept in the tab's
  history, not in the URL, so it never leaves the browser (#47.8, #47.9).
- Each evidence card has a "View on eCFR" button (#49.6).

### Changed
- Evidence cards are titled by their heading ("On-campus employment") instead of
  the raw citation, and show "eCFR · Regulation · in force today" instead of field
  values like `status now: in_force` (#46.10, #47.2).
- The page shows each passage in full. The model still reads a shorter excerpt when
  the evidence is long (#47.3).
- Enter asks the question and Shift+Enter adds a line (#49.2). The button says "Ask"
  (#49.3). The examples are full questions, and clicking one no longer replaces a
  question you typed without asking first (#49.4, #49.9).
- Helper text is larger (#49.1).
- `/ask` and `/retrieve` answer 422 with a reason for a question without any words,
  such as "?", and for a date in the future; the date picker only offers January 1,
  2020 to today (#48.9, #49.8, #48.2).

## 0.7.2

### Fixed
- 0.7.1 never went live: llama.cpp, given only `--model-url`, started in router mode
  and listed a different cached model, so `/ready` failed and the deploy stopped
  ([postmortem](docs/postmortems/2026-11-28-pinned-model-not-served.md)). The GGUF
  is now downloaded at its pinned commit by `python -m myapp.llm_weights`, which
  `scripts/deploy.sh` runs before starting the stack, and llama.cpp loads it with
  `-m`. `LLM_MODEL_URL` is replaced by `LLM_MODEL_FILE`.

## 0.7.1

### Fixed
- The evidence header sent to the model read "status today: superseded to
  2024-01-01" for a rule in force before 2020 that later changed. It now reads "in
  force until 2024-01-01", and every date is a plain date instead of a timestamp.
- A search index outage showed users "Check Qdrant and load/activate the catalog".
  The page now says the search index is not available and to try again in a minute,
  and the app logs the underlying error, which it did not log before.
- A rejected question (HTTP 422) showed "Request failed (HTTP 422)" on the page. It
  now says the question could not be read.
- `scripts/deploy.sh` waits up to 600 s for the stack instead of 300 s, so a first
  start that downloads model weights is not reported as a failed deploy.
- The evaluation run no longer stops if a 200 response is not JSON; that case is
  scored as a failure.

### Docs
- `/ask` returns the passages with `status: "model_unavailable"` when the model
  times out or has no free slot; model-serving.md and rag-quickstart.md said 503 or
  504.
- `LLM_DEVICE` and `LLM_CACHE_DIR` are checked but read by nothing; the docs said
  compose uses them.
- The README lists `APP_LOG_JSON`, `APP_LOG_LEVEL` and the `monitoring` profile.
- evaluation.md has the v0.6.0 and v0.6.1 runs.

## 0.7.0

### Changed
- Every model loads from a fixed Hugging Face commit: the Qwen GGUF through a pinned
  `--model-url` (same weights as before, sha256 `6a1a2eb6...`), and BGE, BM25 and the
  reranker through `REVISIONS` in `vectordb/encoders.py`. A new upload to any of
  those repos can no longer change answers or the vectors under a built index. The
  first start after this release downloads the GGUF once more (1.1 GB).
- Every public module, class and function in `src/` has a docstring, and CI enforces
  it with ruff's `D` rules (Google style).
- The README opens with what the app does, who built it, how it works and a demo.

## 0.6.1

### Fixed
- Answers took twice as long after 0.6.0 (median 41.1 s against 23.0 s): Grafana,
  idle, used 90% of a CPU that llama.cpp needs. Grafana and Prometheus are now capped
  at a quarter of a CPU each, Grafana gets 512 MB, and its plugin downloads and its
  own alerting are off. With them stopped, two slow test questions took 12 s instead
  of 32 to 37 s ([postmortem](docs/postmortems/2026-11-25-monitoring-slowed-answers.md)).
- `/metrics` was public after 0.6.0: the Caddyfile was mounted as a single file, so
  Caddy kept the old one after `git checkout`. `caddy/` and `monitoring/` are now
  mounted as folders, and `scripts/deploy.sh` reloads Caddy and Prometheus.
- The SLO allows 45 s, not 30 s: 0.5.0 already took 23 s at the median and 34 s at
  most on TEAM02, one question at a time.
- 0.5.0's entry said answers got about 2 s slower; on TEAM02 it was 9 s.

### Changed
- `deploy.log` records the test set's median time next to its score.

## 0.6.0

### Added
- Logs are JSON lines through loguru, one `request` line per request with its route,
  status and time, plus `retrieval` and `model call` lines with passages, model,
  time and tokens. Questions, answers, keys and client addresses are never logged.
- Every response has an `X-Request-ID`; every log line for that request carries it.
- `/metrics` for Prometheus: requests, failures and time per route, `/ask` outcomes
  (including the empty-retrieval rate), model call time and failures, tokens per
  answer, retrieval time. Caddy does not serve it.
- A `monitoring` Compose profile with Prometheus and Grafana, neither public, and a
  provisioned dashboard. llama.cpp now exposes its own metrics.
- An SLO for `/ask`: 95% of requests over 7 days answered without a server error
  within 30 s, with recording rules and burn-rate alerts
  ([observability.md](docs/observability.md)).

### Changed
- The page and its scripts are cached per release: `/assets/app.js?v=0.6.0` is kept
  for a year, the page itself is revalidated on every visit, and answers stay
  `no-store`. A new release loads new code without a hard refresh.
- Caddy starts only once the app is healthy, so the first visits after a deploy get
  the page instead of a 502.
- Network failures on the page say "Could not reach the service" in every browser
  (Chrome's "Failed to fetch", Safari's "Load failed" and "Fetch is aborted").
- `print` is gone from `src/`: command-line tools log through loguru too, and ruff's
  `T20` rule keeps it that way. The unused `myapp.main` placeholder is removed.

## 0.5.0

### Changed
- Answers cite their sources inline: each sentence ends with [1], [2] for the
  passage it comes from. The prompt now lists the evidence as numbered passages
  instead of a JSON block, asks for 2 to 4 sentences with every relevant source,
  and puts the question last (#57, cause 4).
- The prompt states the visa chosen on the page, and the app flags F, M or J
  classes that do not exist (an "F-4" question) so the model says so instead of
  answering yes (#47.10).
- Measured on the test set with the same model and data: inline citations 0 to 19
  of 20 answers, all cases 22 to 23 of 25 (f4-stem-opt now passes), no case
  regressed. Answers are a sentence or two longer, and on TEAM02 that costs more
  than measured locally: the median answer went from 13.6 s to 23.0 s, the
  slowest from 24.5 s to 34.3 s.

## 0.4.0

### Changed
- A cross-encoder reranker (MiniLM-L6) rereads the top 20 hybrid-search candidates
  with the question and decides their order and relevance, instead of a single dense
  cosine cutoff (#57, cause 3). On the 25-question test set, retrieval alone: the
  right source in the top 3 went from 15 to 17 of 20, ranked first from 13 to 15,
  and vague or off-topic questions declined from 3 to 4 of 4. "What does Form I-983
  relate to?" is now answered instead of declined, and the M-1 work rule now comes
  first for "Can an M-1 student work while studying?". Deployed on TEAM02, the full
  test set went from 19 to 22 of 25 and the median answer from 18.4 s to 13.6 s,
  although the reranker itself costs about 3 s of CPU per question
  ([docs/evaluation.md](docs/evaluation.md#results)).
- New settings `SEARCH_RERANK_MODEL` (empty turns it off), `SEARCH_RERANK_CANDIDATES`
  and `SEARCH_MIN_RERANK`. A hit's `score` is now the reranker's score.

## 0.3.0

### Added
- Backups of the catalog, the other files in `/data` and a Qdrant snapshot, checked
  against a manifest of sha256 hashes and counts. Each one is uploaded as a
  `data-<UTC time>` release in this repo, off Jetstream2 (#55).
- A verified restore: nothing is replaced until every file, the catalog and the
  snapshot's point count match the manifest, and any failure puts everything back
  (#55).

### Documentation
- The runbook covers taking a backup, uploading it by hand while there is no token,
  restoring it, and a restore drill on empty volumes (#55).

## 0.2.1 (2026-11-24)

### Changed
- Every request to Qdrant gives up after `QDRANT_TIMEOUT_S` (5 s; 60 s in the jobs
  container) instead of relying on the client library's default. A search takes
  well under 0.2 s, so a stuck Qdrant now fails fast with a 503 and `Retry-After`
  (#66).

### Documentation
- A runbook with the exact commands and real outputs for each routine task (#63).
- The final architecture diagrams, including where each time limit sits (#64).
- A postmortem on the app's link breaking each time TEAM02's IP changed (#65).

## 0.2.0 (2026-11-24)

The walking skeleton becomes a service you can reach, ship and roll back.

### Added
- HTTPS at https://team02.cis240466.projects.jetstream-cloud.org through Caddy, which
  keeps working when the instance's IP changes (#51, #59).
- Rate limits: 10 `/ask` and 30 `/retrieve` a minute per client, then 429 with
  `Retry-After` (#51).
- When the model is down or busy, `/ask` still returns the matching passages, with
  status `model_unavailable` and a plain message on the page (#56).
- Each push to `main` publishes the image to GHCR after a smoke test, and each
  version tag publishes it under that version (#61).
- `scripts/deploy.sh <version>` deploys a release and rolls back to an older one,
  and logs each deploy.
- A fixed set of 25 questions with known answers, run after every deploy (#58).

### Changed
- `/generate` moved to `/admin/generate` and needs the `X-Admin-Key` header (#51).
- The app's port 8000 is no longer reachable from outside; use the HTTPS address (#51).
- Time limits are ordered so the user always gets an answer or a clear message: 60 s
  waiting for a model slot, 120 s for the model, 200 s at the proxy, 210 s in the page
  (#56).
- Up to two questions are answered at once, matching the model server's slots (#43).
- Source citations link to the regulation on eCFR, and answers point to the DSO (#45).
- Data lives in named Docker volumes (#54).
- `/health` reports the release version.

### Removed
- `/predict` and the digits classifier from Homework 2 (#45).

## 0.1.0 (2026-10-28)

The walking skeleton for Deliverable 2: `/ask` answers questions about 8 CFR 214
from eCFR with cited passages, filtered by visa type and date; a web page at `/`;
`/retrieve`, `/health` and `/ready` (#41).
