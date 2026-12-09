#!/usr/bin/env python3
"""Render Formacion articles.

Reads Markdown files from content/formacion/*.md (written by the CMS or by hand),
turns each into a standalone page <slug>.html at the repo root that reuses the
shared chrome from cultura-nacional-uruguaya.html, and rewrites the article list between the
<!-- ARTICLES:START --> / <!-- ARTICLES:END --> markers inside cultura-nacional-uruguaya.html.

Run from the repo root:  python scripts/render_articles.py
Pure stdlib + `markdown` + `pyyaml`.
"""
import io, os, re, sys, json, html, glob
from datetime import datetime, timezone
from email.utils import format_datetime
from html.parser import HTMLParser
from xml.sax.saxutils import escape as xesc

import yaml
import markdown

import og_image
from programar import programado, fecha_programada

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTENT = os.path.join(ROOT, "content", "formacion")
TEMPLATE = os.path.join(ROOT, "cultura-nacional-uruguaya.html")
OG_DIR = os.path.join(ROOT, "og")
FEED = os.path.join(ROOT, "feed.xml")
SITEMAP = os.path.join(ROOT, "sitemap.xml")
INDEX_NAME = "articulos.html"
INDEX = os.path.join(ROOT, INDEX_NAME)
# Artículos mostrados en la portada de Formación; el resto vive en el índice completo.
HUB_LIMIT = 6
# URL publica del sitio. Cambiar si se pasa a dominio propio (p. ej. https://resurgirnacionaluy.org/)
SITE = "https://resurgirnacionaluy.org/"
STATIC_PAGES = ["", "ideario-y-valores-rn.html", "cultura-nacional-uruguaya.html", "catolicismo-en-uruguay.html",
                "lecturas-para-el-uruguay.html", "financiamiento.html", "hora-de-gracia.html"]
# tienda-resurgir-nacional.html queda afuera del sitemap a proposito: la
# Tienda esta oculta al publico hasta terminar de configurar el pago (ver
# el comentario en tools/src/index.html junto al link de nav que se saco).
MARK_A = "<!-- ARTICLES:START -->"
MARK_B = "<!-- ARTICLES:END -->"
INDEX_MARK_A = "<!-- PUBINDEX:START -->"
INDEX_MARK_B = "<!-- PUBINDEX:END -->"
INDEX_TEMA_MARK_A = "<!-- PUBINDEXTEMA:START -->"
INDEX_TEMA_MARK_B = "<!-- PUBINDEXTEMA:END -->"
TEMA_ORDER = [
    "Teoría política",
    "Historia nacional",
    "Fe católica",
    "Cultura y sociedad",
    "Economía social",
]
GEN_MARK = "<!-- generated:formacion-article -->"
RESERVED = {"index", "vision", "formacion", "sagradocorazondejesus", "biblioteca", "admin", "404",
            "readme", "articulos",
            "ideario-y-valores-rn", "catolicismo-en-uruguay", "cultura-nacional-uruguaya",
            "lecturas-para-el-uruguay", "tienda-resurgir-nacional", "financiamiento", "hora-de-gracia"}
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
MESES_AB = ["ene", "feb", "mar", "abr", "may", "jun", "jul",
            "ago", "sep", "oct", "nov", "dic"]


def _lp(p):
    """En Windows, rutas >= 260 chars necesitan el prefijo \\\\?\\. No-op en Linux (CI)."""
    p = os.path.abspath(p)
    if os.name == "nt" and len(p) >= 255 and not p.startswith("\\\\?\\"):
        return "\\\\?\\" + p
    return p


def rd(p):
    return io.open(_lp(p), encoding="utf-8").read()


def wr(p, s):
    io.open(_lp(p), "w", encoding="utf-8", newline="\n").write(s)


def esc(s):
    return html.escape(str(s), quote=True)


def fecha_es(s):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    if not m:
        return str(s or "")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return "%d de %s de %d" % (d, MESES[mo - 1], y)


def fecha_corta(s):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(s or ""))
    if not m:
        return str(s or "")
    y, mo, d = int(m.group(1)), int(m.group(2)), int(m.group(3))
    return "%d %s %d" % (d, MESES_AB[mo - 1], y)


