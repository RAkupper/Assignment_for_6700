# Course history

Files from earlier assignments, kept as they were. None of them describes the current
app; see the [README](../../README.md) and [docs](../README.md) for that.

The repository started as the course's FastAPI service skeleton. HW2 added
Qwen2.5-1.5B-Instruct in a llama.cpp container (`/generate`, now `/admin/generate`
behind a key) and a scikit-learn digit classifier (`/predict`), which was removed in
#44 once `/ask` replaced it. The HW2 blocking-call audit is here and at the
`blocking-before` and `blocking-after` tags.

| File | From |
| --- | --- |
| [hw2/discussion.md](hw2/discussion.md) | HW2: the blocking-call audit and its measurements |
| [hw2/concurrency-audit.md](hw2/concurrency-audit.md) | HW2: how to rerun that audit at the `blocking-before` and `blocking-after` tags |
| [hw2/measurements/](hw2/measurements/) | HW2: before and after results of the audit |
| [hw2/docker-build/](hw2/docker-build/) | HW2: Docker build logs, rebuild times and image size |
| [d2-prototype-smoke.md](d2-prototype-smoke.md) | Deliverable 2: smoke test of the first retrieval prototype |
| [hw3-user-brief.md](hw3-user-brief.md) | HW3: the brief our testers worked from; their findings and our replies are issues #46 to #49 |
