#!/usr/bin/env python3
"""Extract text from pdfs/*.pdf into data.json for the SPA.

Also writes one page per PDF, named after the file:
  pages/<stem>.html  readable page (title, source, date, method, text per PDF page)
  text/<stem>.txt    plain UTF-8 text, PDF pages separated by a "=== Page N ===" line

Usage: pip install pymupdf pillow && python3 build_data.py
OCR: if the `tesseract` binary (with hin+eng traineddata; set TESSDATA_PREFIX if needed)
is installed, pages with no text layer are OCRed. Otherwise those files are flagged
"no_text_layer".
"""
import csv, html, json, os, re, shutil, statistics, sys
from multiprocessing import Pool
from datetime import datetime, timezone
try:
    import pymupdf as fitz
except ImportError:
    import fitz

HERE = os.path.dirname(os.path.abspath(__file__))
PDF_DIR = os.path.join(HERE, "pdfs")
OUT = os.path.join(HERE, "data.json")
PAGES_DIR = os.path.join(HERE, "pages")
TEXT_DIR = os.path.join(HERE, "text")
HAVE_OCR = bool(shutil.which("tesseract"))
OCR_LANG = "hin+eng"


def pdf_date(s):
    m = re.match(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?(?:([Zz+-])(\d{2})?'?(\d{2})?)?", s or "")
    if not m or not m.group(1) or m.group(1) == "0000":
        return None
    y, mo, d, h, mi, se = (int(x) if x else dflt for x, dflt in zip(m.groups()[:6], (0, 1, 1, 0, 0, 0)))
    try:
        dt = datetime(y, mo or 1, d or 1, h, mi, se)
    except ValueError:
        return None
    if m.group(7) in "+-" and m.group(7):
        off = int(m.group(8) or 0) * 60 + int(m.group(9) or 0)
        from datetime import timedelta
        dt = dt - timedelta(minutes=off) if m.group(7) == "+" else dt + timedelta(minutes=off)
    if not (2019 <= dt.year <= 2026):
        return None
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def filename_date(name):
    m = re.match(r"(20\d{2})(\d{2})(\d{2})", name)
    if m:
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3])).strftime("%Y-%m-%dT00:00:00Z")
        except ValueError:
            pass
    return None


def url_date(url):
    m = re.search(r"/uploads/(20\d{2})/(\d{2})/", url or "")
    return f"{m[1]}-{m[2]}-01T00:00:00Z" if m else None


WATERMARK = re.compile(r"^\s*scanned\s+(by|with)\s+camscanner\s*$", re.I)


def fallback_ocr(page):
    """OCR embedded page images after grayscale + autocontrast + 3x upscale (helps photos of paper)."""
    import subprocess, tempfile
    from PIL import Image, ImageOps
    doc, lines = page.parent, []
    for im in page.get_images(full=True):
        with tempfile.TemporaryDirectory() as td:
            pm = fitz.Pixmap(doc, im[0])
            if pm.n > 3:
                pm = fitz.Pixmap(fitz.csRGB, pm)
            src = os.path.join(td, "i.png")
            pm.save(src)
            img = ImageOps.autocontrast(Image.open(src).convert("L"))
            img = img.resize((img.width * 3, img.height * 3), Image.LANCZOS)
            img.save(src)
            r = subprocess.run(["tesseract", src, "-", "-l", OCR_LANG, "--psm", "4"],
                               capture_output=True, text=True, encoding="utf-8")
            lines += [l.strip() for l in r.stdout.splitlines() if l.strip()]
    return [(lines, 10.0, False)] if lines else []


