#!/usr/bin/env python3
"""Crea la ficha de un libro (content/biblioteca/<slug>.yaml) a partir de su PDF.

Uso:
    python scripts/libro_desde_pdf.py media/biblioteca/mi-libro.pdf [otro.pdf ...]
    python scripts/libro_desde_pdf.py --nuevos ANTES DESPUES     # los PDF añadidos entre dos commits
    python scripts/libro_desde_pdf.py --dry-run ...              # muestra la ficha sin escribir

Para cada PDF que todavía no tiene ficha, rellena:
  - pages    : número de páginas del PDF
  - title    : metadatos del PDF, o el nombre del archivo si no sirven
  - author   : metadatos del PDF (si no hay, queda vacío para completarlo)
  - summary  : borrador sacado del primer párrafo de texto, marcado con [REVISAR]
  - pdf      : la ruta del archivo
  - draft    : true  (NO se publica hasta que alguien revise la ficha en el editor)
y deja VACÍOS el tema y el año, que no se pueden adivinar: el validador
(scripts/validar_contenido.py) no deja publicar la ficha mientras falten o siga el
[REVISAR] en el resumen.

No toca fichas que ya existen ni PDF que alguna ficha ya usa.
"""
import argparse
import glob
import os
import re
import subprocess
import sys
import unicodedata
import urllib.parse

import yaml

ROOT = os.getcwd()
BIB = os.path.join("content", "biblioteca")
JUNK_TITLE = re.compile(r"^(untitled|sin t[ií]tulo|microsoft word|document\d*|scan|scanned|\d+$|.*\.(docx?|pdf|indd|qxd|pmd)$)", re.I)


def slugify(s):
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    return re.sub(r"-{2,}", "-", s)[:80].strip("-")


def limpiar(s):
    return re.sub(r"\s+", " ", str(s or "")).strip()


def titulo_de_archivo(nombre):
    base = os.path.splitext(os.path.basename(nombre))[0]
    base = urllib.parse.unquote(base).replace("_", " ")
    base = re.sub(r"\s*-\s*(comprimido|scaled|compressed|ocr)\b", "", base, flags=re.I)
    base = re.sub(r"^\d{6,}[\s_-]*", "", base)  # números de descarga delante del título
    return limpiar(base)


def leer_pdf(path):
    """(paginas, titulo, autor, texto_inicial). Cualquier dato que no se pueda leer queda vacío."""
    paginas, titulo, autor, texto = None, "", "", ""
    try:
        from pypdf import PdfReader
        r = PdfReader(path)
        if r.is_encrypted:
            try:
                r.decrypt("")
            except Exception:
                pass
        paginas = len(r.pages)
        md = r.metadata
        if md:
            titulo = limpiar(md.title)
            autor = limpiar(md.author)
        partes = []
        for i in range(min(8, paginas)):
            try:
                partes.append(r.pages[i].extract_text() or "")
            except Exception:
                continue
        texto = "\n".join(partes)
    except Exception as e:
        print("  AVISO: no se pudo leer %s por completo (%s)" % (path, e.__class__.__name__))
    return paginas, titulo, autor, texto


def borrador_resumen(texto, titulo):
    """Primer párrafo de prosa (≥ 160 caracteres, sin índices ni portadas) recortado a ~300."""
    bloques = re.split(r"\n\s*\n", texto)
    for b in bloques:
        t = limpiar(re.sub(r"-\n(?=\w)", "", b))
        if len(t) < 160:
            continue
        letras = sum(c.isalpha() for c in t)
        if letras / max(len(t), 1) < 0.75:  # índices, tablas, números de página…
            continue
        if t.lower().startswith(("copyright", "isbn", "todos los derechos", "impreso", "queda hecho el dep")):
            continue
        if len(t) > 300:
            t = t[:299].rsplit(" ", 1)[0].rstrip(",;:.-—") + "…"
        return t
    return ""


