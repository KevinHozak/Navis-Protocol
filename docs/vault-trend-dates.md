# Date choices in Topic trends

In Library, open **Topic trends** and select **Library**. Each date basis answers
a separate question. The default remains **Last modified** to preserve the
previous view. A spike in modification dates can reflect bulk copying or edits.

| Basis | Evidence |
| --- | --- |
| Last modified | Filesystem modification time in the Vault timezone |
| Created | Explicit creation fields such as `created` and `date_created` |
| Acquired | Explicit acquisition, purchase or addition fields |
| Published | Explicit publication fields, including publication year |
| Converted | Explicit conversion fields and dated “Transmuted from … on …” footers |

Journal trends always use the entry filename. Invalid and undated Journal entries
are skipped even when they have file timestamps or date fields.

## Reading the numbers

Coverage counts readable notes within the selected collection and sector across
all periods. The chart shows six consecutive periods ending at the selected
period. A period without dated notes has no denominator. A period with dated
notes but no topic matches has a zero share. Missing dates never fall back to
file timestamps. The collection skip count is separate from missing metadata.

Use **Inspect date sources** to browse dated and excluded notes. Field labels
and line numbers identify evidence. Open a row to inspect the original note
at the first cited line. The filesystem timestamp has no line in the note.

## Interpretation

- ISO dates keep their calendar day. Offset timestamps are converted to the
  configured Vault timezone. Local timestamps keep their recorded date.
- Numeric slash dates are accepted when only one interpretation is valid or
  both give the same day. For other slash dates, choose a reading order for
  the current view or keep the default exclusion. No choice edits the note.
- English month names are supported with a day and four-digit year. ISO month
  precision is sufficient for month, quarter and year views. Year-only values
  appear only in the yearly view.
- Compatible evidence uses the most specific date. Conflicting dates for one
  basis remain outside the timeline. Unsupported values, excess fields and
  missing evidence are reported as unknown. Only eight values per basis are
  retained plus an overflow marker.
- Evidence comes from simple front matter and labeled Markdown, including an
  immediately following date line. Generic dates, incidental dates in prose,
  code blocks and hidden comments do not supply historical dates.

The service reads dates from the same live, verified source bytes used for
trends. No new date index or note rewrite is required.
