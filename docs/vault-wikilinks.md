# Vault wikilinks

Open **Review wikilinks** on an eligible Journal or Library note to compare the two paths, the evidence and each proposed addition. **Apply this pair** accepts only that preview. Historical enrichment uses the same destination rules. Existing text stays intact. Review again if a note changes, moves or becomes inaccessible. MCP stays read-only.

## Reading a link

- A full path such as `[[Library/Reading/Book#Chapter 2|Read]]` selects a visible Markdown note. The label only changes what is displayed. An optional final `.md` is accepted.
- A bare title must be unique across visible notes. Use `./Book` for a sibling or `../Reading/Book` to walk up within the same collection. Use a full path to cross collections. Duplicate titles can be reviewed by full path. Case collisions on that path block approval.
- A unique heading or block ID such as `[[#Introduction]]` or `[[Book#^example]]` is highlighted in the linked note. A missing or ambiguous anchor opens the note with a warning.
- The app decodes once. For example, `Library/Rate #1 [50%].md` becomes `[[Library/Rate %231 %5B50%25%5D]]`. A literal `%20` becomes `%2520`. Existing links are never rewritten.
- Only references present in the source can be opened. Absolute filesystem paths, encoded separators and traversal outside the collection are blocked. Attachment embeds are never loaded by the link viewer.

## Review links in Vault health

The report shows source lines and counts within the visible inventory. Alias, anchor, encoding and relative-path counts can overlap. Repeated identical references in a note count once. Unsupported syntax and common attachment extensions are identified without looking up the destination. Unresolved can mean missing or outside scope. Check the source before changing a link. A fresh index rebuilds cached link features automatically.
