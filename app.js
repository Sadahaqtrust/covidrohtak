(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var list = $("list"), q = $("q"), sel = $("file"), statusEl = $("status");
  var DATA, docs = [], shown = [], rendered = 0, CHUNK = 8, timer;
  var PDF_BASE = "pdfs/";

  function esc(s) { return s.replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function reEsc(s) { return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"); }
  function fmt(iso) {
    if (!iso) return "date unknown";
    var d = new Date(iso);
    return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
  }
  function fullText(d) {
    if (d._t == null) d._t = (d.file + " " + d.title + " " + d.pages.map(function (p) { return p.map(function (b) { return b.x; }).join(" "); }).join(" ")).toLowerCase();
    return d._t;
  }
  function hl(text, re) { var s = esc(text); return re ? s.replace(re, "<mark>$&</mark>") : s; }

  function render(d, re) {
    var a = document.createElement("article");
    a.id = d.file.replace(/\.pdf$/, "");
    var h = '<h2>' + hl(d.title || d.file, re) + '</h2><p class="meta">' + fmt(d.created) +
      ' (' + d.date_source.replace("_", " ") + ') &middot; ' + esc(d.file) + ' &middot; ' + d.page_count + ' p' +
      (d.ocr ? '<span class="badge">OCR</span>' : '') +
      (d.status !== "ok" ? '<span class="badge">' + (d.status === "partial_no_text_layer" ? "some pages without text" : "no text extracted") + '</span>' : '') +
      '<br><a href="' + encodeURI(d.page) + '">Full page</a><a href="' + encodeURI(d.text) + '">Plain text</a><a href="' + PDF_BASE + encodeURI(d.file) + '" target="_blank" rel="noopener">Open PDF</a>' +
      '<a href="' + esc(d.source_url) + '" target="_blank" rel="noopener">Original source</a></p>';
    if (d.status === "no_text_layer") h += '<p class="empty">No text could be extracted from this PDF. Open the PDF to read it.</p>';
    d.pages.forEach(function (p, i) {
      if (!p.length) return;
      if (d.page_count > 1) h += '<div class="page-label">Page ' + (i + 1) + '</div>';
      p.forEach(function (b) { h += b.t === "h" ? "<h3>" + hl(b.x, re) + "</h3>" : "<p>" + hl(b.x, re) + "</p>"; });
    });
    a.innerHTML = h;
    return a;
  }

  var io = "IntersectionObserver" in window ? new IntersectionObserver(function (e) { if (e[0].isIntersecting) more(); }, { rootMargin: "800px" }) : null;
  var curRe = null;
  function more() {
    var frag = document.createDocumentFragment(), end = Math.min(rendered + CHUNK, shown.length);
    for (; rendered < end; rendered++) frag.appendChild(render(shown[rendered], curRe));
    list.appendChild(frag);
    if (!io && rendered < shown.length) setTimeout(more, 50);
  }

  function apply() {
    var terms = q.value.trim().toLowerCase().split(/\s+/).filter(Boolean), f = sel.value;
    shown = docs.filter(function (d) {
      if (f && d.file !== f) return false;
      if (!terms.length) return true;
      var t = fullText(d);
      return terms.every(function (w) { return t.indexOf(w) >= 0; });
    });
    curRe = terms.length ? new RegExp("(" + terms.map(reEsc).join("|") + ")", "gi") : null;
    list.innerHTML = ""; rendered = 0;
    window.scrollTo(0, 0);
    if (!shown.length) list.innerHTML = '<p class="empty">No documents match.</p>';
    more();
    statusEl.textContent = "Showing " + shown.length + " of " + docs.length + " documents, oldest first." + (DATA.summary.no_text_layer ? " " + DATA.summary.no_text_layer + " have no extracted text." : "");
    if (f) history.replaceState(null, "", "#" + f.replace(/\.pdf$/, ""));
  }

  function init(data) {
    DATA = data; docs = data.docs;
    sel.innerHTML = '<option value="">All files (' + docs.length + ')</option>' + docs.map(function (d) {
      return '<option value="' + esc(d.file) + '">' + esc(d.file + " | " + fmt(d.created) + " | " + (d.title || "").slice(0, 60)) + "</option>";
    }).join("");
    var m = location.hash.slice(1);
    if (m && docs.some(function (d) { return d.file === m + ".pdf"; })) sel.value = m + ".pdf";
    q.addEventListener("input", function () { clearTimeout(timer); timer = setTimeout(apply, 200); });
    sel.addEventListener("change", apply);
    if (io) io.observe($("sentinel"));
    apply();
  }

  fetch("data.json").then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
    .then(init).catch(function (e) { statusEl.textContent = "Could not load data.json (" + e.message + ")"; });
})();
