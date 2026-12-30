# covidrohtak.sadahaq.org

Searchable archive of Rohtak COVID-19 orders and documents (167 PDFs from rohtak.gov.in) with extracted text. Deployed on Het by the SadaHaq deploy agent after the `main` CI check passes.

## Layout
- `index.html`, `app.js`, `style.css`: the single-page search UI. It loads `data.json`.
- `data.json`: extracted text and metadata for every PDF.
- `pages/<id>.html`: readable page per PDF. `text/<id>.txt`: plain text per PDF.
- `pdfs/<id>.pdf`: original PDFs, plus `pdfs/index.csv` (source URLs).
- `build_data.py`: regenerates `data.json`, `pages/` and `text/` from `pdfs/` (needs pymupdf; optional tesseract for OCR).
- `DEPLOY.md`: deployment notes.
