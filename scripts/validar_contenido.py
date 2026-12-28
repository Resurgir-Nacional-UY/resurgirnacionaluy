#!/usr/bin/env python3
"""Validación de artículos (content/formacion) y libros (content/biblioteca).

Pensado para correr antes de publicar (en cada Pull Request) y a mano:

    python scripts/validar_contenido.py                  # todo el contenido
    python scripts/validar_contenido.py --changed main   # solo lo que cambió vs. main
    python scripts/validar_contenido.py archivo1 archivo2 ...

Qué comprueba
  Artículos: título, fecha real (AAAA-MM-DD), slug válido (minúsculas, números y
  guiones), igual al nombre del archivo, no reservado y no repetido; autor, tema y
  resumen; texto no vacío; imágenes y enlaces a /media/ que existan de verdad en el
  repositorio; "publicar el día y la hora" bien escrito.
  Libros: lo mismo, más el PDF: que el archivo exista de verdad en el repo (la
  subida del editor a veces se corta y deja la ruta sin archivo), que sea un PDF
  y que el año y las páginas tengan sentido.

Salida: una línea por problema (ERROR bloquea la publicación automática; AVISO
no). Código de salida 1 si hay algún ERROR. Con --markdown RUTA escribe además un
resumen en Markdown (el comentario que se deja en el Pull Request).

Usa la raíz del directorio actual (o --root): así el workflow puede ejecutar este
script desde `main` sobre la copia del Pull Request sin fiarse de su código.
"""
import argparse
import datetime
import glob
import json
import os
import re
import subprocess
import sys
import urllib.parse

import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from programar import momento_programado, ahora_uy  # noqa: E402

SLUG_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
GEN_MARKS = ("<!-- generated:formacion-article -->", "<!-- generated:biblioteca-book -->")
# Nombres que el sitio usa para algo propio (páginas, carpetas, archivos de sistema).
RESERVED = {"index", "vision", "formacion", "sagradocorazondejesus", "biblioteca", "admin",
            "404", "readme", "articulos", "libros", "redactores", "media", "content", "scripts",
            "tools", "og", "workers", "sitemap", "feed", "robots", "cname", "favicon",
            "ideario-y-valores-rn", "catolicismo-en-uruguay", "cultura-nacional-uruguaya",
            "lecturas-para-el-uruguay", "tienda-resurgir-nacional", "financiamiento",
            "hora-de-gracia", "lecturas", "calendario"}
LOCAL_SKIP = re.compile(r"^(https?:|mailto:|tel:|data:|#|//)", re.I)
IMG_MD = re.compile(r"!\[[^\]]*\]\(\s*<?([^)\s>]+)")
IMG_HTML = re.compile(r"<img\b[^>]*?\bsrc\s*=\s*[\"']([^\"']+)[\"']", re.I)
LINK_MD = re.compile(r"(?<!!)\[[^\]]*\]\(\s*<?([^)\s>]+)")
LINK_HTML = re.compile(r"<a\b[^>]*?\bhref\s*=\s*[\"']([^\"']+)[\"']", re.I)
PDF_MAX_MB = 95  # GitHub rechaza archivos de más de 100 MB


class Informe:
    def __init__(self):
        self.items = []  # (nivel, archivo, texto)

    def error(self, archivo, texto):
        self.items.append(("ERROR", archivo, texto))

    def aviso(self, archivo, texto):
        self.items.append(("AVISO", archivo, texto))

    @property
    def errores(self):
        return [i for i in self.items if i[0] == "ERROR"]