def blocks_of(page, ocr):
    """Return list of {t:'h'|'p', x:text} for a page."""
    tp = page.get_textpage_ocr(language=OCR_LANG, dpi=300, full=True) if ocr else None
    d = page.get_text("dict", textpage=tp) if tp else page.get_text("dict")
    raw = []
    for b in d["blocks"]:
        if b.get("type") != 0:
            continue
        lines, sizes, bold = [], [], False
        for l in b["lines"]:
            t = "".join(s["text"] for s in l["spans"]).strip()
            if t:
                lines.append(t)
                sizes += [s["size"] for s in l["spans"] if s["text"].strip()]
                bold = bold or any(s["flags"] & 16 for s in l["spans"])
        lines = [l for l in lines if not WATERMARK.match(l)]
        if lines:
            raw.append((lines, max(sizes), bold))
    if ocr and not raw:
        raw = fallback_ocr(page)
    return raw


def extract(path, ocr_ok):
    doc = fitz.open(path)
    pages, all_sizes, empty, ocr_pages = [], [], 0, 0
    for pg in doc:
        raw = blocks_of(pg, False)
        if not raw and ocr_ok:
            try:
                raw = blocks_of(pg, True)
                ocr_pages += bool(raw)
            except Exception as e:
                print("OCR failed", path, pg.number + 1, e, file=sys.stderr)
                raw = []
        if not raw:
            empty += 1
        all_sizes += [s for _, s, _ in raw]
        pages.append(raw)
    base = statistics.median(all_sizes) if all_sizes else 10
    out = []
    for raw in pages:
        blocks = []
        for lines, size, bold in raw:
            text = re.sub(r"[ \t]+", " ", "\n".join(lines))
            single = len(lines) <= 2 and len(text) < 120
            if single and (size >= base * 1.2 or (bold and len(text) < 90)):
                blocks.append({"t": "h", "x": " ".join(lines)})
            else:
                blocks.append({"t": "p", "x": text})
        out.append(blocks)
    return doc.metadata or {}, len(doc), out, empty, ocr_pages


def work(args):
    f, path = args
    try:
        return f, extract(path, HAVE_OCR), None
    except Exception as e:
        return f, None, str(e)


def unavailable_reason(url):
    if "mohfw.gov.in" in url:
        return "Retried: mohfw.gov.in returns an HTML app shell (not a PDF) for this path, so no PDF could be downloaded."
    if "ncdc.gov.in" in url:
        return "Retried: ncdc.gov.in connection timed out; the file could not be downloaded."
    return "Retried: download failed."


def page_html(d, method):
    stem = d["file"][:-4]
    out = ['<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           "<title>%s | %s</title>" % (html.escape(stem), html.escape(d["title"] or stem)),
           '<link rel="stylesheet" href="../style.css">\n</head>\n<body class="docpage">',
           '<header class="top"><p><a href="../index.html#%s">&larr; All documents</a></p>' % html.escape(stem),
           "<h1>%s</h1>" % html.escape(d["title"] or stem),
           '<p class="meta">File: %s.pdf &middot; Date: %s (%s) &middot; %d page(s) &middot; Extraction: %s<br>'
           '<a href="../pdfs/%s">Open PDF</a><a href="%s" target="_blank" rel="noopener">Original source</a></p></header>'
           % (html.escape(stem), (d["created"] or "unknown")[:10], d["date_source"], d["page_count"], method,
              html.escape(d["file"]), html.escape(d["source_url"])),
           "<main>"]
    got = False
    for i, p in enumerate(d["pages"]):
        out.append('<section id="p%d"><div class="page-label">Page %d</div>' % (i + 1, i + 1))
        if p:
            got = True
            for b in p:
                tag = "h3" if b["t"] == "h" else "p"
                out.append('<%s lang="hi">%s</%s>' % (tag, html.escape(b["x"]).replace("\n", "<br>"), tag))
        else:
            out.append('<p class="empty">No text could be extracted from this page.</p>')
        out.append("</section>")
    if not d["pages"] or not got:
        out.append('<p class="empty">No text could be extracted from this PDF. Open the PDF to read it.</p>')
    out.append("</main>\n</body>\n</html>\n")
    return "\n".join(out)


