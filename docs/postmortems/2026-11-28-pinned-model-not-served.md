# 2026-11-28: for a few minutes answers came back as passages only, after 0.7.1

## What users saw

While 0.7.1 was starting, the page said the service was not ready, and a question
got the matching passages with "The answer model is not available right now"
instead of an answer. It lasted a few minutes, until the rollback to 0.6.1.

## How we found out

`scripts/deploy.sh` stopped on its own: `/ready` did not answer 200 within two
minutes, and the app logged "/ready answered 503: configured generation model is not
available on the model server" on every check.

## Timeline (Eastern)

- 20:03 the 0.7.1 deploy starts every container; all report healthy.
- 20:06 the deploy fails on `/ready` and prints the rollback command.
- 20:06 `curl localhost:8080/v1/models` inside the llm container lists
  `Qwen/Qwen2.5-1.5B-Instruct-GGUF:Q4_K_M`, status "unloaded", instead of
  `qwen2.5-1.5b-instruct`, and llama.cpp's log says "starting server in router mode".
- 20:06 `scripts/deploy.sh v0.6.1` starts; it passes 22 of 25, as before.

## Why it happened

- 0.7.0 replaced llama.cpp's `-hf <repo>:<quant>` with `--model-url <commit URL>`, to
  pin the weights to a commit.
- This llama.cpp build decides between serving one model and acting as a router by
  whether it was given `-m`, `-hf` or a Docker repo. A URL alone counts as no model,
  so it started as a router, found the old `-hf` download in its cache, and listed
  that under its repo name. Our `--alias` was not applied to it, so the name the app
  asks for was missing.
- llama.cpp answers its own `/health` with 200 as a router too, so the container
  looked healthy and only the app's `/ready` noticed.
- We could not run the llama.cpp container before deploying: the change was tested
  only by checking the file's sha256, not by starting the model server with it.

## What went well

- `/ready` checks the model name, not just that the server answers, so the deploy
  stopped instead of reporting success.
- 0.7.1's change to log why a check fails put the exact reason in the deploy output.
- Rolling back was one command, and 0.6.1's model was still in the cache, so it came
  back in seconds.

## What we'll change

- [x] Download the GGUF at its commit with `python -m myapp.llm_weights` (Hugging
  Face's client, which the app already uses for the other models) and load it with
  `-m`, which never starts a router (0.7.2, #60).
- [x] `scripts/deploy.sh` runs that download before starting the stack, so a fresh
  install and every deploy have the file (0.7.2).
- [ ] Start the model server once with any change to its command, locally or on a
  throwaway instance, before tagging a release.
