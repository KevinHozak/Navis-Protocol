## Local Library document search

In Library, open **Document search**. Run an empty search for one preview per
distinct file, or enter up to 12 literal words that must occur on the same page.
Select a shared term to find pages in multiple documents. Results cite the
approved file, its Library note and the one-based PDF page. TXT has no page
numbers. Check coverage even when the search returns zero matches.

### Approve files

The application Python runtime needs the dependencies in
`backend/requirements.txt`, including pypdfium2. For the desktop app, select
that interpreter with `NAVIS_PYTHON` if needed. Keep the local read-only MCP
server configured for Library and its Markdown search index up to date.

Create `documents.json` in the private directory specified by
`NAVIS_MCP_STATE_DIR` beside `vault-index.db`. Keep it outside the repository
and Vault. Replace the example root with the current absolute Vault root.
Use exact Vault-relative names with forward slashes.

```json
{
  "root": "C:/Example/Vault",
  "documents": [
    {"note": "Library/Reading/Guide.md", "file": "Library/Files/Guide.pdf"},
    {"note": "Library/Reading/Field notes.md", "file": "Library/Files/Survey.txt"}
  ]
}
```

Each pair grants the local Library view access to that file at its current
path, including future revisions. Remove a pair or delete the manifest to
revoke access for subsequent searches. Close any already-open results.
Only approve trusted local PDFs and UTF-8 text. Both paths must pass the
existing Library policy. The note must also match the active Markdown index.
No filename guessing, URL fetching, directory scanning for attachments or OCR
by default. Links, private paths and excluded paths remain ineligible.
Files stored outside Library need a separate access decision.

### Coverage and limits

- Each request builds a temporary in-memory FTS5 index. The application
  rechecks files, notes, configuration and approvals before returning results.
  It leaves originals untouched and does not add document text to
  `search_vault` or expose another MCP tool. Any local client with access to
  the Library map endpoint can request searches of the approved set.
- Up to 32 pairs, 16 MiB per file, 64 MiB per batch, 200 pages per PDF,
  32,000 characters per PDF page and 500,000 per file. Identical files
  of the same format share the first citation. Search shows up to 30 hits.
  PDF parsing runs in a child process for up to 30 seconds within the local
  scan deadline. Use smaller batches for long files. This process has the
  user's privileges and is not a security sandbox.
- Coverage counts text, possible image scans, pages without text, OCR,
  failed, partial, limited and omitted pages. An image alone cannot prove a scan.
  Missing files, inaccessible entries and malformed PDFs have separate outcomes.
- To read image-only pages, opt into English OCR for the search. Install
  Tesseract with English data in the standard Windows Program Files folder,
  `/usr/bin` or `/opt/homebrew/bin`. Rendering and recognition stay local.
  Missing engines, failed recognition and empty OCR have separate labels.
  Verify OCR excerpts against the original page.
