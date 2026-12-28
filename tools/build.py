#!/usr/bin/env python3
"""Build de las páginas fijas (portada, Visión, Fe, Formación).

Este script y su carpeta `src/` son el respaldo de continuidad del sitio:
antes solo existían en la máquina/sesión de quien lo mantenía; si eso se
perdía, no había forma de reconstruir ni modificar la estructura del sitio
(header, footer, SEO, chrome compartido). Ahora viven en el repositorio.

`src/index.html` es la fuente de verdad del "chrome" compartido (SVG defs,
<header>, <footer>, reglas CSS de CHROME_CSS): en cada build se copia a las
páginas de SUBPAGES, con los anchors internos reescritos a `index.html#...`
para que funcionen también desde la subpágina. Después todas las páginas se
envuelven como HTML standalone y se escriben en la raíz del repo (un nivel
arriba de esta carpeta), que es donde GitHub Pages sirve el sitio.

Uso (parado en cualquier lado, con Python 3 + `markdown` y `pyyaml` instalados
para el paso final):
    python tools/build.py
Es idempotente: correrlo sin cambios en `src/` no modifica nada.
"""
import io, re, os

TOOLS = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(TOOLS, "src")
ROOT = os.path.dirname(TOOLS)   # raíz del repo (carpeta que sirve GitHub Pages)

# Aplica primero los campos editables sin código (colección Sveltia "Páginas":
# content/pages/*.yml) sobre las fuentes en src/, antes de leerlas más abajo.
import render_pages
render_pages.main()

HOME = "https://resurgirnacionaluy.org/"
VISION_PAGE = "ideario-y-valores-rn.html"
VISION_ABS = HOME + VISION_PAGE
SUBPAGES = ["ideario-y-valores-rn.html", "catolicismo-en-uruguay.html",
            "cultura-nacional-uruguaya.html", "lecturas-para-el-uruguay.html",
            "tienda-resurgir-nacional.html", "hora-de-gracia.html"]
# per-page footer background video override (data-file, data-poster)
FOOTER_VIDEO = {"catolicismo-en-uruguay.html": ("cielo.mp4", "cielo_poster.jpg"),
                "hora-de-gracia.html": ("cielo.mp4", "cielo_poster.jpg")}
# subpagina -> pagina del menu que queda marcada como actual (aria-current)
NAV_PARENT = {"hora-de-gracia.html": "catolicismo-en-uruguay.html"}


def rd(p):
    return io.open(p, encoding="utf-8").read()


def wr(p, s):
    io.open(p, "w", encoding="utf-8", newline="\n").write(s)


def span(s, start, end):
    i = s.index(start); j = s.index(end, i) + len(end)
    return s[i:j], i, j


idx = rd(os.path.join(SRC, "index.html"))
defs, _, _ = span(idx, "<!-- Marcas de marca", "</svg>")

# CSS rules that belong to the shared chrome and must match index.html everywhere
CHROME_CSS = [r'\.footer-legal', r'\.footer-links', r'\.nav-cross']


def sync_css(page):
    for pat in CHROME_CSS:
        m = re.search(r'\n  ' + pat + r' \{[^}]*\}', idx)
        if not m:
            continue
        rule = m.group(0)
        if re.search(r'\n  ' + pat + r' \{[^}]*\}', page):
            page = re.sub(r'\n  ' + pat + r' \{[^}]*\}', lambda _m: rule, page, count=1)
        else:  # rule missing on this page -> add it before </style>
            page = page.replace("\n</style>", rule + "\n</style>", 1)
    return page


chrome = {tag: span(idx, tag, end)[0]
          for tag, end in (('<header class="site-header">', '</header>'),
                            ('<footer class="site-footer">', '</footer>'))}


def for_subpage(block, current):
    # la cuenta atras de la Hora de Gracia es solo de la portada
    b = re.sub(r'[ \t]*<!--HDG-BANNER-->.*?<!--/HDG-BANNER-->\n?', '', block, flags=re.S)
    b = b.replace('<a class="brand" href="#top">', '<a class="brand" href="index.html">')
    b = re.sub(r'(<a\b[^>]*\bhref=")#', r'\1index.html#', b)          # anchor links only
    b = b.replace(VISION_ABS, VISION_PAGE)
    b = re.sub(r'(<a\b(?![^>]*aria-current)[^>]*\bhref="' + re.escape(current) + r'")',
               r'\1 aria-current="page"', b)                          # mark current page
    return b


built = {}
for name in SUBPAGES:
    path = os.path.join(SRC, name)
    if not os.path.exists(path):
        continue
    page = rd(path); before = page
    if "<!--DEFS-->" in page:
        page = page.replace("<!--DEFS-->", defs, 1)
    elif "<!-- Marcas de marca" in page:
        old, i, j = span(page, "<!-- Marcas de marca", "</svg>")
        if old != defs:
            page = page[:i] + defs + page[j:]
    for tag, block in chrome.items():
        end = '</header>' if 'header' in tag else '</footer>'
        want = for_subpage(block, NAV_PARENT.get(name, name))
        if tag in page:
            old, i, j = span(page, tag, end)
            if old != want:
                page = page[:i] + want + page[j:]
    fv = FOOTER_VIDEO.get(name)
    if fv:
        page = page.replace('data-file="footer.mp4"', 'data-file="%s"' % fv[0])
        page = page.replace('data-poster="footer_poster.jpg"', 'data-poster="%s"' % fv[1])
    page = sync_css(page)
    if page != before:
        wr(path, page)
    built[name] = page

