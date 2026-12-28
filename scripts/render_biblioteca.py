#!/usr/bin/env python3
"""Render Biblioteca (libros en PDF de dominio publico).

Lee content/biblioteca/*.yml (subidos por el CMS o a mano), genera una pagina
standalone <slug>.html por libro (reusa el chrome de lecturas-para-el-uruguay.html, igual
que hace render_articles.py con Formacion) y reescribe la grilla de libros
entre los marcadores <!-- BOOKS:START --> / <!-- BOOKS:END --> dentro de
lecturas-para-el-uruguay.html.

Correr desde la raiz del repo:  python scripts/render_biblioteca.py
Pure stdlib + `yaml` + og_image.py (Pillow) para la portada social.
"""
import io, os, re, sys, glob, json, urllib.parse

import yaml

import og_image
from programar import programado, fecha_programada, ahora_uy

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTENT = os.path.join(ROOT, "content", "biblioteca")
TEMPLATE = os.path.join(ROOT, "lecturas-para-el-uruguay.html")
OG_DIR = os.path.join(ROOT, "og")
SITE = "https://resurgirnacionaluy.org/"
INDEX_NAME = "libros.html"
INDEX = os.path.join(ROOT, INDEX_NAME)
HUB_LIMIT = 6   # libros que se muestran en la portada de Biblioteca antes de "Ver todos"
MARK_A = "<!-- BOOKS:START -->"
MARK_B = "<!-- BOOKS:END -->"
INDEX_MARK_A = "<!-- BOOKINDEX:START -->"
INDEX_MARK_B = "<!-- BOOKINDEX:END -->"
INDEX_TEMA_MARK_A = "<!-- BOOKINDEXTEMA:START -->"
INDEX_TEMA_MARK_B = "<!-- BOOKINDEXTEMA:END -->"
TEMA_ORDER = [
    "Teoría política",
    "Historia nacional",
    "Fe católica",
    "Cultura y sociedad",
    "Economía social",
]
GEN_MARK = "<!-- generated:biblioteca-book -->"
RESERVED = {"index", "vision", "formacion", "sagradocorazondejesus", "biblioteca",
            "admin", "404", "readme", "articulos", "libros",
            "ideario-y-valores-rn", "catolicismo-en-uruguay", "cultura-nacional-uruguaya",
            "lecturas-para-el-uruguay", "tienda-resurgir-nacional", "financiamiento", "hora-de-gracia"}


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
    import html
    return html.escape(str(s), quote=True)


