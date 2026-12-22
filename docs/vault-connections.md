# Knowledge map connections

In Library, open **Knowledge map** and choose **Connections**. Select a connection to see its supporting terms and open either note. A saved wikilink identifies its source. Inferred connections are calculated locally and never write links or modify notes.

## How the graph connects isolated notes

The map keeps existing explicit links and topic matches. A second pass considers only notes that have no edges yet. It looks for two kinds of evidence in the same visible Journal and Library inventory.

- **Body terms.** Longer notes can share several specific concepts without reaching the initial similarity threshold. A new match requires four shared terms and a Dice score of at least 0.13 over eligible terms.
- **Title terms.** A Library note with one through nine extracted body terms can match another Library filename. Both notes must have usable text. Three shared title terms and a Dice score of at least 0.40 across the cleaned titles are required. The map labels this evidence separately. Folder names do not contribute.

Dice similarity is twice the shared count divided by the combined sizes of the two term sets. Each match needs at least two terms occurring in at most 64 notes. Terms occurring in up to 256 notes can support a match. Both limits shrink to 20% of smaller collections with a floor of four. The title and body passes count frequencies separately. Generic import labels are excluded.

Each isolated note nominates up to two candidates per evidence type. Body matches take precedence. After ranking, both ends have a limit of two additional connections each. These rules do not cap existing saved links.

## Reading the results

Vault health uses the same graph before interactive filters. Notes with incomplete analysis appear under incomplete scans and are excluded from the dashboard isolation count. Filtering the map may hide neighbors. A connection indicates shared vocabulary. Check the sources to judge relevance, especially for repeated series titles.

Compare dashboard isolation, edge counts and service timings with the [assessment command](vault-assessment.md) on a stable index. No index migration, model or extra access is required.

## Reviewing suggestions

Select a suggestion to compare its shared terms and open either source.
**Dismiss suggestion** hides the pair from this map profile. Choose
**Dismissed** and **Restore connection** to show it again. Both endpoints
must match the current filters. Reset the view to see all available pairs.
Saved links cannot be dismissed. Dismissals affect the visible edges and
counts only. Topic labels and Vault health still describe the underlying graph.

The browser or desktop profile stores SHA-256 identifiers derived from the
Vault root and both relative paths. These are preferences, not encryption.
Renaming a note creates a different pair. A new suggestion for the same paths
stays hidden even after reindexing. Clearing site data removes preferences.
If storage fails, the map reports that changes last only while open.

## Relevance checks

After nomination, both passes require at least two terms outside a routine
and metadata vocabulary among the five displayed terms. Library series numbers
and shared title prefixes with unrelated subtitles can disqualify a pair.
A shared run of three terms occurring in at least three Library feature rows
is potential boilerplate. If it accounts for at least two displayed terms,
two other specific terms must remain. Feature order reflects term frequency,
not necessarily adjacent words in the source. Journal pairs with matching
first twelve ranked terms but differing remaining rows are treated as likely
repeated checklists. These heuristics can miss legitimate series or repeated
subjects. They do not replace rejected candidates or affect saved links.

Run `python backend/scripts/benchmark_connections.py` for the disposable
smoke comparison. For private review, sample inferred pairs by evidence
type and collection, review both endpoints, and label useful, recurring,
series or uncertain before computing the new scores. Keep uncertain pairs
separate. Compare retained useful pairs, false positives and isolated nodes
on the same generation. Keep all private judgments and counts outside Git.