# --- emit standalone pages for GitHub Pages ---
# Content-Security-Policy por <meta> (GitHub Pages no deja poner cabeceras HTTP).
# Las paginas llevan scripts y estilos en linea, asi que script-src conserva
# 'unsafe-inline'; lo que la politica garantiza es que no se pueda cargar JS,
# frames, formularios ni conexiones hacia dominios que el sitio no usa.
# Todas las paginas generadas (articulos, biblioteca, tienda, lecturas) copian
# este <head> de su plantilla, asi que la politica se hereda al regenerarlas.
CSP = {
    "default-src": "'self'",
    "base-uri": "'self'",
    "object-src": "'none'",
    "form-action": "'self' https://assets.mailerlite.com",
    "script-src": "'self' 'unsafe-inline'",
    "style-src": "'self' 'unsafe-inline' https://fonts.googleapis.com",
    "font-src": "'self' https://fonts.gstatic.com",
    "img-src": "'self' data: https://rn-archivos.avvedit.workers.dev",  # imagenes en Cloudflare R2
    "media-src": "'self'",
    "connect-src": "'self'",
    "frame-src": "https://www.youtube-nocookie.com https://assets.mailerlite.com",
}
# La tienda carga el SDK de PayPal y habla con el Worker de workers/tienda-api/
# (dominio *.workers.dev hasta que tenga uno propio).
CSP_EXTRA = {
    "tienda-resurgir-nacional.html": {
        "script-src": "https://www.paypal.com",
        "connect-src": "https://www.paypal.com https://*.paypal.com https://*.workers.dev",
        "frame-src": "https://www.paypal.com https://*.paypal.com",
        "img-src": "https://*.paypal.com https://*.paypalobjects.com",
    },
}


def csp_meta(name):
    pol = dict(CSP)
    for k, v in CSP_EXTRA.get(name, {}).items():
        pol[k] = pol[k] + " " + v
    return ('<meta http-equiv="Content-Security-Policy" content="%s" />\n'
            % "; ".join("%s %s" % kv for kv in pol.items()))


HEAD = ('<!doctype html>\n<html lang="es">\n<head>\n'
        '<meta charset="utf-8" />\n'
        '@@CSP@@'
        '<meta name="viewport" content="width=device-width, initial-scale=1" />\n'
        '<meta name="theme-color" content="#14315C" />\n'
        '<link rel="icon" href="favicon.ico" sizes="any" />\n'
        '<link rel="icon" href="favicon-32.png" sizes="32x32" type="image/png" />\n'
        '<link rel="icon" href="favicon-192.png" sizes="192x192" type="image/png" />\n'
        '<link rel="apple-touch-icon" href="apple-touch-icon.png" />\n'
        '<style>*{box-sizing:border-box}img{max-width:100%;height:auto}[hidden]{display:none!important}</style>\n')


def to_repo(src, name="index.html"):
    s = src
    s = s.replace(VISION_ABS, VISION_PAGE)
    s = s.replace(HOME + "#", "index.html#")
    s = s.replace('href="' + HOME + '"', 'href="index.html"')
    s = s.replace(HOME, "index.html")
    s = s.replace("@@SITE@@", HOME)   # expand SEO absolute-URL token (canonical, og:*)
    s = re.sub(r'poster="data:image/[^"]+"\s+data-poster="([^"]+)"', r'poster="\1"', s)
    s = re.sub(r'src="data:video/mp4;base64,[^"]+"\s+type="video/mp4"\s+data-file="([^"]+)"',
               r'src="\1" type="video/mp4"', s)
    hb = s.index("</style>") + len("</style>")
    return HEAD.replace("@@CSP@@", csp_meta(name)) + s[:hb] + '\n</head>\n<body style="margin:0">\n' + s[hb:] + "\n</body>\n</html>\n"


wr(os.path.join(ROOT, "index.html"), to_repo(idx))
for name, page in built.items():
    wr(os.path.join(ROOT, name), to_repo(page, name))
print("built:", ", ".join(["index.html"] + list(built)))

# render Formacion articles (content/formacion/*.md -> <slug>.html + article list)
import subprocess, sys
_failed = []


def _run(script):
    r = subprocess.run([sys.executable, os.path.join(ROOT, "scripts", script)], cwd=ROOT)
    if r.returncode:
        print("WARNING: %s salio con codigo %s" % (script, r.returncode))
        _failed.append(script)


_run("render_articles.py")

# render Biblioteca (content/biblioteca/*.yml -> <slug>.html + grilla de libros)
_run("render_biblioteca.py")

# render Tienda (content/tienda/*.yml -> <slug>.html + grilla de productos)
_run("render_tienda.py")

# Financiamiento (content/pages/financiamiento.yml -> financiamiento.html, con el chrome de Ideario)
_run("render_financiamiento.py")

# Lecturas de la Misa del dia (content/lecturas/*.yml -> lecturas.json, que lee la pagina Fe)
_run("render_lecturas.py")
_run("render_calendario.py")

# redirecciones de URLs viejas (content/redirects.yml) -- corre al final, para
# que las paginas viejas que Formacion/Biblioteca ya borraron por renombre
# queden libres antes de ocuparlas con la redireccion.
_run("render_redirects.py")

# CMS reducido para articulistas (admin/config-redactores.yml)
_run("make_admin_redactores.py")

if _failed:
    # Un codigo de salida != 0 hace que el step de GitHub Actions quede en
    # rojo (el resto del sitio ya se publico bien: cada _run() de arriba
    # corrio igual). Con eso, GitHub avisa por correo a quien disparo el
    # run -- es el aviso "con claridad" que no da el editor cuando, por
    # ejemplo, una subida de PDF se corta a mitad de camino (ver el porque
    # en scripts/render_biblioteca.py, load_books()).
    print("ERROR: build.py termino con fallas en:", ", ".join(_failed))
    sys.exit(1)