def leer_yaml(path):
    with open(path, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def partir_md(path):
    with open(path, encoding="utf-8") as f:
        t = f.read().lstrip("﻿")
    if t.startswith("---"):
        partes = t.split("---", 2)
        if len(partes) == 3:
            meta = yaml.safe_load(partes[1]) or {}
            return (meta if isinstance(meta, dict) else {}), partes[2].strip()
    return None, t


def _yaml_msg(e, de):
    t = str(e).splitlines()[0] if str(e) else e.__class__.__name__
    if "out of range" in t:
        return "Hay una fecha que no existe (p. ej. 31 de febrero) en el encabezado %s." % de
    return "No se puede leer el encabezado %s (YAML): %s" % (de, t)


def temas_validos(root):
    """Lista de temas permitidos, tomada del propio editor (admin/config.yml)."""
    try:
        cfg = leer_yaml(os.path.join(root, "admin", "config.yml"))
    except Exception:
        return None
    out = {}
    for c in cfg.get("collections", []):
        for f in c.get("fields", []) or []:
            if f.get("name") == "tema" and f.get("options"):
                vals = set()
                for o in f["options"]:
                    vals.add(o["value"] if isinstance(o, dict) else o)
                out[c["name"]] = vals
    return out


def a_fecha(valor):
    """Devuelve datetime.date si `valor` es una fecha real AAAA-MM-DD, si no None."""
    if isinstance(valor, datetime.datetime):
        return valor.date()
    if isinstance(valor, datetime.date):
        return valor
    m = re.match(r"^\s*(\d{4})-(\d{2})-(\d{2})(?:[T ].*)?$", str(valor or ""))
    if not m:
        return None
    try:
        return datetime.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def validar_programacion(inf, archivo, meta):
    pub = meta.get("publish_on")
    if pub in (None, ""):
        return
    if momento_programado(meta) is None:
        inf.error(archivo, "«Publicar el día y la hora» no se entiende (%r). Formato: AAAA-MM-DD HH:mm." % (pub,))
        return
    if momento_programado(meta) <= ahora_uy() and not meta.get("draft"):
        inf.aviso(archivo, "«Publicar el día y la hora» ya pasó: se publicará en cuanto se apruebe.")


def validar_slug(inf, archivo, stem, meta, ocupados, raiz, propio_gen):
    slug = meta.get("slug")
    if not stem or not SLUG_RE.match(stem):
        inf.error(archivo, "El nombre del archivo %r no es un slug válido: solo minúsculas sin tildes, "
                           "números y guiones (ej. mi-articulo-nuevo)." % stem)
    if slug in (None, ""):
        inf.error(archivo, "Falta el slug (la dirección de la página).")
    else:
        slug = str(slug).strip()
        if not SLUG_RE.match(slug):
            inf.error(archivo, "El slug %r no es válido: solo minúsculas sin tildes, números y guiones." % slug)
        elif slug != stem:
            inf.error(archivo, "El slug (%s) no coincide con el nombre del archivo (%s): la página saldría en "
                               "%s.html. Corrige el slug o vuelve a crear la entrada." % (slug, stem, stem))
    if stem in RESERVED:
        inf.error(archivo, "El slug %r está reservado por el sitio; elige otro." % stem)
    # ¿Choca con una página ya hecha a mano en la raíz?
    pagina = os.path.join(raiz, stem + ".html")
    if os.path.isfile(pagina):
        try:
            with open(pagina, encoding="utf-8", errors="replace") as f:
                cab = f.read(200000)
        except OSError:
            cab = ""
        if propio_gen not in cab:
            if any(g in cab for g in GEN_MARKS):
                inf.error(archivo, "El slug %r ya lo usa otra publicación del sitio." % stem)
            else:
                inf.error(archivo, "El slug %r choca con la página %s.html del sitio." % (stem, stem))
    if os.path.isdir(os.path.join(raiz, stem)):
        inf.error(archivo, "El slug %r choca con la carpeta /%s/ del sitio." % (stem, stem))
    # ¿Repetido en otra publicación?
    previos = ocupados.setdefault(stem, [])
    if previos:
        inf.error(archivo, "El slug %r está repetido en: %s." % (stem, ", ".join(previos)))
    previos.append(archivo)


def ruta_local(raiz, ref):
    """Ruta absoluta de un enlace local (/media/x.jpg o media/x.jpg), o None si es externo."""
    ref = ref.strip()
    if not ref or LOCAL_SKIP.match(ref):
        return None
    ref = urllib.parse.unquote(ref.split("#", 1)[0].split("?", 1)[0])
    if not ref:
        return None
    return os.path.join(raiz, ref.lstrip("/").replace("/", os.sep))


ARCHIVOS_R2 = "https://rn-archivos.avvedit.workers.dev/"


def ya_en_r2(raiz, destino):
    """¿La imagen de media/formacion/ ya se pasó a Cloudflare R2? (scripts/archivos_r2.py, que
    corrige el enlace al publicar.)"""
    base = os.path.join(raiz, "media", "formacion") + os.sep
    if not destino.startswith(base):
        return False
    try:
        with open(os.path.join(raiz, "datos", "imagenes-formacion-r2.json"), encoding="utf-8") as f:
            return destino[len(base):].replace(os.sep, "/") in json.load(f)
    except (OSError, ValueError):
        return False


def validar_articulo(inf, raiz, path, temas, ocupados):
    rel = os.path.relpath(path, raiz).replace(os.sep, "/")
    nombre = os.path.basename(path)
    stem, ext = os.path.splitext(nombre)
    if ext.lower() != ".md":
        inf.error(rel, "Los artículos son archivos .md; este tiene extensión %r y no se publicará." % ext)
        return
    try:
        meta, cuerpo = partir_md(path)
    except Exception as e:  # YAML roto
        inf.error(rel, _yaml_msg(e, "del artículo"))
        return
    if meta is None:
        inf.error(rel, "El archivo no tiene encabezado (--- … ---) con título, fecha, etc.")
        return

    titulo = str(meta.get("title") or "").strip()
    if not titulo:
        inf.error(rel, "Falta el título.")
    elif len(titulo) > 160:
        inf.aviso(rel, "El título es muy largo (%d caracteres); en Google se corta." % len(titulo))

    fecha = a_fecha(meta.get("date"))
    if meta.get("date") in (None, ""):
        inf.error(rel, "Falta la fecha.")
    elif fecha is None:
        inf.error(rel, "La fecha %r no es válida (formato AAAA-MM-DD, y el día tiene que existir)." % (meta.get("date"),))
    else:
        hoy = ahora_uy().date()
        if fecha.year < 2000:
            inf.error(rel, "La fecha %s parece un error (año anterior a 2000)." % fecha)
        elif (fecha - hoy).days > 366:
            inf.error(rel, "La fecha %s está a más de un año en el futuro." % fecha)

    if not str(meta.get("author") or "").strip():
        inf.error(rel, "Falta el autor.")
    tema = meta.get("tema")
    if not tema:
        inf.error(rel, "Falta el tema.")
    elif temas and "formacion" in temas and tema not in temas["formacion"]:
        inf.error(rel, "El tema %r no existe; usa uno de: %s." % (tema, ", ".join(sorted(temas["formacion"]))))
    resumen = " ".join(str(meta.get("summary") or "").split())
    if not resumen:
        inf.error(rel, "Falta el resumen.")
    elif len(resumen) < 40:
        inf.aviso(rel, "El resumen es muy corto (%d caracteres); Google muestra mejor 70-155." % len(resumen))
    fuente = str(meta.get("source_url") or "").strip()
    if fuente and not re.match(r"^https?://", fuente, re.I):
        inf.error(rel, "La fuente (source_url) debe ser un enlace http(s); tiene %r." % fuente)
    if not cuerpo.strip():
        inf.error(rel, "El texto del artículo está vacío.")

    validar_programacion(inf, rel, meta)
    validar_slug(inf, rel, stem, meta, ocupados, raiz, "<!-- generated:formacion-article -->")

    # Imágenes y archivos enlazados desde el texto
    vistos = set()
    for rx, es_img in ((IMG_MD, True), (IMG_HTML, True), (LINK_MD, False), (LINK_HTML, False)):
        for ref in rx.findall(cuerpo):
            if ref in vistos:
                continue
            vistos.add(ref)
            destino = ruta_local(raiz, ref)
            if destino is None:
                if es_img and re.match(r"^https?:", ref, re.I) and not ref.startswith(ARCHIVOS_R2):
                    inf.aviso(rel, "Imagen externa %s: la política de seguridad del sitio no la muestra; "
                                   "súbela desde el editor." % ref)
                continue
            if not es_img and not re.search(r"(^|/)media/", ref):
                continue  # enlaces internos a otras páginas: no se comprueban
            if not os.path.isfile(destino):
                if ya_en_r2(raiz, destino):
                    continue
                inf.error(rel, "%s no existe en el repositorio (la subida pudo cortarse): %s" %
                          ("La imagen" if es_img else "El archivo", ref))
            elif os.path.getsize(destino) == 0:
                inf.error(rel, "El archivo está vacío: %s" % ref)


def validar_libro(inf, raiz, path, temas, ocupados):
    rel = os.path.relpath(path, raiz).replace(os.sep, "/")
    stem = os.path.splitext(os.path.basename(path))[0]
    try:
        b = leer_yaml(path)
    except Exception as e:
        inf.error(rel, _yaml_msg(e, "del libro"))
        return
    if not isinstance(b, dict):
        inf.error(rel, "El archivo del libro no tiene el formato esperado.")
        return

    if not str(b.get("title") or "").strip():
        inf.error(rel, "Falta el título.")
    if not str(b.get("author") or "").strip():
        inf.error(rel, "Falta el autor.")
    tema = b.get("tema")
    if not tema:
        inf.error(rel, "Falta el tema.")
    elif temas and "biblioteca" in temas and tema not in temas["biblioteca"]:
        inf.error(rel, "El tema %r no existe; usa uno de: %s." % (tema, ", ".join(sorted(temas["biblioteca"]))))
    resumen = " ".join(str(b.get("summary") or "").split())
    if not resumen:
        inf.error(rel, "Falta el resumen.")
    elif "[REVISAR]" in resumen:
        inf.error(rel, "El resumen sigue siendo el borrador automático (empieza con [REVISAR]): léelo, corrígelo "
                       "y quita esa marca.")

    anio = str(b.get("year") or "").strip()
    if not anio:
        inf.error(rel, "Falta el año.")
    elif not re.match(r"^\d{4}$", anio):
        inf.error(rel, "El año %r debe tener 4 cifras (ej. 1938)." % anio)
    elif not (1000 <= int(anio) <= ahora_uy().year + 1):
        inf.error(rel, "El año %s no es creíble." % anio)

    paginas = b.get("pages")
    if paginas not in (None, ""):
        if isinstance(paginas, bool) or not isinstance(paginas, int) or paginas < 1:
            inf.error(rel, "Las páginas deben ser un número entero mayor que 0 (tiene %r)." % (paginas,))
        elif paginas > 5000:
            inf.aviso(rel, "%d páginas parece demasiado: revisa el número." % paginas)

    pdf = str(b.get("pdf") or "").strip()
    enlace = str(b.get("pdf_url") or "").strip()
    if pdf and enlace:
        inf.aviso(rel, "Hay archivo PDF subido y también enlace: se usa el archivo; el enlace sobra.")
    if not pdf and enlace:
        pdf = enlace
    if not pdf:
        inf.error(rel, "Falta el PDF: sube el archivo o pega el enlace al PDF.")
    elif re.match(r"^https?://", pdf, re.I):
        if pdf.lower().startswith("http://"):
            inf.aviso(rel, "El PDF enlaza por http (sin candado); mejor https.")
    elif re.match(r"^/?media/", pdf):
        destino = ruta_local(raiz, pdf)
        if not pdf.lower().endswith(".pdf"):
            inf.error(rel, "El archivo %s no es un .pdf." % pdf)
        elif not os.path.isfile(destino):
            inf.error(rel, "El PDF no existe en el repositorio: %s. La subida del editor se cortó; "
                           "vuelve a subirlo." % pdf)
        else:
            tam = os.path.getsize(destino)
            with open(destino, "rb") as f:
                cab = f.read(1024)
            if tam == 0:
                inf.error(rel, "El PDF está vacío: %s" % pdf)
            elif b"%PDF" not in cab:
                inf.error(rel, "%s no parece un PDF válido (cabecera incorrecta); súbelo de nuevo." % pdf)
            elif tam > PDF_MAX_MB * 1024 * 1024:
                inf.error(rel, "El PDF pesa %.0f MB; GitHub admite menos de 100 MB. Comprímelo." % (tam / 1048576))
    else:
        inf.error(rel, "El PDF %r no es ni un enlace https://… ni un archivo subido (/media/…)." % pdf)

    validar_programacion(inf, rel, b)
    validar_slug(inf, rel, stem, b, ocupados, raiz, "<!-- generated:biblioteca-book -->")


def archivos_cambiados(raiz, base):
    out = subprocess.run(["git", "diff", "--name-only", "--diff-filter=ACMR", "%s...HEAD" % base],
                         cwd=raiz, capture_output=True, text=True)
    if out.returncode != 0:
        out = subprocess.run(["git", "diff", "--name-only", "--diff-filter=ACMR", base],
                             cwd=raiz, capture_output=True, text=True)
    return [os.path.join(raiz, p.strip()) for p in out.stdout.splitlines() if p.strip()]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("archivos", nargs="*", help="archivos a validar (por defecto, todo el contenido)")
    ap.add_argument("--root", default=os.getcwd(), help="raíz del repositorio (por defecto, el directorio actual)")
    ap.add_argument("--changed", metavar="BASE", help="validar solo lo que cambió respecto de BASE (p. ej. origin/main)")
    ap.add_argument("--markdown", metavar="RUTA", help="escribir además el resumen en Markdown")
    args = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # consolas de Windows (cp1252)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    raiz = os.path.abspath(args.root)
    carp_f = os.path.join(raiz, "content", "formacion")
    carp_b = os.path.join(raiz, "content", "biblioteca")
    todos_f = sorted(glob.glob(os.path.join(carp_f, "*")))
    todos_b = sorted(glob.glob(os.path.join(carp_b, "*")))

    if args.archivos:
        pedidos = [os.path.abspath(a) for a in args.archivos]
    elif args.changed:
        pedidos = [os.path.abspath(a) for a in archivos_cambiados(raiz, args.changed)]
    else:
        pedidos = None  # todo

    def en(carp, p):
        return os.path.dirname(p) == carp

    # El slug repetido se detecta mirando TODO el contenido, aunque solo se informe de lo pedido.
    inf_total = Informe()
    ocupados = {}
    temas = temas_validos(raiz)
    pedidos_set = set(pedidos) if pedidos is not None else None
    n = 0
    for p in todos_f + todos_b:
        if os.path.isdir(p):
            continue
        es_f = en(carp_f, p)
        inf = Informe()
        if es_f:
            validar_articulo(inf, raiz, p, temas, ocupados)
        else:
            if os.path.splitext(p)[1].lower() not in (".yml", ".yaml"):
                inf.error(os.path.relpath(p, raiz).replace(os.sep, "/"),
                          "Los libros son archivos .yaml/.yml; este no se publicará.")
            else:
                validar_libro(inf, raiz, p, temas, ocupados)
        if pedidos_set is None or p in pedidos_set:
            n += 1
            inf_total.items.extend(inf.items)
    # Un archivo pedido puede coincidir con uno anterior no pedido: validar_slug ya lo anotó
    # en el archivo que llegó segundo; si ese segundo no era el pedido, avisamos igual.
    if pedidos_set is not None:
        for stem, rutas in ocupados.items():
            if len(rutas) > 1 and any(os.path.join(raiz, r.replace("/", os.sep)) in pedidos_set for r in rutas):
                ya = any(i[0] == "ERROR" and "repetido" in i[2] and i[1] in rutas for i in inf_total.items)
                if not ya:
                    inf_total.error(rutas[0], "El slug %r está repetido en: %s." % (stem, ", ".join(rutas)))

    # Salida
    if not inf_total.items:
        print("OK: %d archivo(s) revisado(s), sin problemas." % n)
    for nivel, arch, texto in inf_total.items:
        print("%s %s: %s" % (nivel, arch, texto))
    errs = len(inf_total.errores)
    avs = len(inf_total.items) - errs
    print("\n%d archivo(s) revisado(s): %d error(es), %d aviso(s)." % (n, errs, avs))

    if args.markdown:
        L = []
        if errs:
            L.append("### ❌ Hay %d problema(s) que corregir antes de publicar\n" % errs)
        else:
            L.append("### ✅ Contenido válido (%d archivo(s) revisado(s))\n" % n)
        por_arch = {}
        for nivel, arch, texto in inf_total.items:
            por_arch.setdefault(arch, []).append((nivel, texto))
        for arch, lista in por_arch.items():
            L.append("**`%s`**" % arch)
            for nivel, texto in lista:
                L.append("- %s %s" % ("❌" if nivel == "ERROR" else "⚠️", texto))
            L.append("")
        if errs:
            L.append("_Corrígelos en el editor y guarda de nuevo: esta revisión se repite sola._")
        with open(args.markdown, "w", encoding="utf-8") as f:
            f.write("\n".join(L) + "\n")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
