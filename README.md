# wikidetect

The AI detector for Wikipedia cleanup: a Python package that finds AI text
on Wikipedia, with benchmark-calibrated scoring (desklib DeBERTa-v3-large,
local Apple-GPU), category-wide triage sweeps, a reproducible labeled
corpus, and a LoRA training pipeline to eventually beat the frozen baseline.

The rewriter that uses it lives in the **website** repo (`/wiki` on
ishamehta.ca, behind its login): the prompts, the two-pass pipeline, the
evals and the stance vocabulary are all in `../website/src/wiki/`. In
production this repo only builds the `detector` service (`Dockerfile.ml`),
which the website calls on the private network.

The two repos meet in a few files, which this package reads and writes in
the website checkout beside it (`WEBSITE_ROOT` overrides):

```
ml sweep ──► artifacts/sweeps/*.jsonl  (ranked findings: full text + revid)
                │  npm run wiki:promote  (in the website; human triage)
                ▼
        src/wiki/evals/cases/*.json ──► failing case? fix rules.ts BY PRINCIPLE
                │                         (or grow stance.json — that tightens
                ▼                          assertions, never the prompt)
        npm run wiki:evals  ── assertions + critic + detector p(AI) gate
                ▲
ml exemplars ──► src/wiki/exemplars.json (register calibration in the prompt;
                 every regeneration is a prompt change — evals gate it)
```

Nothing in the loop ever appends detector findings to prompt vocabulary:
failures become eval cases and principled prompt fixes, never ban-list
patches.

## Setup

Needs [uv](https://docs.astral.sh/uv/):

```bash
cd ml && uv sync                          # torch/transformers env
uv run wikidetect calibrate               # reproduce the benchmark numbers
uv run wikidetect serve                   # for the website's /wiki and its evals
```

Or run it in Docker: `docker compose -f docker-compose.dev.yml up --build`.

### Register exemplars

Known-good human prose is embedded in the rewriter's prompt as register
calibration (the website's `src/wiki/exemplars.json`). Regenerate with:

```bash
cd ml
uv run wikidetect exemplars "Caesium" "Thylacine"
uv run wikidetect exemplars --from "Wikipedia:Featured articles" --count 3
```

Candidates are stance-filtered, cleanly extracted (no wikitext husks), and
must score human-typical on the calibrated detector. Exemplars are a prompt
change like any other: validate with `npm run wiki:evals -- --fresh` in the
website before committing the new JSON there. A handful is the sweet spot;
the tool warns past four.

## The detector (`ml/`)

```bash
cd ml
uv run wikidetect detect suspect.txt      # p(AI) + benchmark-calibrated verdict
uv run wikidetect serve                   # long-lived HTTP scorer (model loads once)
uv run wikidetect sweep --category "..."  # ranked triage report for a category
uv run wikidetect calibrate               # benchmark -> artifacts/thresholds.json
```

- `serve` answers warm `/detect` and `/score` requests in well under 2s on
  127.0.0.1:8756 (the old stack paid a 30–60s model load per invocation).
- `sweep` overlaps concurrent Wikipedia fetches with batched GPU scoring
  through a shared sqlite score cache; a ~600-article month takes ~20–25
  minutes fresh (use `caffeinate -i` for unattended runs — a sleeping Mac
  suspends the GPU). Records carry full text and revid so findings can be
  promoted into eval cases even after the live article is cleaned up.
  Output: `artifacts/sweeps/<slug>.jsonl` + ranked `.md`, resumable.

Verdicts are phrased from measured benchmark operating points (catch rate
vs false-flag rate), never invented confidence. Detector output is a triage
signal, not proof: judge content against sources and history before acting.

### The corpus

Labeled data is versioned as manifests (`ml/manifests/corpus-*.jsonl`: one
row per sample with label, title, revid, sha256) plus a gitignored
content-addressed text store — `wikidetect corpus fetch` re-materializes
texts from the pinned revids and verifies hashes on any clone.

- **corpus-v0** is the frozen historical benchmark (`ml/corpus-v0/`,
  57 committed files) — permanently test-only.
- **corpus-v1** scales up: positives from every monthly cleanup category
  (whole-article tags trusted only on pages created after 2022-12-01);
  negatives from pre-2022-06-01 revisions in three strata — matched
  (pre-cutoff leads of the same tagged pages: hardest), random articles,
  and Featured Article leads.

```bash
uv run wikidetect corpus harvest --version v1          # all months (hours; resumable)
uv run wikidetect corpus split --version v1            # grouped, stratified 80/10/10
uv run wikidetect calibrate --samples ... --corpus-version v1
```

Category labels are editor suspicions: after calibrating, eyeball the
worst-scored positives / best-scored negatives and blocklist mislabels in
`ml/manifests/blocklist.txt`.

### Training

LoRA fine-tune of the desklib body on a corpus version, plain PyTorch loop,
runs tracked as directories under `ml/artifacts/runs/<name>/`:

```bash
uv run wikidetect train --name lora-a --corpus-version v1
uv run wikidetect eval lora-a
```

On a machine that can't take the full load, dial it down: `--max-length 384`
(the biggest lever; recorded in the run config so eval truncates the same
way), `--micro-batch 1` (accumulation keeps the effective batch at 16),
`--throttle 0.3` (sleep between micro-batches — slower wall-clock, usable
machine), and `--grad-checkpoint` if memory pressure/swap is the problem.

The eval always scores the frozen desklib baseline on the identical test
split. Adoption gate: the candidate must beat the baseline's test AUROC
without regressing FPR at the 0.90 operating point — only then does it get
calibrated into `artifacts/thresholds.json` and used for sweeps.

Findings so far: zero-shot perplexity methods (GPT-2 perplexity,
Binoculars) collapsed to near-chance on real cleanup data and were removed;
the supervised desklib detector holds AUROC 0.87 on corpus-v0.

## Repo layout

```
artifacts/             thresholds.json (calibration, read by the detector),
                       sweeps/ (gitignored bulk)
ml/                    wikidetect Python package (uv), corpus manifests,
                       corpus-v0 benchmark, training runs
Dockerfile.ml          the production detector image
```

## Notes

- Caches, venvs, sweeps, and corpus texts are gitignored; manifests and
  calibration are committed — the state that defines behavior is all in git.
- Detection is fully local — nothing leaves your machine after the one-time
  model download.
- Built for local use. If you expose the web app beyond localhost, add
  auth — the proxy will spend your key for anyone who can reach it.
- The tool can't confirm whether any claim is true; checking flagged claims
  against sources stays your job.
