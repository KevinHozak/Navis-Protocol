# Local semantic similarity pilot

**Recommendation** Keep this experiment opt-in. It improved the small paraphrase
fixture, but fresh desktop processes took about a second longer and peak memory
increased substantially. Test hard negatives, longer notes and a representative
approved collection before considering a wider rollout. This pilot does not
change the knowledge graph, MCP tools, or literal Vault search.

## What changes

Related notes keeps existing keyword and synonym matches first. With fewer than
three matches, it can fill remaining slots by cosine similarity of at least 0.55.
The label shows a similarity score, not a probability. Results cite the original
note and line. Existing query eligibility still requires two usable concepts.
The current passage or draft is encoded locally in memory. Only the approved
candidate prefixes produce stored vectors. No Ollama, model server, API key or
runtime downloads are needed.

Up to 256 eligible Markdown notes may be selected across Journal and Library.
Each contributes up to three distinct non-heading lines, first 220 characters
per line, at least eight cleaned characters and two words. Each input is capped
at 96 tokens. The model uses CPU inference, attention-masked mean pooling and
unit normalization. Exact vector comparison scans at most 768 vectors.
Long documents and later passages have incomplete coverage.

## Synthetic benchmark

Run from the backend directory with the optional requirements, tzdata and psutil
installed. No personal Vault configuration is read by this benchmark.

```
python scripts/benchmark_semantic.py PATH_TO_MODEL_DIRECTORY
```

One Windows CPU run used a temporary Journal source, 16 Library notes and 16
queries. The first column uses the existing keyword and synonym strategy.
Both columns include live access and freshness checks. The measurements are
illustrative, not estimates of full-Vault performance.

| Measure | Baseline | With pilot |
| --- | ---: | ---: |
| Paraphrases with intended note first | 1/8 | 8/8 |
| Exact names with intended note first | 4/4 | 4/4 |
| Unrelated queries with any hit | 0/4 | 0/4 |
| Median in-process query after build | 34.00 ms | 45.48 ms |
| Slowest in-process query | 62.45 ms | 54.90 ms |
| Index build | 212 ms | 978 ms |
| Index file | 44 KiB | 84 KiB |
| Process peak working set | 34.1 MiB | 142.5 MiB |

The two stages ran sequentially in one process. Peak working set is cumulative.
The pilot added about 99.5 MiB of resident memory during its stage. Each 384-value
float32 vector needs 1,536 bytes before database overhead. The two model assets
total 23,513,036 bytes. In a separate check using three fresh Python invocations
of the native adapter per mode on the first paraphrase, median elapsed time
rose from 483 ms to 1,654 ms. This includes startup and excludes desktop rendering.

## Local setup

1. Use Python environments with the optional CPU wheels from
   `backend/requirements-semantic.txt` in both the index refresh job and the
   Library runtime. Check CPU support for the AVX2 artifact. The normal install
   has no dependency on these packages.
2. In the private `NAVIS_MCP_STATE_DIR`, create `semantic-model`. Obtain the
   pinned [tokenizer](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/tokenizer.json)
   and [quantized model](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/onnx/model_quint8_avx2.onnx)
   as `tokenizer.json` and `model.onnx` there. The runtime verifies byte sizes
   and SHA-256 digests in `services/semantic.py` before loading.
3. Create UTF-8 `semantic.json` beside `vault-index.db`. Use the exact Vault root
   and one to sixteen permitted subfolders or note paths. Example configuration

```json
{"enabled": true, "root": "C:/Example/Vault", "prefixes": ["Library/Pilot", "Journal/2026/09"]}
```

4. Run the normal local index refresh or wait for maintenance. Existing deny
   rules still apply. The private replacement generation includes the vectors
   and a checksum bound to source digests, model revision, extraction version
   and prefixes. Refresh rebuilds the selected pilot set and drops deleted or
   newly excluded data. Access changes invalidate the prior generation.
5. Remove `semantic.json` to stop returning semantic matches. Refresh to
   remove vectors from the active index. Treat backups and old copies as private.

Missing packages, invalid assets, damaged vector rows and oversized selections
leave ordinary keyword retrieval available. Live source validation failures
still block stale results. If fixing assets or packages without changing notes
or configuration, explicitly rebuild the index. A refresh that detects no
changes can otherwise keep the previous fallback generation.