def _collapse(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


# --- Sanitizador de HTML (stdlib, sin dependencias nuevas) --------------------
# Los artículos los suben redactores autorizados vía el CMS, pero el Markdown
# admite HTML crudo (extensión "extra" de `markdown`) y una cuenta comprometida
# o un descuido podría meter <script>/onerror/etc. en un artículo publicado.
# Esto corre SIEMPRE sobre el HTML que sale de `markdown.markdown()`, antes de
# escribirlo en la página: solo se permite una lista blanca de etiquetas y
# atributos; el resto se elimina (o se elimina junto con su contenido, para
# <script>/<style>/<iframe>/etc.).
_SAFE_TAGS = {
    "p", "br", "hr", "h2", "h3", "h4",
    "ul", "ol", "li", "blockquote",
    "strong", "b", "em", "i", "u", "s", "sub", "sup", "mark",
    "a", "img", "code", "pre", "span",
    "table", "thead", "tbody", "tr", "th", "td",
}
_DROP_WITH_CONTENT = {
    "script", "style", "iframe", "object", "embed", "form", "input", "button",
    "textarea", "select", "option", "noscript", "svg", "math", "link", "meta",
    "base", "template",
}
_SAFE_ATTRS = {"a": {"href", "title"}, "img": {"src", "alt", "title", "width", "height"}}
_SAFE_URL = re.compile(r"^(https?:|mailto:|#|/|\.)", re.I)


class _HTMLSanitizer(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out = []
        self._skip_tag = None
        self._skip_depth = 0

    def _open(self, tag, attrs, self_closing):
        tag = tag.lower()
        if self._skip_depth:
            if tag == self._skip_tag:
                self._skip_depth += 1
            return
        if tag in _DROP_WITH_CONTENT:
            self._skip_tag, self._skip_depth = tag, 1
            return
        if tag not in _SAFE_TAGS:
            return  # etiqueta no permitida: se descarta, pero se conserva el contenido
        allowed = _SAFE_ATTRS.get(tag, set())
        kept = []
        for name, value in attrs:
            name, value = (name or "").lower(), value or ""
            if name not in allowed:
                continue
            if name in ("href", "src") and not _SAFE_URL.match(value.strip()):
                continue
            kept.append('%s="%s"' % (name, html.escape(value, quote=True)))
        self.out.append("<%s%s%s>" % (tag, (" " + " ".join(kept)) if kept else "",
                                       " /" if self_closing else ""))

    def handle_starttag(self, tag, attrs):
        self._open(tag, attrs, False)

    def handle_startendtag(self, tag, attrs):
        self._open(tag, attrs, True)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._skip_depth:
            if tag == self._skip_tag:
                self._skip_depth -= 1
            return
        if tag in _SAFE_TAGS:
            self.out.append("</%s>" % tag)

    def handle_data(self, data):
        if not self._skip_depth:
            self.out.append(html.escape(data, quote=False))


def sanitize_html(s):
    p = _HTMLSanitizer()
    p.feed(s or "")
    p.close()
    return "".join(p.out)


def seo_title(title, suffix="Resurgir Nacional", limit=62):
    """<title> pensado para el buscador: sin punto final y con el sufijo de marca
    solo si cabe (Google corta alrededor de los 60 caracteres)."""
    t = " ".join(str(title).split()).rstrip(". ")
    full = "%s · %s" % (t, suffix)
    return full if len(full) <= limit else t


def seo_desc(text, extra="", limit=155):
    """Meta description de 70-155 caracteres: completa las muy cortas con `extra`
    y recorta las largas (el resumen entero de un articulo llega a 1000+) en un
    limite de palabra."""
    t = " ".join(str(text or "").split())
    if extra and len(t) < 75:
        t = "%s. %s" % (t.rstrip(". "), extra)
    if len(t) > limit:
        t = t[:limit - 1].rsplit(" ", 1)[0].rstrip(",;:.-—") + "…"
    return t


def parse_md(text):
    text = text.lstrip("﻿")
    if text.startswith("---"):
        parts = text.split("---", 2)
        if len(parts) == 3:
            meta = yaml.safe_load(parts[1]) or {}
            return (meta if isinstance(meta, dict) else {}), parts[2].strip()
    return {}, text.strip()


def load_articles():
    arts = []
    for path in sorted(glob.glob(os.path.join(CONTENT, "*.md"))):
        slug = os.path.splitext(os.path.basename(path))[0].lower()
        slug = re.sub(r"[^a-z0-9-]+", "-", slug).strip("-")
        if not slug or slug in RESERVED:
            print("  skip (slug reservado/invalido): %s" % path)
            continue
        meta, body = parse_md(rd(path))
        if meta.get("draft") in (True, "true", "True"):
            print("  skip (borrador): %s" % slug)
            continue
        if programado(meta):
            print("  skip (programado para %s): %s" % (fecha_programada(meta), slug))
            continue
        if not meta.get("title"):
            print("  skip (sin titulo): %s" % slug)
            continue
        meta["slug"] = slug
        meta["_body"] = body
        arts.append(meta)
    arts.sort(key=lambda a: str(a.get("date", "")), reverse=True)
    return arts


def meta_line(a):
    return "%s · %s" % (fecha_es(a.get("date", "")), a.get("author") or "Resurgir Nacional")


def write_og_image(a):
    """Genera og/<slug>.jpg con el titulo real del articulo (si cambio)."""
    out = os.path.join(OG_DIR, a["slug"] + ".jpg")
    tmp = out + ".tmp"
    og_image.make_og_image("Formación · Artículo", a["title"], meta_line(a), tmp, fmt="JPEG")
    with open(_lp(tmp), "rb") as f:
        new = f.read()
    old = None
    if os.path.exists(out):
        with open(_lp(out), "rb") as f:
            old = f.read()
    if old == new:
        os.remove(_lp(tmp))
        return False
    os.replace(_lp(tmp), _lp(out))
    return True


def article_page(tpl, a):
    title = a["title"]
    summary = a.get("summary", "") or title
    body_html = markdown.markdown(a["_body"], extensions=["extra", "sane_lists", "smarty"])
    body_html = sanitize_html(body_html)
    src = a.get("source_url")
    source_p = ""
    # solo URLs completas: un valor suelto (p. ej. "hitlerystalin") daba un enlace roto
    if src and re.match(r"https?://", str(src).strip()):
        source_p = ('\n      <p class="muted" style="margin-top:1.5rem">Publicado tambien en '
                    '<a href="%s" target="_blank" rel="noopener">X</a>.</p>' % esc(src))
    art_url = SITE + a["slug"] + ".html"
    pre = tpl[:tpl.index("<main>")]
    post = tpl[tpl.index("</main>") + len("</main>"):]
    seo_t = seo_title(title)
    seo_d = seo_desc(summary, "Artículo de Formación · Resurgir Nacional, nacionalismo uruguayo.")
    pre = re.sub(r"<title>.*?</title>", lambda m: "<title>%s</title>" % esc(seo_t), pre, count=1, flags=re.S)
    pre = pre.replace(SITE + "cultura-nacional-uruguaya.html", art_url)          # canonical, hreflang, og:url
    pre = pre.replace('<meta property="og:type" content="website" />',
                      '<meta property="og:type" content="article" />', 1)
    pre = re.sub(r'(<meta name="description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(seo_d) + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:title" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(title) + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(seo_d) + m.group(2), pre, count=1)
    pre = re.sub(r'<meta property="og:image" content="[^"]*" />',
                 '<meta property="og:image" content="%sog/%s.jpg" />' % (SITE, a["slug"]),
                 pre, count=1)
    pre = pre.replace("<head>", "<head>\n" + GEN_MARK, 1)
    ld = {
        "@context": "https://schema.org",
        "@type": "Article",
        "headline": title,
        "description": summary,
        "image": "%sog/%s.jpg" % (SITE, a["slug"]),
        "mainEntityOfPage": art_url,
        "inLanguage": "es-UY",
        "author": {"@type": "Person", "name": str(a.get("author") or "Resurgir Nacional")},
        "publisher": {"@type": "Organization", "name": "Resurgir Nacional",
                      "logo": {"@type": "ImageObject", "url": SITE + "favicon-192.png"}},
    }
    dm = re.match(r"\d{4}-\d{2}-\d{2}", str(a.get("date", "")))
    if dm:
        ld["datePublished"] = dm.group(0)
    ld_tag = ('<script type="application/ld+json">%s</script>\n'
              % json.dumps(ld, ensure_ascii=False).replace("</", "<\\/"))
    pre = pre.replace("</head>", ld_tag + "</head>", 1)
    main_html = (
        '<main>\n'
        '  <article class="doc">\n'
        '    <section>\n'
        '      <span class="label">Formación · Artículo</span>\n'
        '      <h1>%s</h1>\n'
        '      <p class="doc-lead">%s</p>\n'
        '      <button type="button" class="share-btn" aria-label="Compartir este artículo">'
        '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.04-.47-.09-.7l7.05-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7L8.04 9.81C7.5 9.31 6.79 9 6 9c-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.16c-.05.21-.08.43-.08.65 0 1.61 1.31 2.92 2.92 2.92 1.61 0 2.92-1.31 2.92-2.92s-1.31-2.92-2.92-2.92z"/></svg>'
        'Compartir</button>\n'
        '    </section>\n'
        '    <section>\n'
        '      <div class="prose article-body">\n%s\n      </div>%s\n'
        '      <p style="margin-top:2.5rem"><a href="cultura-nacional-uruguaya.html">← Volver a Formación</a></p>\n'
        '    </section>\n'
        '  </article>\n'
        '</main>' % (esc(title), esc(meta_line(a)), body_html, source_p)
    )
    return pre + main_html + post


def list_block(arts):
    """Bloque para la portada de Formación: los HUB_LIMIT más recientes + enlace al índice."""
    if not arts:
        return ""
    rows = []
    for a in arts[:HUB_LIMIT]:
        rows.append(
            '        <a class="act" href="%s.html">\n'
            '          <h3>%s</h3>\n'
            '          <p>%s</p>\n'
            '          <span class="act__meta">%s</span>\n'
            '        </a>' % (a["slug"], esc(a["title"]), esc(a.get("summary", "")), esc(meta_line(a)))
        )
    block = '\n      <div class="acts acts--articles">\n' + "\n".join(rows) + "\n      </div>\n"
    if len(arts) > HUB_LIMIT:
        block += ('      <p class="acts__more"><a class="btn btn--rounded" href="%s">'
                  'Ver todos los artículos (%d)&nbsp;→</a></p>\n' % (INDEX_NAME, len(arts)))
    return block + "      "


def index_panel_block(arts):
    """Panel esmerilado, vista "Fecha": desplegables anidados por año y, adentro
    de cada año, por mes (igual criterio que el archivo de articulos.html).
    Solo quedan abiertos el año y el mes del artículo más reciente; el resto
    arranca cerrado para no alargar el panel."""
    if not arts:
        return ""
    active_slug = arts[0]["slug"]
    active_y, active_mo = _ym(arts[0])
    years = []
    for a in arts:
        y, mo = _ym(a)
        y = y or "s/f"
        mo = mo or "00"
        if not years or years[-1][0] != y:
            years.append((y, []))
        months = years[-1][1]
        if not months or months[-1][0] != mo:
            months.append((mo, []))
        months[-1][1].append(a)
    parts = []
    for y, months in years:
        month_parts = []
        for mo, items in months:
            label = MESES_CAP[int(mo) - 1] if mo.isdigit() and mo != "00" else "Sin fecha"
            mo_open = " open" if (y == active_y and mo == active_mo) else ""
            rows = []
            for i, a in enumerate(items, start=1):
                cls = "pub-index__row pub-index__row--active" if a["slug"] == active_slug else "pub-index__row"
                rows.append(
                    '                  <a class="%s" href="%s.html">\n'
                    '                    <span class="pub-index__num">%02d</span>\n'
                    '                    <span class="pub-index__title">%s</span>\n'
                    '                  </a>' % (cls, a["slug"], i, esc(a["title"]))
                )
            month_parts.append(
                '              <details class="pub-index__group pub-index__group--month"%s>\n'
                '                <summary class="pub-index__group-label">%s</summary>\n'
                '                <div class="pub-index__group-rows">\n'
                '%s\n'
                '                </div>\n'
                '              </details>' % (mo_open, esc(label), "\n".join(rows))
            )
        y_open = " open" if y == active_y else ""
        parts.append(
            '          <details class="pub-index__group"%s>\n'
            '            <summary class="pub-index__group-label">%s</summary>\n'
            '            <div class="pub-index__group-rows">\n'
            '%s\n'
            '            </div>\n'
            '          </details>' % (y_open, esc(y), "\n".join(month_parts))
        )
    return "\n" + "\n".join(parts) + "\n          "


def index_panel_block_tema(arts):
    """Panel esmerilado, vista agrupada por temática: un desplegable <details>
    por tema (en el orden de TEMA_ORDER), con los artículos numerados desde
    01 adentro. Queda abierto solo el tema del artículo más reciente de
    todos (que además va marcado como activo); el resto arranca cerrado
    para no alargar el panel."""
    if not arts:
        return ""
    active_slug = arts[0]["slug"]
    active_tema = arts[0].get("tema")
    groups = {}
    otros = []
    for a in arts:
        tema = a.get("tema")
        if tema in TEMA_ORDER:
            groups.setdefault(tema, []).append(a)
        else:
            otros.append(a)
    order = list(TEMA_ORDER)
    if otros:
        order.append(None)
        groups[None] = otros
        if active_tema not in TEMA_ORDER:
            active_tema = None
    parts = []
    for tema in order:
        items = groups.get(tema)
        if not items:
            continue
        open_attr = " open" if tema == active_tema else ""
        rows = []
        for i, a in enumerate(items, start=1):
            cls = "pub-index__row pub-index__row--active" if a["slug"] == active_slug else "pub-index__row"
            rows.append(
                '              <a class="%s" href="%s.html">\n'
                '                <span class="pub-index__num">%02d</span>\n'
                '                <span class="pub-index__title">%s</span>\n'
                '              </a>' % (cls, a["slug"], i, esc(a["title"]))
            )
        parts.append(
            '          <details class="pub-index__group"%s>\n'
            '            <summary class="pub-index__group-label">%s</summary>\n'
            '            <div class="pub-index__group-rows">\n'
            '%s\n'
            '            </div>\n'
            '          </details>' % (open_attr, esc(tema or "Otros"), "\n".join(rows))
        )
    return "\n" + "\n".join(parts) + "\n          "


INDEX_JS = """      <script>
        (function () {
          var box = document.querySelector('.art-search');
          var rows = [].slice.call(document.querySelectorAll('.art-row'));
          var none = document.querySelector('.art-nores');
          if (!box || !rows.length) return;
          var norm = function (s) {
            return s.toLowerCase().normalize('NFD').replace(/[\\u0300-\\u036f]/g, '');
          };
          var keys = rows.map(function (r) { return norm(r.getAttribute('data-s') || ''); });
          try {
            var qp = new URLSearchParams(location.search).get('q');
            if (qp) box.value = qp;
          } catch (e) {}
          var apply = function () {
            var q = norm(box.value.trim());
            var shown = 0;
            rows.forEach(function (r, i) {
              var hit = !q || keys[i].indexOf(q) !== -1;
              r.hidden = !hit;
              if (hit) shown += 1;
            });
            [].forEach.call(document.querySelectorAll('.art-rows'), function (g) {
              var any = [].some.call(g.querySelectorAll('.art-row'), function (r) { return !r.hidden; });
              g.hidden = !any;
              var head = g.previousElementSibling;
              if (head && head.classList.contains('art-month')) head.hidden = !any;
            });
            if (none) none.hidden = shown !== 0;
          };
          box.addEventListener('input', apply);
          apply();
          // Archivo (meses / años): si hay una búsqueda escrita, el destino puede estar
          // oculto y el clic no hacía nada. Se borra la búsqueda y se baja hasta el destino
          // por JS; si el desplazamiento suave no llega (algunos navegadores lo cortan), salta.
          [].forEach.call(document.querySelectorAll('.arc a[href^="#"]'), function (a) {
            a.addEventListener('click', function (e) {
              var t = document.getElementById(a.getAttribute('href').slice(1));
              if (!t) return;
              e.preventDefault();
              if (box.value) { box.value = ''; apply(); }
              var quieto = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
              t.scrollIntoView({ behavior: quieto ? 'instant' : 'smooth', block: 'start' });
              setTimeout(function () {
                var margen = parseFloat(getComputedStyle(t).scrollMarginTop) || 0;
                if (Math.abs(t.getBoundingClientRect().top - margen) > 6) t.scrollIntoView({ behavior: 'instant', block: 'start' });
              }, 900);
              if (history.replaceState) history.replaceState(null, '', a.getAttribute('href'));
            });
          });
        })();
      </script>"""

MESES_CAP = [m.capitalize() for m in MESES]


def _ym(a):
    """(año, mes) como strings a partir de la fecha; ('', '') si no hay."""
    m = re.match(r"(\d{4})-(\d{2})", str(a.get("date", "")))
    return (m.group(1), m.group(2)) if m else ("", "")


def index_rows(arts):
    """Filas del índice, agrupadas por mes con un <h2 id="m-AAAA-MM"> por grupo."""
    parts, cur = [], None
    for a in arts:
        y, mo = _ym(a)
        if (y, mo) != cur:
            if cur is not None:
                parts.append("        </div>")
            if y:
                label, anchor = "%s %s" % (MESES_CAP[int(mo) - 1], y), "m-%s-%s" % (y, mo)
            else:
                label, anchor = "Sin fecha", "m-sinfecha"
            parts.append('        <h2 class="art-month" id="%s">%s</h2>' % (anchor, esc(label)))
            parts.append('        <div class="art-rows">')
            cur = (y, mo)
        summary = _collapse(a.get("summary", ""))
        hay = _collapse("%s %s %s" % (a.get("title", ""), summary, a.get("author", "")))
        parts.append(
            '          <a class="art-row" href="%s.html" data-s="%s">'
            '<span class="art-row__date">%s</span>'
            '<span class="art-row__title">%s</span>'
            '<span class="art-row__sum">%s</span></a>'
            % (a["slug"], esc(hay), esc(fecha_corta(a.get("date", ""))),
               esc(a["title"]), esc(summary))
        )
    if cur is not None:
        parts.append("        </div>")
    return "\n".join(parts)


def archive_nav(arts):
    """Menú lateral estilo blog: año (desplegable) → meses con la cantidad."""
    tree = []   # [(year, [(month, count), ...]), ...] preservando orden desc
    for a in arts:
        y, mo = _ym(a)
        if not y:
            continue
        if not tree or tree[-1][0] != y:
            tree.append((y, []))
        months = tree[-1][1]
        if months and months[-1][0] == mo:
            months[-1] = (mo, months[-1][1] + 1)
        else:
            months.append((mo, 1))
    if not tree:
        return "      <nav class=\"arc\" aria-label=\"Archivo por mes\"></nav>"
    out = ['      <nav class="arc" aria-label="Archivo por mes">',
           '        <p class="arc__title">Archivo</p>']
    for i, (y, months) in enumerate(tree):
        out.append('        <details class="arc__year"%s>' % (" open" if i == 0 else ""))
        out.append('          <summary>%s</summary>' % esc(y))
        out.append('          <ul>')
        for mo, c in months:
            out.append('            <li><a href="#m-%s-%s">%s <span>(%d)</span></a></li>'
                       % (y, mo, esc(MESES[int(mo) - 1]), c))
        out.append('          </ul>')
        out.append('        </details>')
    out.append('      </nav>')
    return "\n".join(out)


def index_page(tpl, arts):
    """Índice completo: articulos.html, con buscador en vivo. Reusa el chrome de cultura-nacional-uruguaya.html."""
    pre = tpl[:tpl.index("<main>")]
    post = tpl[tpl.index("</main>") + len("</main>"):]
    desc = "Todos los artículos de formación del movimiento nacionalista uruguayo Resurgir Nacional."
    pre = re.sub(r"<title>.*?</title>", "<title>Artículos de Formación · Resurgir Nacional</title>", pre, count=1, flags=re.S)
    pre = pre.replace(SITE + "cultura-nacional-uruguaya.html", SITE + INDEX_NAME)   # canonical, hreflang, og:url
    pre = re.sub(r'(<meta name="description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(desc) + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:title" content=")[^"]*(")',
                 lambda m: m.group(1) + "Artículos de Formación — Resurgir Nacional" + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(desc) + m.group(2), pre, count=1)
    pre = pre.replace("<head>", "<head>\n" + GEN_MARK, 1)
    n = len(arts)
    lead = ("%d publicaciones. Buscá por título, resumen o autor." % n) if n \
        else "Todavía no hay artículos publicados."
    main_html = (
        '<main>\n'
        '  <article class="doc">\n'
        '    <section>\n'
        '      <span class="label">Formación</span>\n'
        '      <h1>Artículos</h1>\n'
        '      <p class="doc-lead">%s</p>\n'
        '    </section>\n'
        '    <div class="art-layout">\n'
        '      <aside class="art-side">\n'
        '%s\n'
        '      </aside>\n'
        '      <div class="art-main">\n'
        '        <input type="search" class="art-search" placeholder="Buscar…" '
        'aria-label="Buscar artículos" autocomplete="off" />\n'
        '        <p class="art-nores" hidden>No hay artículos que coincidan con la búsqueda.</p>\n'
        '        <div class="art-index">\n'
        '%s\n'
        '        </div>\n'
        '        <p style="margin-top:2.5rem"><a href="cultura-nacional-uruguaya.html">← Volver a Formación</a></p>\n'
        '      </div>\n'
        '    </div>\n'
        '%s\n'
        '  </article>\n'
        '</main>' % (esc(lead), archive_nav(arts), index_rows(arts), INDEX_JS)
    )
    return pre + main_html + post


def _rfc822(datestr):
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", str(datestr or ""))
    if not m:
        return None
    dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), 12, 0, 0, tzinfo=timezone.utc)
    return format_datetime(dt)


def write_feed(arts):
    items, newest = [], None
    for a in arts:
        url = SITE + a["slug"] + ".html"
        pub = _rfc822(a.get("date"))
        if pub and not newest:
            newest = pub
        items.append(
            "  <item>\n"
            "    <title>%s</title>\n"
            "    <link>%s</link>\n"
            '    <guid isPermaLink="true">%s</guid>\n'
            "%s"
            "    <description>%s</description>\n"
            "  </item>" % (
                xesc(a["title"]), xesc(url), xesc(url),
                ("    <pubDate>%s</pubDate>\n" % pub) if pub else "",
                xesc(a.get("summary", "") or a["title"]),
            )
        )
    feed = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom">\n'
        "<channel>\n"
        "  <title>Resurgir Nacional — Formación</title>\n"
        "  <link>%scultura-nacional-uruguaya.html</link>\n"
        '  <atom:link href="%sfeed.xml" rel="self" type="application/rss+xml" />\n'
        "  <description>Artículos de formación del movimiento Resurgir Nacional.</description>\n"
        "  <language>es-uy</language>\n"
        "%s"
        "%s"
        "</channel>\n"
        "</rss>\n" % (
            SITE, SITE,
            ("  <lastBuildDate>%s</lastBuildDate>\n" % newest) if newest else "",
            ("\n".join(items) + "\n") if items else "",
        )
    )
    if not os.path.exists(FEED) or rd(FEED) != feed:
        wr(FEED, feed)
        print("  feed.xml: %d articulos" % len(arts))


