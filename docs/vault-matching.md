# Matching text and source evidence

VAULT-S012 changes derived scoring in related notes, wikilink proposals,
historical review, area suggestions, knowledge maps, trends and shared document
terms. It does not change a note, the original document or literal search.

## What is scored

- Ignore front matter, code blocks, inline code, HTML comments, common generated
  fields, import footers, template prompts and selected source references.
  A subsequent heading starts a new section. Repeated identical scoring lines
  contribute once per note. Short distinct lines still contribute.
- Mask URLs, common bare domains, link destinations, area tags, known file
  suffixes, hashes and template placeholders. Retain Markdown link labels,
  ordinary filename stems, and words such as HTTP, JSON, PDF and OCR in prose.
  Retain explicit wikilink targets for graph navigation and native tags for
  sector classification. Trends also omit headings.
- Mask before slicing overlapping evidence windows. The source line number and
  character positions identify the original excerpt, including any visible
  formatting or URLs. Seeing a URL in an excerpt does not mean it was scored.
- Feature version 3 invalidates older derived rows. The reader computes missing
  features from checked source text until normal index maintenance rebuilds
  them. The literal FTS index remains the bounded first pass for candidates.
  A relevant note outside that candidate set can still be missed.

## Synthetic comparison

Run the pairs in `backend/tests/test_knowledge_text.py` against the matching
services. The baseline was commit `94a9048`. The same 14 pairs cover eight
unrelated examples and six relevant examples. The table counts pairs with a
match, or at least one shared derived term for map and trend features.

| Measure | Unrelated before | Unrelated after | Relevant before | Relevant after |
| --- | ---: | ---: | ---: | ---: |
| Related note | 8 | 0 | 6 | 6 |
| Wikilink proposal | 4 | 0 | 5 | 5 |
| Map term overlap | 3 | 0 | 6 | 6 |
| Trend term overlap | 3 | 0 | 6 | 6 |

The two-concept passage remains below the three-concept wikilink threshold.
These examples test the scoring stage directly. They do not estimate
corpus-wide precision or recall. Complex nested Markdown or unfamiliar templates may still contribute noise.
