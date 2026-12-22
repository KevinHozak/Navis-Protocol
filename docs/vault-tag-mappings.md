# Library tag mappings

Open **Library → Tag mappings**. The inventory reads eligible Library Markdown
using the local read-only Vault configuration. Find an existing tag or select
**With suggestions**. Suggestions use the area keyword lists and never activate
automatically. Review the spelling variants, source formats and note count.

### Guided review

**Guided review** appears when eligible tags can add coverage. It lists up to
five unmapped tags. Each row shows how many more notes the tag would cover
after the rows above it, with alphabetical ties. Example paths are samples
of matching notes, including notes that may already have a sector.

Select sectors for any subset. The coverage preview counts each newly
classified note once. Shared notes have multiple selected tags. Potential
conflicts identify different proposed sector sets or existing sectors
outside the proposal. All these sectors coexist. Review the examples before
deciding whether to keep a proposed combination.

**Review selections** opens a summary without writing. **Edit selections**
returns to the draft. Only **Approve selected mappings** saves the reviewed
set together. A stale revision or invalid selection prevents the batch from
being applied. Closing or returning to the tag list discards the draft.
After saving, use **Approved** to remove individual mappings.

### Individual tags

Use **Multiple suggestions** to review ambiguous tags. **Example notes** shows
up to three eligible Library paths in alphabetical order. Coverage counts each
successfully scanned Library note with any native or approved sector once.
Skipped notes are outside the denominator. The preview changes only for notes
that would gain their first sector or lose their last. The dashboard can also
include Journal notes, so its total can differ.

1. Select one or more sectors. The preview shows your selection beside the
   currently approved sectors. Conflict counts identify notes that would keep
   additional sectors through native tags or another mapping.
2. Choose **Approve mapping**. A changed inventory or approval requires a fresh
   review. Reopen an existing map or trend report to see the new classification.
3. To undo, filter by **Approved**, choose a tag, use **Clear selection**, then
   **Remove mapping**. To keep only some sectors, uncheck the others and approve.

Native tags such as `#area/home` on notes remain independent. Mappings extend
sector membership for the Library rail, map, health and trends. The tagging
review identifies mapped sectors and avoids suggesting redundant native tags.
Only the separate **Apply selected tags** action appends tags to a note.

## Interpretation and storage

- Supported input includes inline hashtags, Markdown **Tags:** fields (including
  backtick-wrapped hashtags), comma-separated continuation lines, and simple
  front matter `tag` or `tags` scalars, lists and sequences. Quote hashtags
  in YAML. Free-standing code examples and HTML comments are ignored.
  Complex YAML structures are outside this parser's scope.
- A leading hash, letter case and Unicode canonical composition are normalized.
  Each key counts once per note. Different words remain separate, even if both
  suggest the same sector. Approvals include future matching notes.
- The reader skips paths it cannot address safely, unclosed Markdown blocks
  and notes exceeding 256 distinct keys. Denied notes never contribute to counts.
  Only currently visible vocabulary appears in the review.
- Approval files live under `NAVIS_MCP_STATE_DIR` as
  `area-mappings-<scope fingerprint>.json`. Scope includes root identity and
  access policy. Changing scope isolates approvals. Restoring a previous scope
  can reactivate its mappings. No note text is stored in the mapping file.
  A damaged mapping file can make reviews and sector views unavailable.