def write_sitemap(arts):
    pages = list(STATIC_PAGES)
    if len(arts) > HUB_LIMIT:
        pages.append(INDEX_NAME)
    # indice completo de la Biblioteca (lo genera render_biblioteca.py solo si hace falta)
    if os.path.exists(os.path.join(ROOT, "libros.html")):
        pages.append("libros.html")
    rows = ["  <url><loc>%s%s</loc></url>" % (SITE, p) for p in pages]
    for a in arts:
        m = re.match(r"\d{4}-\d{2}-\d{2}", str(a.get("date", "")))
        lm = "<lastmod>%s</lastmod>" % m.group(0) if m else ""
        rows.append("  <url><loc>%s%s.html</loc>%s</url>" % (SITE, a["slug"], lm))
    # libros de Biblioteca (los publica render_biblioteca.py; este script es
    # el unico dueño de sitemap.xml, asi que los lista desde el contenido)
    bdir = os.path.join(ROOT, "content", "biblioteca")
    if os.path.isdir(bdir):
        for bp in sorted(glob.glob(os.path.join(bdir, "*.yml")) + glob.glob(os.path.join(bdir, "*.yaml"))):
            try:
                b = yaml.safe_load(rd(bp)) or {}
            except Exception:
                continue
            if not isinstance(b, dict) or not b.get("title") or not (b.get("pdf") or b.get("pdf_url")):
                continue
            if b.get("draft") in (True, "true", "True") or programado(b):
                continue
            bslug = re.sub(r"[^a-z0-9-]+", "-", os.path.splitext(os.path.basename(bp))[0].lower()).strip("-")
            rows.append("  <url><loc>%s%s.html</loc></url>" % (SITE, bslug))
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
           + "\n".join(rows) + "\n</urlset>\n")
    if not os.path.exists(SITEMAP) or rd(SITEMAP) != xml:
        wr(SITEMAP, xml)
        print("  sitemap.xml: %d urls" % len(rows))