def _collapse(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def load_books():
    books = []
    missing_pdf = []
    # Sveltia CMS guarda los archivos de esta coleccion con extension ".yaml"
    # (4 letras) aunque el resto del repo use ".yml"; hay que leer ambas.
    paths = glob.glob(os.path.join(CONTENT, "*.yml")) + glob.glob(os.path.join(CONTENT, "*.yaml"))
    for path in sorted(paths):
        slug = os.path.splitext(os.path.basename(path))[0].lower()
        slug = re.sub(r"[^a-z0-9-]+", "-", slug).strip("-")
        if not slug or slug in RESERVED:
            print("  skip (slug reservado/invalido): %s" % path)
            continue
        b = yaml.safe_load(rd(path)) or {}
        if not isinstance(b, dict):
            continue
        # El editor tiene dos campos: "pdf" (archivo subido) y "pdf_url" (enlace pegado).
        # Si hay archivo subido manda ese; si no, el enlace.
        if not str(b.get("pdf") or "").strip() and str(b.get("pdf_url") or "").strip():
            b["pdf"] = str(b["pdf_url"]).strip()
        if b.get("draft") in (True, "true", "True"):
            print("  skip (borrador): %s" % slug)
            continue
        if programado(b):
            print("  skip (programado para %s): %s" % (fecha_programada(b), slug))
            continue
        if not b.get("title") or not b.get("pdf"):
            print("  skip (falta titulo o pdf): %s" % slug)
            continue
        # El campo "pdf" es un widget "file" del CMS: normalmente una ruta
        # dentro de /media/biblioteca/ (el archivo subido), pero tambien se
        # puede pegar ahi un enlace externo (p. ej. a archive.org) en vez de
        # subir el PDF -- varios libros ya lo usan asi. Solo se verifica que
        # el archivo exista cuando la ruta es local (empieza con "/"); un
        # enlace http(s) externo no se puede ni conviene comprobar aca.
        pdf_field = str(b["pdf"]).strip()
        if pdf_field.startswith("/"):
            pdf_path = os.path.join(ROOT, pdf_field.lstrip("/"))
            if not os.path.isfile(_lp(pdf_path)):
                # La subida del archivo en el editor se guarda como ruta de
                # texto apenas se elige el archivo, ANTES de confirmar que
                # termino de subirse a GitHub. Si esa subida se corta
                # (conexion lenta, archivo grande, el editor cerrado a mitad
                # de camino), el libro se guarda igual con una ruta que
                # apunta a un PDF que nunca llego al repo -- sin ningun aviso
                # en el editor (paso con "doctrina-social-iglesia", sep.
                # 2026). Por eso no se publica el libro (como si fuera
                # borrador) hasta que el archivo de verdad este en el repo;
                # el ERROR de abajo corta el build para que no pase
                # desapercibido.
                print("ERROR: libro \"%s\" (%s) NO se publica: falta el archivo PDF" % (b.get("title"), slug))
                print("       %s" % pdf_field)
                print("       (la subida del archivo en el editor no llego a terminar -- volver a subirlo)")
                missing_pdf.append(slug)
                continue
        b["slug"] = slug
        books.append(b)
    books.sort(key=lambda b: (str(b.get("year", "")), b.get("title", "")), reverse=True)
    return books, missing_pdf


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


def meta_line(b):
    return "%s · %s" % (b.get("author") or "Resurgir Nacional", b.get("year") or "s/f")


ARCHIVOS_R2 = "https://rn-archivos.avvedit.workers.dev/"


def pdf_size_mb(b):
    # PDFs pasados a Cloudflare R2 (scripts/archivos_r2.py): el tamaño queda anotado
    # en datos/archivos-r2.json porque el archivo ya no está en el repo.
    if str(b["pdf"]).startswith(ARCHIVOS_R2):
        try:
            with open(os.path.join(ROOT, "datos", "archivos-r2.json"), encoding="utf-8") as f:
                n = json.load(f).get(urllib.parse.unquote(b["pdf"][len(ARCHIVOS_R2):]))
        except (OSError, ValueError):
            n = None
        return "%.1f" % (n / (1024 * 1024)) if n else None
    path = os.path.join(ROOT, b["pdf"].lstrip("/"))
    try:
        return "%.1f" % (os.path.getsize(_lp(path)) / (1024 * 1024))
    except OSError:
        return None


def og_name(slug):
    # prefijo "libro-" para no compartir namespace con og/<slug>.jpg de Formacion
    # (ambos scripts escriben en el mismo directorio og/, en limpiezas separadas)
    return "libro-" + slug + ".jpg"


def write_og_image(b):
    """Genera og/libro-<slug>.jpg con el titulo real del libro (si cambio)."""
    out = os.path.join(OG_DIR, og_name(b["slug"]))
    tmp = out + ".tmp"
    og_image.make_og_image("Biblioteca · Libro", b["title"], meta_line(b), tmp,
                            background=og_image.BACKGROUND_BIBLIOTECA, fmt="JPEG")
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


def book_page(tpl, b):
    title = b["title"]
    summary = b.get("summary", "") or title
    size_mb = pdf_size_mb(b)
    size_txt = " (%s MB)" % size_mb if size_mb else ""
    pages = b.get("pages")
    lead = meta_line(b) + (" · %s páginas" % pages if pages else "")
    book_url = SITE + b["slug"] + ".html"
    pre = tpl[:tpl.index("<main>")]
    post = tpl[tpl.index("</main>") + len("</main>"):]
    seo_t = seo_title(title)
    seo_d = seo_desc(summary, "Libro en PDF de la Biblioteca de Resurgir Nacional.")
    pre = re.sub(r"<title>.*?</title>", lambda m: "<title>%s</title>" % esc(seo_t), pre, count=1, flags=re.S)
    pre = pre.replace(SITE + "lecturas-para-el-uruguay.html", book_url)          # canonical, hreflang, og:url
    pre = re.sub(r'(<meta name="description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(seo_d) + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:title" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(title) + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(seo_d) + m.group(2), pre, count=1)
    pre = re.sub(r'<meta property="og:image" content="[^"]*" />',
                 '<meta property="og:image" content="%sog/%s" />' % (SITE, og_name(b["slug"])),
                 pre, count=1)
    pre = pre.replace("<head>", "<head>\n" + GEN_MARK, 1)
    ld = {
        "@context": "https://schema.org",
        "@type": "Book",
        "name": title,
        "description": summary,
        "url": book_url,
        "image": "%sog/%s" % (SITE, og_name(b["slug"])),
        "inLanguage": "es",
        "author": {"@type": "Person", "name": str(b.get("author") or "Varios autores")},
    }
    if b.get("year"):
        ld["datePublished"] = str(b["year"])
    if pages:
        ld["numberOfPages"] = pages
    ld_tag = ('<script type="application/ld+json">%s</script>\n'
              % json.dumps(ld, ensure_ascii=False).replace("</", "<\\/"))
    pre = pre.replace("</head>", ld_tag + "</head>", 1)
    main_html = (
        '<main>\n'
        '  <article class="doc">\n'
        '    <section>\n'
        '      <span class="label">Biblioteca · Libro</span>\n'
        '      <h1>%s</h1>\n'
        '      <p class="doc-lead">%s</p>\n'
        '      <button type="button" class="share-btn" aria-label="Compartir este libro">'
        '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M18 16.08c-.76 0-1.44.3-1.96.77L8.91 12.7c.05-.23.09-.46.09-.7s-.04-.47-.09-.7l7.05-4.11c.54.5 1.25.81 2.04.81 1.66 0 3-1.34 3-3s-1.34-3-3-3-3 1.34-3 3c0 .24.04.47.09.7L8.04 9.81C7.5 9.31 6.79 9 6 9c-1.66 0-3 1.34-3 3s1.34 3 3 3c.79 0 1.5-.31 2.04-.81l7.12 4.16c-.05.21-.08.43-.08.65 0 1.61 1.31 2.92 2.92 2.92 1.61 0 2.92-1.31 2.92-2.92s-1.31-2.92-2.92-2.92z"/></svg>'
        'Compartir</button>\n'
        '    </section>\n'
        '    <section>\n'
        '      <div class="prose"><p>%s</p></div>\n'
        '      <p style="margin-top:1.6rem"><a class="btn btn--rounded" href="%s" target="_blank" '
        'rel="noopener">Descargar PDF%s →</a></p>\n'
        '      <p style="margin-top:2.5rem"><a href="lecturas-para-el-uruguay.html">← Volver a Biblioteca</a></p>\n'
        '    </section>\n'
        '  </article>\n'
        '</main>' % (esc(title), esc(lead), esc(summary), esc(b["pdf"]), esc(size_txt))
    )
    return pre + main_html + post


def cards_block(books):
    """Bloque para la portada de Biblioteca: los HUB_LIMIT más recientes + enlace al índice
    completo (mismo criterio que list_block() en render_articles.py para Formación)."""
    if not books:
        return ""
    rows = []
    for b in books[:HUB_LIMIT]:
        search_text = "%s %s" % (b["title"], b.get("author") or "")
        rows.append(
            '        <a class="act" href="%s.html" data-s="%s">\n'
            '          <h3>%s</h3>\n'
            '          <p>%s</p>\n'
            '          <span class="act__meta">%s</span>\n'
            '        </a>' % (b["slug"], esc(search_text), esc(b["title"]), esc(b.get("summary", "")), esc(meta_line(b)))
        )
    block = '\n      <div class="acts acts--articles">\n' + "\n".join(rows) + "\n      </div>\n"
    if len(books) > HUB_LIMIT:
        block += ('      <p class="acts__more"><a class="btn btn--rounded" href="%s">'
                  'Ver todos los libros (%d)&nbsp;→</a></p>\n' % (INDEX_NAME, len(books)))
    return block + "      "


def index_panel_block(books):
    """Panel esmerilado, vista "Fecha": un desplegable por año de edición del
    libro (no hay mes: los libros solo tienen año). Solo el año del libro
    mas reciente queda abierto; el resto arranca cerrado."""
    if not books:
        return ""
    active_slug = books[0]["slug"]
    active_year = str(books[0].get("year") or "") or "s/f"
    years = []
    for b in books:
        y = str(b.get("year") or "") or "s/f"
        if not years or years[-1][0] != y:
            years.append((y, []))
        years[-1][1].append(b)
    parts = []
    for y, items in years:
        open_attr = " open" if y == active_year else ""
        rows = []
        for i, b in enumerate(items, start=1):
            cls = "pub-index__row pub-index__row--active" if b["slug"] == active_slug else "pub-index__row"
            rows.append(
                '              <a class="%s" href="%s.html">\n'
                '                <span class="pub-index__num">%02d</span>\n'
                '                <span class="pub-index__title">%s</span>\n'
                '              </a>' % (cls, b["slug"], i, esc(b["title"]))
            )
        parts.append(
            '          <details class="pub-index__group"%s>\n'
            '            <summary class="pub-index__group-label">%s</summary>\n'
            '            <div class="pub-index__group-rows">\n'
            '%s\n'
            '            </div>\n'
            '          </details>' % (open_attr, esc(y), "\n".join(rows))
        )
    return "\n" + "\n".join(parts) + "\n          "


def index_panel_block_tema(books):
    """Panel esmerilado, vista agrupada por temática: un desplegable <details>
    por tema (en el orden de TEMA_ORDER), con los libros numerados desde 01
    adentro. Queda abierto solo el tema del libro más reciente de todos (que
    además va marcado como activo); el resto arranca cerrado para no
    alargar el panel."""
    if not books:
        return ""
    active_slug = books[0]["slug"]
    active_tema = books[0].get("tema")
    groups = {}
    otros = []
    for b in books:
        tema = b.get("tema")
        if tema in TEMA_ORDER:
            groups.setdefault(tema, []).append(b)
        else:
            otros.append(b)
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
        for i, b in enumerate(items, start=1):
            cls = "pub-index__row pub-index__row--active" if b["slug"] == active_slug else "pub-index__row"
            rows.append(
                '              <a class="%s" href="%s.html">\n'
                '                <span class="pub-index__num">%02d</span>\n'
                '                <span class="pub-index__title">%s</span>\n'
                '              </a>' % (cls, b["slug"], i, esc(b["title"]))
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


def index_rows(books):
    """Filas del índice completo, agrupadas por año con un <h2 id="y-AAAA"> por grupo
    (los libros solo tienen año, no mes/día como los artículos)."""
    parts, cur = [], None
    for b in books:
        y = str(b.get("year") or "") or None
        if y != cur:
            if cur is not None:
                parts.append("        </div>")
            label, anchor = (y, "y-%s" % y) if y else ("Sin fecha", "y-sinfecha")
            parts.append('        <h2 class="art-month" id="%s">%s</h2>' % (anchor, esc(label)))
            parts.append('        <div class="art-rows">')
            cur = y
        summary = _collapse(b.get("summary", ""))
        hay = _collapse("%s %s %s" % (b.get("title", ""), summary, b.get("author", "")))
        parts.append(
            '          <a class="art-row" href="%s.html" data-s="%s">'
            '<span class="art-row__date">%s</span>'
            '<span class="art-row__title">%s</span>'
            '<span class="art-row__sum">%s</span></a>'
            % (b["slug"], esc(hay), esc(y or "s/f"), esc(b["title"]), esc(summary))
        )
    if cur is not None:
        parts.append("        </div>")
    return "\n".join(parts)


def archive_nav(books):
    """Menú lateral estilo blog: lista plana de años con la cantidad de libros de
    cada uno (sin desplegable anidado por mes, a diferencia del de artículos,
    porque los libros no tienen mes de publicación)."""
    years = []
    for b in books:
        y = str(b.get("year") or "") or None
        if not y:
            continue
        if not years or years[-1][0] != y:
            years.append([y, 0])
        years[-1][1] += 1
    if not years:
        return "      <nav class=\"arc\" aria-label=\"Archivo por año\"></nav>"
    out = ['      <nav class="arc" aria-label="Archivo por año">',
           '        <p class="arc__title">Archivo</p>',
           '        <ul class="arc__years">']
    for y, c in years:
        out.append('          <li><a href="#y-%s">%s <span>(%d)</span></a></li>' % (y, esc(y), c))
    out.append('        </ul>')
    out.append('      </nav>')
    return "\n".join(out)


def index_page(tpl, books):
    """Índice completo: libros.html, con buscador en vivo. Reusa el chrome de
    lecturas-para-el-uruguay.html (mismo patrón que articulos.html para Formación)."""
    pre = tpl[:tpl.index("<main>")]
    post = tpl[tpl.index("</main>") + len("</main>"):]
    desc = "Todos los libros de la Biblioteca de Resurgir Nacional: textos de dominio público en PDF."
    pre = re.sub(r"<title>.*?</title>", "<title>Libros de la Biblioteca · Resurgir Nacional</title>", pre, count=1, flags=re.S)
    pre = pre.replace(SITE + "lecturas-para-el-uruguay.html", SITE + INDEX_NAME)   # canonical, hreflang, og:url
    pre = re.sub(r'(<meta name="description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(desc) + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:title" content=")[^"]*(")',
                 lambda m: m.group(1) + "Libros de la Biblioteca — Resurgir Nacional" + m.group(2), pre, count=1)
    pre = re.sub(r'(<meta property="og:description" content=")[^"]*(")',
                 lambda m: m.group(1) + esc(desc) + m.group(2), pre, count=1)
    pre = pre.replace("<head>", "<head>\n" + GEN_MARK, 1)
    n = len(books)
    lead = ("%d libros. Buscá por título o autor." % n) if n \
        else "Todavía no hay libros publicados."
    main_html = (
        '<main>\n'
        '  <article class="doc">\n'
        '    <section>\n'
        '      <span class="label">Biblioteca</span>\n'
        '      <h1>Libros</h1>\n'
        '      <p class="doc-lead">%s</p>\n'
        '    </section>\n'
        '    <div class="art-layout">\n'
        '      <aside class="art-side">\n'
        '%s\n'
        '      </aside>\n'
        '      <div class="art-main">\n'
        '        <input type="search" class="art-search" placeholder="Buscar…" '
        'aria-label="Buscar libros" autocomplete="off" />\n'
        '        <p class="art-nores" hidden>No hay libros que coincidan con la búsqueda.</p>\n'
        '        <div class="art-index">\n'
        '%s\n'
        '        </div>\n'
        '        <p style="margin-top:2.5rem"><a href="lecturas-para-el-uruguay.html">← Volver a Biblioteca</a></p>\n'
        '      </div>\n'
        '    </div>\n'
        '%s\n'
        '  </article>\n'
        '</main>' % (esc(lead), archive_nav(books), index_rows(books), INDEX_JS)
    )
    return pre + main_html + post


def write_libros_json(books):
    """libros.json: lista de libros publicados que lee el aviso de novedades de la página Fe.
    `added` es el día (hora de Montevideo) en que el libro apareció por primera vez en la web;
    se conserva de una corrida a otra leyendo el libros.json anterior. Los libros que ya
    estaban cuando se creó el archivo quedan con `added: null` (más antiguos que cualquier novedad)."""
    path = os.path.join(ROOT, "libros.json")
    previo = {}
    existia = os.path.exists(path)
    if existia:
        try:
            for it in json.loads(rd(path)):
                previo[it["slug"]] = it.get("added")
        except Exception:
            previo = {}
    hoy = ahora_uy().strftime("%Y-%m-%d")
    out = []
    for b in books:
        slug = b["slug"]
        if slug in previo:
            added = previo[slug]
        else:
            added = hoy if existia else None
        out.append({"slug": slug, "title": str(b.get("title") or "").strip(),
                    "author": str(b.get("author") or "").strip(), "year": str(b.get("year") or "").strip(),
                    "tema": str(b.get("tema") or "").strip(), "added": added})
    txt = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    if not existia or rd(path) != txt:
        wr(path, txt)
        print("  libros.json actualizado (%d libros)" % len(out))


def main():
    if not os.path.isdir(CONTENT):
        os.makedirs(CONTENT, exist_ok=True)
    if not os.path.exists(TEMPLATE):
        print("ERROR: falta lecturas-para-el-uruguay.html (correr tools/build.py primero)")
        return 1
    tpl = rd(TEMPLATE)
    if MARK_A not in tpl or MARK_B not in tpl:
        print("ERROR: faltan los marcadores BOOKS en lecturas-para-el-uruguay.html")
        return 1
    if INDEX_MARK_A not in tpl or INDEX_MARK_B not in tpl:
        print("ERROR: faltan los marcadores BOOKINDEX en lecturas-para-el-uruguay.html")
        return 1
    if INDEX_TEMA_MARK_A not in tpl or INDEX_TEMA_MARK_B not in tpl:
        print("ERROR: faltan los marcadores BOOKINDEXTEMA en lecturas-para-el-uruguay.html")
        return 1
    books, missing_pdf = load_books()

    # Salvaguarda: cualquier archivo en content/biblioteca/ que no sea .yml/.yaml
    # (p. ej. si el CMS algun dia usa otra extension) queda invisible para
    # load_books() sin ningun aviso -- exactamente el bug de "santa-biblia-
    # uruguay.yaml" (PR #20/#21, mergeado pero nunca publicado porque el
    # script solo miraba *.yml). En vez de fallar en silencio, esto corta el
    # build con un error bien visible en el log de GitHub Actions.
    known_ext = {".yml", ".yaml"}
    unmatched = [f for f in os.listdir(CONTENT)
                 if not f.startswith(".") and os.path.splitext(f)[1].lower() not in known_ext]
    if unmatched:
        print("ERROR: archivos en content/biblioteca/ con extension no reconocida (no se van a publicar):")
        for f in sorted(unmatched):
            print("  - %s" % f)
        return 1

    written = set()
    for b in books:
        out = os.path.join(ROOT, b["slug"] + ".html")
        page = book_page(tpl, b)
        if not os.path.exists(out) or rd(out) != page:
            wr(out, page)
            print("  escrito: %s.html" % b["slug"])
        if write_og_image(b):
            print("  og/%s: imagen social actualizada" % og_name(b["slug"]))
        written.add(b["slug"] + ".html")

    write_libros_json(books)

    # índice completo libros.html — solo si hay más libros que los de la portada
    if len(books) > HUB_LIMIT:
        page = index_page(tpl, books)
        if not os.path.exists(INDEX) or rd(INDEX) != page:
            wr(INDEX, page)
            print("  escrito: %s (%d libros)" % (INDEX_NAME, len(books)))
        written.add(INDEX_NAME)
    # si no supera el límite, sobra: lo borra la limpieza de abajo (lleva GEN_MARK)

    # remove stale generated book pages
    for path in glob.glob(os.path.join(ROOT, "*.html")):
        name = os.path.basename(path)
        if name in written:
            continue
        try:
            head = rd(path)[:2000]
        except Exception:
            continue
        if GEN_MARK in head:
            os.remove(_lp(path))
            print("  eliminado (obsoleto): %s" % name)

    # remove stale per-book OG images (solo las propias: prefijo "libro-")
    slugs = {b["slug"] for b in books}
    if os.path.isdir(OG_DIR):
        for path in glob.glob(os.path.join(OG_DIR, "libro-*.jpg")):
            slug = os.path.basename(path)[len("libro-"):-len(".jpg")]
            if slug not in slugs:
                os.remove(_lp(path))
                print("  eliminado (obsoleto): og/%s" % os.path.basename(path))

    i = tpl.index(MARK_A) + len(MARK_A)
    j = tpl.index(MARK_B)
    new_tpl = tpl[:i] + cards_block(books) + tpl[j:]
    ii = new_tpl.index(INDEX_MARK_A) + len(INDEX_MARK_A)
    jj = new_tpl.index(INDEX_MARK_B)
    new_tpl = new_tpl[:ii] + index_panel_block(books) + new_tpl[jj:]
    kk = new_tpl.index(INDEX_TEMA_MARK_A) + len(INDEX_TEMA_MARK_A)
    ll = new_tpl.index(INDEX_TEMA_MARK_B)
    new_tpl = new_tpl[:kk] + index_panel_block_tema(books) + new_tpl[ll:]
    if new_tpl != tpl:
        wr(TEMPLATE, new_tpl)
        print("  lecturas-para-el-uruguay.html: grilla actualizada (%d libros)" % len(books))
    else:
        print("  lecturas-para-el-uruguay.html: sin cambios (%d libros)" % len(books))

    if missing_pdf:
        # El resto del sitio ya se publico bien (arriba); esto solo corta el
        # build.py que llama a este script para que la Action termine en rojo
        # y GitHub avise por correo -- ver detalle del porque en load_books().
        print("ERROR: %d libro(s) sin publicar por falta de PDF: %s"
              % (len(missing_pdf), ", ".join(missing_pdf)))
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
