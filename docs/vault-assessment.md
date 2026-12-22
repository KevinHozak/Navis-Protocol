# Compare Vault knowledge features across releases

Run from the repository root with the [Vault Python environment](vault-mcp.md). The standalone command prints a single JSON report. Keep saved reports local and outside the Vault and checkout. Even counts can be sensitive.

## Start with the deterministic fixture

```powershell
& .tools/mcp-venv/Scripts/python.exe -B backend/assess_vault.py
```

The default creates a temporary home, Vault, approval manifest and index. Four visible Markdown notes, one denied note and one approved text attachment exercise the normal service functions. Dates and queries are fixed. The fixture requires no live settings, network, OCR or model downloads. Expect identical counts across runs of the same release. Durations vary.

The expected first discovery result and wikilink destination are the sleep guide. The expected tag for the advice note is the self area. Each probe has one labeled positive. `quality_pass` requires exactly that item in both passes for all three probes. `relevant / suggestions` gives precision when suggestions exist. A missing expected result scores a miss. This small regression check cannot estimate personal relevance.

## Optional live assessment

Only use this command when you want to measure your configured Vault. Allow several minutes on a large or cloud-backed collection. Keep the collection idle.

```powershell
& .tools/mcp-venv/Scripts/python.exe -B backend/assess_vault.py --live
```

The local read-only MCP configuration controls roots, exclusions, timeouts and existing index location. The command never refreshes the live index, approves mappings, applies suggestions or enables OCR. Document search uses existing PDF/text approvals. Related notes can use the existing optional local semantic index. The report includes no source hashes, names, paths, search hits, excerpts or exception details.

The two snapshots compare raw-byte digests in memory for eligible configured Markdown and approved readable attachments. They exclude denied files and cannot detect a temporary change reverted between snapshots. A false or unknown integrity result, an unstable generation, a failed service call or a failed synthetic quality check gives a nonzero exit. A setup failure produces a generic error. If the index is stale, let the normal refresh finish before trying again.

## Read the report

- **Services** measure elapsed milliseconds around the actual Python calls, including their access and freshness checks. They exclude HTTP, desktop rendering and report summarization. `cold` is the first pass in this process after inventory and index diagnostics. `warm` repeats the same calls in the same order. Filesystem caches are never flushed.
- **Diagnostics** count eligible sources, missing roots, cached features and indexed records. Synthetic runs also time a clean build and an unchanged rebuild and count feature extractions. An unchanged fixture should need zero new extractions. Keep these times separate from service latency.
- **Coverage** includes search hits, mapped nodes and edges, dashboard findings, trend participation and date fields, mapping coverage, document extraction outcomes and the first history review page. Missing samples and unconfigured document search are reported separately from failures.
- **Suggestion evidence** counts reasons, similarity scores or supporting topics. The fixed sleep query samples discovery. Wikilinks use the latest eligible Journal filename or the first eligible Library sample. Tag preview uses the first eligible Library sample in path order. Live relevance stays unscored because there are no human labels. Empty results and evidence counts are useful for spotting regressions. They do not measure correctness.

## Compare two versions

1. Record the commit separately with `git rev-parse HEAD`. Use the same Python environment, report schema, mode, machine, source contents, permissions, model settings and timeout for each release. Run the default fixture first.
2. Run each version three times in fresh processes. Check exit codes, `sources_unchanged`, `stable_index`, missing roots, coverage and service states before comparing timings. Discard interrupted runs. Track failures and skipped samples separately.
3. Compare median milliseconds per service and phase. Calculate percentage change as `100 * (new - old) / old` for nonzero baselines. Compare result counts, quality and cold-to-warm differences alongside time. A faster run that scanned fewer sources needs investigation.

## Vault health maintenance

Open **Vault health** in Library. The link queue puts repair candidates first.
Filter by eligibility, reason, note path or review status. **Same cause** shows
other findings with the same target and reason within the visible scope.
A link without a verified replacement stays informational. Open the source to
inspect it. Attachment and unsupported targets never authorize an edit.

**Open** is the default queue. Mark any finding **Reviewed**, **Deferred** or
**Dismissed**. Choose its status or **All** to find it again and set it back
to **Open**. These decisions never change a note or reduce the measured count.

Choose **Save baseline** on a complete inventory. After the index refreshes,
each category shows new and no-longer-found counts against that snapshot.
Choose **New** for the incoming findings. **Replace baseline** starts a new
comparison. A disappearance can also mean a rename, deletion or change in
classification. Comparisons pause when a configured folder is unavailable.

The browser or desktop profile stores opaque identifiers, decisions and a
baseline timestamp, scoped to the Vault and access rules. Identifiers are
hashes, not encryption. No source text, repair previews or approvals are saved.
Link identities follow a target and reason within a source across line moves.
Other identities follow the path or duplicate group membership. If a finding
returns with the same identity, its previous decision still applies. Clearing
site data removes the history. If storage fails, changes last only while open.

A candidate requires a fresh **Review line** preview. Inspect each proposed
destination and approve one column at a time. Other links on the same line
remain unchanged. After a save, wait for reindexing and refresh before
reviewing another occurrence. A changed generation, source, destination or
access scope can invalidate a pending repair.