def main():
    if not os.path.isdir(CONTENT):
        os.makedirs(CONTENT, exist_ok=True)
    tpl = rd(TEMPLATE)
    if MARK_A not in tpl or MARK_B not in tpl:
        print("ERROR: faltan los marcadores ARTICLES en cultura-nacional-uruguaya.html")
        return 1
    if INDEX_MARK_A not in tpl or INDEX_MARK_B not in tpl:
        print("ERROR: faltan los marcadores PUBINDEX en cultura-nacional-uruguaya.html")
        return 1
    if INDEX_TEMA_MARK_A not in tpl or INDEX_TEMA_MARK_B not in tpl:
        print("ERROR: faltan los marcadores PUBINDEXTEMA en cultura-nacional-uruguaya.html")
        return 1
    arts = load_articles()

    # Salvaguarda: un archivo en content/formacion/ con extension distinta a
    # .md queda invisible para load_articles() sin ningun aviso (el mismo
    # tipo de bug que dejo sin publicar un libro de Biblioteca por venir en
    # .yaml en vez de .yml). Corta el build con un error visible en vez de
    # publicar en silencio de menos.
    unmatched = [f for f in os.listdir(CONTENT)
                 if not f.startswith(".") and os.path.splitext(f)[1].lower() != ".md"]
    if unmatched:
        print("ERROR: archivos en content/formacion/ con extension no reconocida (no se van a publicar):")
        for f in sorted(unmatched):
            print("  - %s" % f)
        return 1

    # write / refresh each article page
    written = set()
    for a in arts:
        out = os.path.join(ROOT, a["slug"] + ".html")
        page = article_page(tpl, a)
        if not os.path.exists(out) or rd(out) != page:
            wr(out, page)
            print("  escrito: %s.html" % a["slug"])
        if write_og_image(a):
            print("  og/%s.jpg: imagen social actualizada" % a["slug"])
        written.add(a["slug"] + ".html")

    # índice completo articulos.html — solo si hay más artículos que los de la portada
    if len(arts) > HUB_LIMIT:
        page = index_page(tpl, arts)
        if not os.path.exists(INDEX) or rd(INDEX) != page:
            wr(INDEX, page)
            print("  escrito: %s (%d articulos)" % (INDEX_NAME, len(arts)))
        written.add(INDEX_NAME)
    # si no supera el límite, sobra: lo borra la limpieza de abajo (lleva GEN_MARK)

    # remove stale generated article pages
    for path in glob.glob(os.path.join(ROOT, "*.html")):
        name = os.path.basename(path)
        if name in written:
            continue
        try:
            head = rd(path)[:2000]
        except Exception:
            continue
        if GEN_MARK in head:
            os.remove(path)
            print("  eliminado (obsoleto): %s" % name)

    # remove stale per-article OG images (og/libro-*.png son de Biblioteca, no se tocan)
    slugs = {a["slug"] for a in arts}
    if os.path.isdir(OG_DIR):
        for path in glob.glob(os.path.join(OG_DIR, "*.jpg")):
            name = os.path.basename(path)
            if name.startswith("libro-"):
                continue
            slug = os.path.splitext(name)[0]
            if slug not in slugs:
                os.remove(_lp(path))
                print("  eliminado (obsoleto): og/%s.jpg" % slug)

    # rewrite the list region inside cultura-nacional-uruguaya.html
    i = tpl.index(MARK_A) + len(MARK_A)
    j = tpl.index(MARK_B)
    new_tpl = tpl[:i] + list_block(arts) + tpl[j:]
    # rewrite the index-panel region inside cultura-nacional-uruguaya.html
    ii = new_tpl.index(INDEX_MARK_A) + len(INDEX_MARK_A)
    jj = new_tpl.index(INDEX_MARK_B)
    new_tpl = new_tpl[:ii] + index_panel_block(arts) + new_tpl[jj:]
    # rewrite the themed index-panel region inside cultura-nacional-uruguaya.html
    kk = new_tpl.index(INDEX_TEMA_MARK_A) + len(INDEX_TEMA_MARK_A)
    ll = new_tpl.index(INDEX_TEMA_MARK_B)
    new_tpl = new_tpl[:kk] + index_panel_block_tema(arts) + new_tpl[ll:]
    if new_tpl != tpl:
        wr(TEMPLATE, new_tpl)
        print("  cultura-nacional-uruguaya.html: lista actualizada (%d articulos)" % len(arts))
    else:
        print("  cultura-nacional-uruguaya.html: sin cambios (%d articulos)" % len(arts))

    write_feed(arts)
    write_sitemap(arts)
    return 0


if __name__ == "__main__":
    sys.exit(main())
