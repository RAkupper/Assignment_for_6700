# Evaluation

A fixed set of questions with known answers, so we can tell whether a change makes
the app better or worse instead of trying a few questions by hand. Run it before
and after a change and compare the numbers.

The questions are in [`src/myapp/evaluation/questions.json`](../src/myapp/evaluation/questions.json).
Most come from the HW3 feedback (#46–#49), the rest are common F, M and J
questions. Each expected provision was checked against the eCFR text of 8 CFR 214
as of 2026-10-28, and `grace-period-2023` against 2023-08-01.

## Run it

Against TEAM02 or any running app (one `/ask` call per question, about 10 minutes):

```bash
uv run python -m myapp.evaluation --base-url https://<host> --out before.json
```

After a change, compare with the earlier run:

```bash
uv run python -m myapp.evaluation --base-url https://<host> --compare before.json
```

On TEAM02 itself, from the jobs container:

```bash
docker compose run --rm jobs python -m myapp.evaluation --base-url http://app:8000
```

`--only <case id>` runs one question; repeat it for more. The run waits and retries
when the app answers 429 (rate limit) with `Retry-After`.

## What counts as a pass

| Kind | Passes when |
| --- | --- |
| `answer` | the app answers, cites at least one provision in `expect_sources`, cites nothing in `forbid_sources`, the answer matches every `answer_has` regex and none of `answer_lacks` |
| `decline` | the app returns `insufficient_evidence`, or rejects the input with 422 |

The report also shows whether the correct source came first, and how many answers
had inline `[n]` citations. Neither is required for a pass.

## Results

Full runs on TEAM02 through `scripts/deploy.sh`, with the same 25 questions and the
same data (8 CFR 214, 3,882 provision versions).

| Metric | v0.3.0 (Nov 24) | v0.4.0 (Nov 24) | v0.5.0 (Nov 25) | v0.6.0 (Nov 25) | v0.6.1 (Nov 25) |
| --- | --- | --- | --- | --- | --- |
| All cases passed | 19/25 | 22/25 | 23/25 | 23/25 | 22/25 |
| Correct source retrieved | 16/20 | 18/20 | 18/20 | 18/20 | 18/20 |
| Correct source ranked first | 13/20 | 16/20 | 15/20 | 15/20 | 16/20 |
| Answers that passed | 16/21 | 18/21 | 19/21 | 19/21 | 18/21 |
| Declined when it should | 3/4 | 4/4 | 4/4 | 4/4 | 4/4 |
| Answers with inline citations | 0/19 | 0/20 | 17/20 | 17/20 | 18/20 |
| Median seconds per question | 18.4 | 13.6 | 23.0 | 41.1 | 5.1 |

v0.4.0 added the cross-encoder reranker (#57, cause 3). Three cases flipped to pass:

- `form-i983`: BM25 already found the training-plan rules, but their dense cosine
  (0.58) was under the 0.65 cutoff, so the app declined. The reranker scores them
  first.
- `m1-work`: the M-1 employment rule was 5th, outside the top 3. It is now first.
- `too-vague`: "Program limitations?" now scores below the reranker's cutoff and is
  declined instead of answered with an unrelated rule.

v0.5.0 changed the prompt. It
numbers the evidence, requires a source number on every sentence, states the
asker's visa, and flags visa classes that do not exist, which fixed `f4-stem-opt`
and took inline citations from 0 to 17 of 20. The answers are longer, so the median
went from 13.6 s to 23.0 s. A local run before the deploy had shown only about 2 s
more, so speed is now measured on TEAM02, not locally.

v0.6.0 added monitoring and changed no answers, but Grafana took 90% of a CPU and
the median doubled to 41.1 s
([postmortem](postmortems/2026-11-25-monitoring-slowed-answers.md)). v0.6.1 capped
Grafana and Prometheus, and the median fell to 5.1 s. `oncampus-hours` failed in
that run: the right source was retrieved third, as before, but the answer left out
the number 20. The small model words the same answer differently from run to run, so
one run can land at 22 or 23 of 25.

Still failing in v0.4.0, and why:

| Case | Cause | Fix |
| --- | --- | --- |
| `opt-length` | The 12-month limit is inside the long (f)(10) paragraph, which ranks 48th on dense search and never reaches the candidates. | Split long provisions or search pieces and return the section (#57, cause 1). |
| `f4-stem-opt` | The model answers yes for F-4, a class that does not exist. The visa type never reaches the prompt. | Fixed in 0.5.0: the visa type is in the prompt and nonexistent classes are flagged. |
| `degree-years` | The tester's wording ("how many years can I work on my Bachelor's") matches no provision well; every candidate scores about -6. | Declining is defensible. A clarifying question would help (deferred in #57). |

In v0.4.0 no answer had inline `[n]` citations; 0.5.0 fixed that (19 of 20).

### 0.9.0 on TEAM02

0.9.0 was deployed on Nov 30 with the steps in
[the runbook](runbook.md#rebuild-the-index-for-090): the catalog re-parsed (versioned
headings), 22 CFR 62 added, and a new index, `provisions_v3`, with 5,489 points. The
fetch also picked up an eCFR amendment of 2026-11-17 that removed 34 H-2A
provisions in 214.2(h); none of them is a student rule. Every answer came from the local
Qwen2.5-1.5B. The laptop run before the
deploy is kept for comparison (its speed is not comparable: the laptop has a GPU).

| Metric | v0.7.2 (TEAM02, Nov 29) | 0.9.0 (laptop, Nov 30) | 0.9.0 (TEAM02, Nov 30) |
| --- | --- | --- | --- |
| All cases passed | 23/25 | 24/26 | 24/26 |
| Correct source retrieved | 18/20 | 19/21 | 19/21 |
| Correct source ranked first | 15/20 | 16/21 | 16/21 |
| Answers that passed | 19/21 | 20/22 | 20/22 |
| Answers with inline citations | 18/20 | 19/21 | 19/21 |
| Declined when it should | 4/4 | 4/4 | 4/4 |
| Sentences backed by their source | not measured | 26/58 | 19/62 |
| Median seconds per question | 22.0 | 0.5 | 23.0 |

- New case `j1-scholar-duration` passes: the five-year limit is in 22 CFR 62.20(i),
  which was not indexed before.
- `oncampus-hours` ranks the on-campus rule first instead of third: the 380-word
  (f)(9)(i) is now embedded in windows instead of cut off at 512 tokens.
- `grace-period-2023` now also requires the 2023 heading, "Preparation for
  departure", on its card, and `m2-work` and `f2-work` forbid the student's own
  employment rules. All pass.
- Speed held: the median went from 22.0 s to 23.0 s and the slowest answer took
  39.7 s, inside the 45 s SLO, although the new index is 40% larger and long passages
  bring their subparagraphs.
- `m1-work` still passes, but its first correct source dropped from first to third,
  and the answer says an M-1 student "can work while studying, provided they meet
  the requirements for practical training", which misleads: (m)(13) forbids work
  except practical training after the course. The case only checks sources, so it
  passes anyway.
- `opt-length` still fails, and now with a wrong answer: no source about the 12-month
  limit reaches the model, so it answers with the 24-month STEM extension. The
  citation check does not catch this, because the 24 is in the passage it cites.
  Expanding "OPT" to "optional practical training" before searching fixed the
  retrieval but broke `opt-unemployment`, so it was left out. `degree-years` is still
  declined: the right provision ranks first but scores -6.0, far under the cutoff.
- "Sentences backed by their source" is new: the code's check of every answer
  sentence. With the 1.5B model most failures are sentences with no source number;
  a few state a number the cited passage does not contain. The same model scored
  26/58 on the laptop and 19/62 on TEAM02: it words answers differently from run to
  run, so this figure moves more than the pass count.

### Trying Qwen2.5-3B on TEAM02

Right after the 0.9.0 run, the same code and index were run with Qwen2.5-3B-Instruct
(Q4_K_M, 2.1 GB, revision `7dabda4`) in place of the 1.5B, through `LLM_MODEL_FILE`
and `LLM_MODEL` in `.env`, with the same 3 GB memory cap, two slots and 8,192-token
context. The stack was switched back to the 1.5B afterwards.

| Metric | Qwen2.5-1.5B | Qwen2.5-3B |
| --- | --- | --- |
| All cases passed | 24/26 | 17/26 |
| Correct source retrieved | 19/21 | 19/21 |
| Answers with inline citations | 19/21 | 13/14 |
| Sentences backed by their source | 19/62 (31%) | 15/23 (65%) |
| Median seconds per question | 23.0 | 55.3 |
| Answers cut off at the 120 s model limit | 0 | 7 |

The 3B writes better answers: where it answered, twice the share of its sentences
were backed by the passage they cite. But on TEAM02's two CPUs it is too slow: the
median answer took 55 s, over the 45 s SLO, and answers got slower as the run went
on (most of the first half took 40 to 63 s), until seven questions (`transfer-first-year`, `f2-work`,
`m2-school`, `m1-work`, `j1-stay`, `j2-work`, `f4-stem-opt`) ran past
`LLM_TIMEOUT_S` (120 s) and returned the passages alone with `model_unavailable`.
Retrieval is the same in both runs, so every failure is the model's time. The
slowdown during the run was not investigated; the memory cap, with 2.1 GB of
weights plus the cache, is the likeliest cause.

We kept the 1.5B. The 3B is the next step if the instance gets more CPUs (an
m3.quad has four).

### 0.9.1

0.9.1 changes the prompt (which source numbers exist, and the number at the end of
each sentence) and the citation check (citations placed before sentences; a number
backs the uncited sentences before it in its paragraph). It was measured on the
laptop before the deploy, with the same model and index as the 0.9.0 laptop run, and
on TEAM02 by `scripts/deploy.sh` on Dec 1 (`/data/eval-v0.9.1-20261201T143240Z.json`):

| Metric | 0.9.0 (laptop) | 0.9.1 (laptop) | 0.9.0 (TEAM02, Nov 30) | 0.9.1 (TEAM02, Dec 1) |
| --- | --- | --- | --- | --- |
| All cases passed | 24/26 | 24/26 | 24/26 | 24/26 |
| Correct source retrieved | 19/21 | 19/21 | 19/21 | 19/21 |
| Correct source ranked first | 16/21 | 16/21 | 16/21 | 16/21 |
| Answers with inline citations | 19/21 | 21/21 | 19/21 | 20/21 |
| Sentences backed by their source | 26/58 | 36/44 | 19/62 | 35/41 |
| Median seconds per question | 0.5 | 0.5 | 23.0 | 22.3 |

No case changed. The two sentence counts are not comparable one to one: 0.9.1 reads
a citation as backing the sentences before it in its paragraph, which 0.9.0 did
not, and the answers are shorter. The eight sentences still flagged are real: two
answers state a 15-day period their cited source does not contain, `m1-work`
answers without any source number, and two sentences in `j1-scholar-duration` have
no number in their paragraph. The question that prompted the change, "How long can
I stay in the US after graduation?" as of August 2023, had numbered its eight
sentences [1] to [8] with one source; it now cites [1] and passes the check, on the
laptop and on the live site.

On TEAM02 the same two cases fail as before (`degree-years`, `opt-length`), speed
held (median 22.3 s, slowest 42.2 s, inside the 45 s SLO), and the deploy was the
first with the `llm-weights` service, which ran and exited 0 under
`docker compose up --wait`.

### 0.9.2

Testing the live site on Dec 2 found three ways the 1.5B model's answers lost their
citations: a passage copied under another passage's number (the graduation question
cited [1] but copied [2], so the page warned "15 is not in source [1]"), a last
sentence cut off by the token limit, and a source number alone in the last
paragraph. 0.9.2 repairs each before the check (`tidy_citations` in
`generation/citations.py`), and selecting a citation no longer clears the answer.

Before the deploy, all 26 questions were asked through the live 0.9.1 site and the
new step was applied to those exact answers: 5 of 21 answers changed, sentences
backed by their source went from 41 of 44 to 44 of 44, and no case's `answer_has` or
`answer_lacks` result changed. Each renumbered citation now points at a passage
sharing 96 to 100% of the sentence's words, against 13 to 30% for the one it had.

`scripts/deploy.sh` on TEAM02 then ran the test set (`/data/eval-v0.9.2-20261202T232407Z.json`):

| Metric | 0.9.1 (TEAM02, Dec 1) | 0.9.2 (TEAM02, Dec 2) |
| --- | --- | --- |
| All cases passed | 24/26 | 24/26 |
| Correct source retrieved | 19/21 | 19/21 |
| Correct source ranked first | 16/21 | 16/21 |
| Answers with inline citations | 20/21 | 20/21 |
| Sentences backed by their source | 35/41 | 34/42 |
| Median seconds per question | 22.3 | 4.1 |

The same two cases fail (`degree-years`, `opt-length`). All eight flagged sentences
are in one answer: `j2-work` came back as Markdown headings and bullets with no
source number at all, which no repair can fix; every sentence of every other answer
was backed. The median is not comparable: the same 26 questions had been asked
through the site an hour earlier (median 22.5 s then), so the model server most
likely reused their processed prompts.

## Add a question

Add an object to `questions.json`:

```json
{
  "id": "opt-unemployment",
  "kind": "answer",
  "question": "How many days of unemployment are allowed during OPT?",
  "visa_type": "F-1",
  "expect_sources": ["8 CFR 214.2(f)(10)(ii)(E)"],
  "answer_has": ["\\b90\\b"],
  "origin": "core"
}
```

- `expect_sources` are exact citations. A trailing `*` also matches everything
  under it: `8 CFR 214.2(f)(9)(i)*` matches `(f)(9)(i)(A)` but not `(f)(9)(ii)`.
- `answer_has` and `answer_lacks` are case-insensitive regexes. Keep them loose,
  since the model's wording changes: a number or a key word.
- Look the provision up in the eCFR text for the date you are testing, not from
  memory. Paragraph numbers moved in the 2026 F-1 rule.
- `uv run pytest tests/evaluation` checks the file is valid.
