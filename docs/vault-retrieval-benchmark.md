# Private retrieval benchmark

Run `backend/scripts/benchmark_retrieval.py` with the configured read-only
search environment and an existing current index. The script takes a UTF-8
JSON array on standard input (1 MiB maximum, 1–128 judgments). It never
builds an index, changes configuration or sends the plan to a model. Use
trusted local inputs. Keep plans, results and comparison keys outside the
repository and synced folders.

## Freeze the evaluation first

Choose questions before examining rankings. Include exact terms, paraphrases,
questions about prior events or decisions, and plausible unanswerable cases.
Record the actual keyword query separately. Search evaluates that query using
the normal literal AND and quoted-phrase rules. A result measures retrieval
after query formulation, not how well an assistant understands a question.

Use one object per judgment. Here is a synthetic example. Replace the digest
with the SHA-256 of the original note bytes, including BOM and line endings.
Lines are one-based. Select a nonblank line containing the intended evidence.

```json
[
  {
    "id": "a",
    "judge": "agent",
    "kind": "historical",
    "question": "When did we choose the orchard site?",
    "query": "orchard site",
    "evidence": [{
      "path": "Journal/Example.md",
      "line": 2,
      "sha256": "0000000000000000000000000000000000000000000000000000000000000000"
    }]
  },
  {
    "id": "b",
    "judge": "agent",
    "kind": "negative",
    "question": "Did we order a greenhouse for the observatory?",
    "query": "greenhouse observatory order",
    "evidence": []
  }
]
```

Kinds are `exact`, `paraphrase`, `historical` and `negative`. Supply one to
eight evidence entries per positive case. Only negatives have empty evidence.
Keep `human` and `agent` labels separate. An ID can occur once per judge and
must identify the same question, query and kind. Use human only for actual
human judgments. Agree on valid alternative sources before scoring.

## Compare two revisions

From the repository root in PowerShell, using private absolute paths:

```powershell
$env:PYTHONUTF8 = '1'
$OutputEncoding = [Text.UTF8Encoding]::new($false)
Get-Content -LiteralPath $plan -Raw -Encoding utf8 |
  & $python -B backend/scripts/benchmark_retrieval.py |
  Set-Content -LiteralPath $report -Encoding utf8
if ($LASTEXITCODE) { throw 'Discard this run' }
```

Use a new report path per run. Record the revision, interpreter, plan order
and host privately. Use the same runner against both service revisions.
Compare only successful reports with equal comparison keys (ordered plan,
index generation and indexed source digests). Discard failed runs, including
timeouts, access changes and stale evidence. Do not substitute an empty list.
Repeat in alternating order on an otherwise idle machine for latency studies.
The script checks the selected evidence before and after each run. Search
rechecks the full allowed scope for each query.

Each judge gets per-kind counts and a pooled positive row. Divide counts by
that row's n. Top-one and top-five count queries with at least one expected
source at the indicated cutoff. Evidence-line hit@5 additionally requires
a matching digest and a returned line range touching an annotated line.
This proxy cannot establish semantic support or exact character overlap.
A missing expected source may reflect incomplete labels. Negative success
requires zero matches and no truncation. An empty result does not establish
that the answer is absent from all notes.

Median milliseconds include search, freshness checks and excerpt creation.
They exclude process startup, evidence preflight and scoring. The benchmark
uses the Python search service directly, without desktop or MCP transport.

## Comparing contextual retrieval

Repeat the same command with `--context` on the identical frozen plan.
This calls the read-only context service locally without changing MCP
configuration. Check both comparison keys before comparing results.
The context reader limits eligible sources to canonical Journal and Library
notes. Use judgments from that scope for a fair comparison. The top-five
scores include inferred results. A cited line hit tests span coverage only.
Evaluate view-change cues separately with dated positive and negative cases.
