# HW2: measuring concurrent prediction requests

Kept for the record: `/predict` and the digit classifier were removed in 0.2.0
(#45). The results are in [measurements/](measurements/) and the write-up in
[discussion.md](discussion.md).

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