## Private comparison

Keep semantic discovery disabled by default. Check passage coverage before
interpreting the scores. A note with no eligible passage cannot gain a semantic
match. Require a repeatable gain on independently judged queries, preserved
exact-name results, acceptable false positives and an acceptable resource cost
before expanding the selection.

Run from the backend directory with the optional requirements, tzdata and
psutil. Use a local, private, non-synced temporary directory outside the Vault
and repository. Keep the plan and report private. No personal data belongs
in the repository or command arguments.

```powershell
Get-Content -LiteralPath $privatePlan -Raw -Encoding utf8 | python scripts/benchmark_semantic.py $modelDirectory --private-stdin
```

Use a UTF-8 JSON plan of at most 64 KiB with explicit opt-in. Include 1 to 16
individual permitted Markdown paths and 3 to 32 distinct queries of at most
512 characters each. Fix one intended first result for each positive query
before running. Use null for unrelated queries. Include all three categories.
This synthetic example demonstrates the format.

```json
{
  "enabled": true,
  "notes": ["Library/Transport.md", "Library/Project.md"],
  "cases": [
    {"kind": "paraphrase", "query": "My car will not start", "expected": "Library/Transport.md"},
    {"kind": "name", "query": "Cobalt Finch", "expected": "Library/Project.md"},
    {"kind": "unrelated", "query": "Volcanic ash deposits", "expected": null}
  ]
}
```

The plan is separate from semantic.json. The runner reads the configured
access policy and copies only the selected text under numbered filenames
into a temporary directory. It checks source digests and configuration,
builds isolated lexical and hybrid indexes, tests a known passage, revokes
semantic access, verifies the original rankings and rebuilds without vectors.
Normal completion and handled failures remove temporary files. An interrupted
process may leave sensitive temporary files. No live index refresh is needed.

The aggregate report counts intended first results, queries with unwanted
hits and returned hits outside the judgments. Timings cover the isolated
subset, including freshness checks. RSS deltas are bytes and the process peak
is cumulative across stages. Results do not establish whole-Vault latency.
Set NAVIS_TEST_MODEL to the pinned model directory to include real inference
and revocation checks in the semantic tests.

## Comparing passage selection

Use a dedicated benchmark process for each run. With `--private-stdin`,
`--strategy` selects one of four policies. The default is `current`.
These experiments leave the installed extractor, live settings and index
unchanged. Only use explicitly selected notes. The benchmark temporarily
substitutes the extractor in its own process for both indexing and citation
validation. Do not run it inside a server.

- **current** uses the production rules.
- **headings** tries masked headings only when the note has no usable body.
- **compact** also considers short prose and list items, with a minimum of
  five cleaned characters and two alphabetic words.
- **article** handles a specific Markdown export that starts with a divider,
  a level-one title, an italic PDF source line, a blank line and a level-three
  section. It requires a closing divider. It keeps the title and eligible body
  prose, excludes the source line and section labels, and ignores the footer.
  This tests the case where a divider looks like the start of front matter.

All fallbacks retain existing nonempty selections, preserve source line
numbers and keep at most three distinct samples from the first 220 characters
of each candidate line. Heading and article candidates require eight cleaned
characters. Masked fields, reference blocks, links and code retain the shared
Markdown filtering rules. The model budget and similarity threshold stay fixed.

For a retrieval cohort use `exact`, `historical`, `paraphrase` and `unrelated`
together instead of the three pilot categories. Translate negative cases to
`unrelated` with null expected paths. Keep query wording fixed. If more than
16 sources are needed, predeclare balanced cohorts with separate inventories.
Do not compare their ranks directly with whole-library keyword search.

Reports count first-place hits, top-three hits by positive category, unrelated
queries with results and individual non-target results. Related notes returns
at most three sources. This differs from the top-five keyword benchmark.
Exclusion counts cover notes without a selected passage. A note can have more
than one reason, so do not sum those counts to estimate excluded notes.
Repeat runs in reverse strategy order with fresh processes. Check positive
controls and revocation before comparing ranks, vector counts, database size,
build time, query latency and resident memory. Keep all measurements private.