def page_txt(d):
    parts = []
    for i, p in enumerate(d["pages"]):
        parts.append("=== Page %d ===\n%s" % (i + 1, "\n\n".join(b["x"] for b in p)))
    return "\n\n".join(parts) + "\n"


def main():
    rows = list(csv.DictReader(open(os.path.join(PDF_DIR, "index.csv"), encoding="utf-8")))
    docs, missing, jobs = [], [], []
    for r in rows:
        f = (r.get("file") or "").strip()
        path = os.path.join(PDF_DIR, f)
        if not f or not os.path.isfile(path):
            missing.append({"title": r["title"], "source_url": r["source_url"], "status": r["status"],
                            "reason": unavailable_reason(r["source_url"])})
        else:
            jobs.append((f, path))
    with Pool(int(os.environ.get("WORKERS", os.cpu_count() or 1))) as pool:
        results = {f: (res, err) for f, res, err in pool.imap_unordered(work, jobs)}
    byfile = {(r.get("file") or "").strip(): r for r in rows}
    for f, _ in jobs:
        r = byfile[f]
        res, err = results[f]
        if err:
            print("FAILED", f, err, file=sys.stderr)
            pages, n, empty, meta, ocr_pages = [], 0, 0, {}, 0
            status = "error"
        else:
            meta, n, pages, empty, ocr_pages = res
            chars = sum(len(b["x"]) for p in pages for b in p)
            status = "ok" if chars >= 20 else "no_text_layer"
            if status == "ok" and empty:
                status = "partial_no_text_layer"
        date, src = None, None
        for name, val in (("pdf_metadata", pdf_date(meta.get("creationDate"))),
                          ("filename", filename_date(f)),
                          ("source_url", url_date(r["source_url"]))):
            if val:
                date, src = val, name
                break
        docs.append({
            "file": f, "title": r["title"], "source_url": r["source_url"],
            "created": date, "date_source": src, "page_count": n,
            "status": status, "ocr": ocr_pages > 0, "ocr_pages": ocr_pages,
            "page": "pages/%s.html" % f[:-4], "text": "text/%s.txt" % f[:-4],
            "pages": pages,
        })
    os.makedirs(PAGES_DIR, exist_ok=True)
    os.makedirs(TEXT_DIR, exist_ok=True)
    for d in docs:
        method = "OCR (Hindi+English)" if d["ocr"] else "PDF text layer"
        if d["ocr"] and d["ocr_pages"] < d["page_count"]:
            method = "PDF text layer + OCR (Hindi+English) on %d page(s)" % d["ocr_pages"]
        if not any(d["pages"]):
            method = "none (no text could be extracted)"
        d["method"] = method
        stem = d["file"][:-4]
        with open(os.path.join(PAGES_DIR, stem + ".html"), "w", encoding="utf-8") as fh:
            fh.write(page_html(d, method))
        with open(os.path.join(TEXT_DIR, stem + ".txt"), "w", encoding="utf-8") as fh:
            fh.write(page_txt(d))
    docs.sort(key=lambda d: (d["created"] or "9999", d["file"]))
    summary = {
        "total_rows": len(rows), "pdfs": len(docs), "missing": len(missing),
        "text_ok": sum(d["status"] == "ok" for d in docs),
        "no_text_layer": sum(d["status"] in ("no_text_layer", "partial_no_text_layer") for d in docs),
        "ocr_files": sum(d["ocr"] for d in docs),
        "pages_generated": len(docs),
        "errors": sum(d["status"] == "error" for d in docs),
        "ocr_available": HAVE_OCR,
        "date_sources": {s: sum(d["date_source"] == s for d in docs) for s in ("pdf_metadata", "filename", "source_url")},
    }
    with open(OUT, "w", encoding="utf-8") as fh:
        json.dump({"generated": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                   "summary": summary, "missing": missing, "docs": docs}, fh, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
