# Security

What reaches the app from the internet, and what checks a request passes on the way.

**Open ports.** On TEAM02 only Caddy publishes ports to the internet (80 and 443).
The app publishes 8000 on `APP_BIND`, which defaults to `127.0.0.1`, so only the
instance itself reaches it. Qdrant and llm publish nothing; the app reaches them by
service name on the Compose network. Check with `docker ps`: the `PORTS` column
should show `127.0.0.1:8000->8000/tcp` for the app and `0.0.0.0` only for Caddy.

**HTTPS.** Caddy (the `proxy` profile) gets and renews a certificate for
`APP_DOMAIN` and redirects http to https, so questions, which can describe a user's
visa status and plans, are encrypted on the way. Setup is in
[docs/deployment.md](deployment.md#https-with-caddy-first-time-only).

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
([observability.md](observability.md)). `/ask` and `/retrieve` send `Cache-Control: no-store` so browsers and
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