def pdfs_en_fichas():
    usados = set()
    for p in glob.glob(os.path.join(ROOT, BIB, "*.y*ml")):
        try:
            d = yaml.safe_load(open(p, encoding="utf-8")) or {}
        except Exception:
            continue
        v = str(d.get("pdf") or "").strip().lstrip("/")
        if v:
            usados.add(urllib.parse.unquote(v).lower())
    return usados


def slugs_existentes():
    return {os.path.splitext(os.path.basename(p))[0].lower()
            for p in glob.glob(os.path.join(ROOT, BIB, "*.y*ml"))}


def crear_ficha(pdf_rel, dry):
    pdf_rel = pdf_rel.replace("\\", "/")
    if pdf_rel.startswith("./"):
        pdf_rel = pdf_rel[2:]
    path = os.path.join(ROOT, pdf_rel)
    if not os.path.isfile(path):
        print("  omitido (no existe): %s" % pdf_rel)
        return None
    if urllib.parse.unquote(pdf_rel).lower() in pdfs_en_fichas():
        print("  omitido (ya tiene ficha): %s" % pdf_rel)
        return None

    paginas, t_meta, autor, texto = leer_pdf(path)
    titulo = t_meta if t_meta and not JUNK_TITLE.match(t_meta) and len(t_meta) >= 4 else titulo_de_archivo(pdf_rel)
    resumen = borrador_resumen(texto, titulo)

    base = slugify(titulo) or slugify(titulo_de_archivo(pdf_rel)) or "libro"
    existentes = slugs_existentes()
    slug, n = base, 2
    while slug in existentes or os.path.isfile(os.path.join(ROOT, slug + ".html")):
        slug = "%s-%d" % (base, n)
        n += 1

    ficha = {
        "title": titulo,
        "slug": slug,
        "author": autor,
        "tema": "",
        "year": "",
        "summary": ("[REVISAR] " + resumen) if resumen else "[REVISAR] Escribir un resumen de 1-3 frases.",
        "pdf": "/" + pdf_rel,
        "pages": paginas or None,
        "draft": True,
    }
    if ficha["pages"] is None:
        del ficha["pages"]
    destino = os.path.join(ROOT, BIB, slug + ".yaml")
    texto_yaml = yaml.safe_dump(ficha, allow_unicode=True, sort_keys=False, default_flow_style=False, width=1000)
    print("  ficha %s:\n%s" % (os.path.relpath(destino, ROOT), "".join("    " + l + "\n" for l in texto_yaml.splitlines())), end="")
    if not dry:
        os.makedirs(os.path.dirname(destino), exist_ok=True)
        with open(destino, "w", encoding="utf-8", newline="\n") as f:
            f.write(texto_yaml)
    return destino


def pdfs_nuevos(antes, despues):
    out = subprocess.run(["git", "diff", "--name-only", "--diff-filter=A", antes, despues, "--", "media/biblioteca"],
                         capture_output=True, text=True)
    if out.returncode != 0:  # p. ej. primer push (antes = 000…): mirar solo el último commit
        out = subprocess.run(["git", "diff", "--name-only", "--diff-filter=A", despues + "^", despues, "--", "media/biblioteca"],
                             capture_output=True, text=True)
    return [p.strip() for p in out.stdout.splitlines() if p.strip().lower().endswith(".pdf")]


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("pdfs", nargs="*")
    ap.add_argument("--nuevos", nargs=2, metavar=("ANTES", "DESPUES"))
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)

    lista = list(a.pdfs)
    if a.nuevos:
        lista += pdfs_nuevos(*a.nuevos)
    if not lista:
        print("Sin PDF nuevos.")
        return 0
    creadas = 0
    for p in lista:
        print("PDF: %s" % p)
        if crear_ficha(p, a.dry_run):
            creadas += 1
    print("\n%d ficha(s) %s." % (creadas, "que se crearían" if a.dry_run else "creada(s)"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
