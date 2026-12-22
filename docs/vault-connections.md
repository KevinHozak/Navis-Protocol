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
