# Vector database (Qdrant)

Retrieval reads from a Qdrant collection built from `data/catalog.sqlite` (see
[docs/ingestion.md](ingestion.md) for the catalog and the handoff contract).
For the complete API + Qdrant + model-server stack, use `compose.yml` as described in
[the RAG guide](rag-quickstart.md). The standalone commands below remain useful
for developing the retrieval module locally.

## 1. Start Qdrant locally

```bash
docker run -d --name qdrant --restart unless-stopped -p 6333:6333 \
  -v qdrant_data:/qdrant/storage qdrant/qdrant:v1.19.2
```

The image is pinned so the server stays within one minor version of
`qdrant-client`. Data lives in the `qdrant_data` volume and survives
`docker rm`. The dashboard is at <http://localhost:6333/dashboard>.

## 2. Load the catalog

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

**How long rebuilding the data takes.** On TEAM02 on Nov 30 (v0.9.0), re-parsing 8 CFR
214 from its stored snapshots, fetching 22 CFR 62 and one new 8 CFR 214 amendment,
and parsing both took 62 s, and the loader embedded 5,489 points in 13.3 min with
`JOBS_CPUS=2`; the old collection kept serving the whole time. The first full build
(8 CFR 214 only, 64 snapshots, 3,882 provision versions) took 23 minutes, measured
Nov 6 on one CPU, the `jobs` container's limit: 170 s to fetch, 12 s to parse and 19.5 min
to load, with `jobs` peaking at 2.3 GB of memory. Almost all of it is embedding, so
run a load when nobody is testing. Restoring the same data from a backup took 4 s
onto empty volumes, plus downloading its 43 MB; see
[Back up and restore](runbook.md#back-up-and-restore).

## 3. Check and roll back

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

## 4. Search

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
