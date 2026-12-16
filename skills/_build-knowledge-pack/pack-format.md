# knowledge-pack.json, format 1

One file at the top of the folder. Paths are relative to that folder and use forward slashes.

```json
{
  "format": 1,
  "files": [
    {
      "path": "COMP3010/lecture4.pdf",
      "sha256": "<lower-case hex SHA-256 of the PDF file>",
      "kind": "slides",
      "title": "Lecture 4: Optimisation",
      "topics": [{"title": "Gradient descent", "first": 12, "last": 18, "summary": "One sentence."}],
      "slides": [{
        "slide": 15,
        "title": "Gradient descent update rule",
        "text": "The slide's text, cleaned up.",
        "equations": ["\\theta_{t+1} = \\theta_t - \\eta \\nabla L(\\theta_t)"],
        "visual": "What any diagram, plot, table, code or picture shows and means; empty if none.",
        "concepts": ["gradient descent", "learning rate"],
        "synonyms": ["steepest descent", "step size", "GD"],
        "questions": ["What happens if the learning rate is too large?"]
      }]
    },
    {
      "path": "policies/fire-safety.pdf",
      "sha256": "<hex>",
      "kind": "document",
      "title": "Fire Safety Policy",
      "summary": "One or two sentences about the whole document.",
      "sections": [{
        "title": "4.2 Evacuation procedure",
        "first_page": 11,
        "last_page": 13,
        "summary": "Steps staff follow when the alarm sounds.",
        "keywords": ["evacuation", "assembly point"],
        "synonyms": ["fire drill", "muster point"],
        "questions": ["Where is the assembly point?"],
        "transcription": {"12": "Full text of page 12, only because page 12 is a scanned image."}
      }]
    }
  ]
}
```

Rules the website checks (it refuses the whole upload if any fails):
- `format` is the number 1. Every PDF in the folder that looks like slides (mostly landscape pages) has an entry.
- `kind` is exactly `"slides"` or `"document"`. Each `path` appears once.
- `sha256` is the lower-case hex SHA-256 of the exact bytes of the PDF, and is compared exactly (upper case fails). Re-run the skill after replacing or editing any PDF.
- Slide numbers and page numbers are whole numbers that are real pages of that PDF (1-based); each slide appears once; `first` ≤ `last` and `first_page` ≤ `last_page`.
- A `slides` entry has at least one slide record and a non-empty `title`. A `document` entry has at least one section and a non-empty `title`.
- Every slide `title`, topic `title` and section `title` is never empty. `text`, `visual` and `summary` are text when present. Lists (`equations`, `concepts`, `synonyms`, `questions`, `keywords`) contain only text.
- Every page of a section whose text layer is empty (pypdf `extract_text()` is empty after `.strip()`) has a `transcription` entry, keyed by the page number as a string, with non-empty text. Pages with a text layer need none.
- Slides you skip (title, agenda, "Questions?", blank, earlier steps of an animation build) are simply left out.
- `topics` may be left out; the website then makes one topic covering all slides.
