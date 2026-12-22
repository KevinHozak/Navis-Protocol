# Vault wikilinks

Open **Review wikilinks** on an eligible Journal or Library note to compare the two paths, the evidence and each proposed addition. **Apply this pair** accepts only that preview. Historical enrichment uses the same destination rules. Existing text stays intact. Review again if a note changes, moves or becomes inaccessible. MCP stays read-only.

## Reading a link

- A full path such as `[[Library/Reading/Book#Chapter 2|Read]]` selects a visible Markdown note. The label only changes what is displayed. An optional final `.md` is accepted.
- A bare title must be unique across visible notes. Use `./Book` for a sibling or `../Reading/Book` to walk up within the same collection. Use a full path to cross collections. Duplicate titles can be reviewed by full path. Case collisions on that path block approval.
- A unique heading or block ID such as `[[#Introduction]]` or `[[Book#^example]]` is highlighted in the linked note. A missing or ambiguous anchor opens the note with a warning.
- The app decodes once. For example, `Library/Rate #1 [50%].md` becomes `[[Library/Rate %231 %5B50%25%5D]]`. A literal `%20` becomes `%2520`. Opening a link never rewrites it.
- Only references present in the source can be opened. Absolute filesystem paths, encoded separators and traversal outside the collection are blocked. Attachment embeds are never loaded by the link viewer.

## Review links in Vault health

The report shows source lines and counts within the visible inventory. Alias, anchor, encoding and relative-path counts can overlap. Repeated identical references in a note count once. Unsupported syntax and common attachment extensions are identified without looking up the destination. Unresolved can mean missing or outside scope. Check the source before changing a link. A fresh index rebuilds cached link features automatically.


### Repair a moved note link

Open **Vault health** and select **Review links**. Choose **Review line** to
inspect the unresolved occurrences on that line. Compare the context, exact
before and after text and full destination. A unique filename is evidence
of a possible move. Check that the note is the one you intended.

Only a missing full Library or Journal path with a unique visible Markdown
title can be suggested. An anchor must resolve to exactly one heading or
block. Attachments, embeds, ambiguous titles, unsupported syntax, bare titles,
relative paths and denied destinations receive no automatic replacement.
Reviews are limited to 32 findings on one line and 4,096 characters per link.

**Approve repair at column** changes one occurrence. The service rechecks the
index generation, inventory, permissions, source and destination before saving.
The alias, anchor, encoding of unrelated text and line endings stay intact.
Use **Back to findings** to cancel. After a save, refresh once the index updates.
Repeated occurrences may still appear until reviewed individually. If a save
cannot be verified, inspect the source before retrying. MCP stays read-only.
