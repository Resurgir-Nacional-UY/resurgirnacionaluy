#!/usr/bin/env python3
"""Sube a Cloudflare R2 (bucket "rn-archivos") los archivos pesados de la web, para
que no ocupen lugar en el repositorio ni en GitHub Pages. Los sirve en público el
worker workers/rn-archivos (https://rn-archivos.avvedit.workers.dev/<clave>).

    python scripts/archivos_r2.py og           # miniaturas nuevas de og/lecturas/
    python scripts/archivos_r2.py biblioteca   # PDFs de media/biblioteca/
    python scripts/archivos_r2.py imagenes formacion|calendario|lecturas|tienda|financiamiento

og: cada og/lecturas/<fecha>.jpg que dejó render_lecturas.py (con su .huella) se sube
    a og/lecturas/<fecha>.jpg, se anota la huella en datos/og-lecturas-publicadas.json
    y se borra el archivo local.
biblioteca: cada PDF de media/biblioteca/ se sube a biblioteca/<nombre>, se anota su
    tamaño en datos/archivos-r2.json, las fichas de content/biblioteca/ que lo usan
    pasan a apuntar a la dirección de R2 y el PDF se quita del repo (git rm). Si una
    ficha apunta a un PDF local que ya no está pero sí existe en R2, también se corrige.
imagenes: las imágenes de media/<carpeta>/ que usa algún contenido se suben a
    media/<carpeta>/<nombre>, el contenido pasa a apuntar a R2, se anotan en
    datos/imagenes-<grupo>-r2.json y salen del repo. Las que nadie usa todavía se quedan.

Primero se sube todo y solo después se toca el repo: si Cloudflare falla, no cambia nada
y la web sigue usando los archivos locales hasta la próxima corrida. Si en R2 ya hay otro
archivo distinto con el mismo nombre, el nuevo se guarda como <nombre>-<huella>.<ext>.

Necesita CLOUDFLARE_API_TOKEN (permiso Workers R2 Storage: Editar) y
CLOUDFLARE_ACCOUNT_ID en el entorno. Nunca borra nada en R2.
"""
import concurrent.futures
import glob
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BUCKET = "rn-archivos"
PUBLICO = "https://rn-archivos.avvedit.workers.dev/"
OG_DIR = os.path.join(ROOT, "og", "lecturas")
OG_PUBLICADAS = os.path.join(ROOT, "datos", "og-lecturas-publicadas.json")
TAMANOS = os.path.join(ROOT, "datos", "archivos-r2.json")
BIB_DIR = os.path.join(ROOT, "media", "biblioteca")
FICHAS = os.path.join(ROOT, "content", "biblioteca")
TIPOS = {".pdf": "application/pdf", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
         ".png": "image/png", ".webp": "image/webp", ".avif": "image/avif", ".gif": "image/gif"}
# grupo -> (carpeta de media/, contenido que puede usarla)
IMAGENES = {
    "formacion": ("formacion", "content/formacion/*.md"),
    "calendario": ("calendario", "content/calendario/*.y*ml"),
    "lecturas": ("lecturas", "content/lecturas/*.y*ml"),
    "tienda": ("tienda", "content/tienda/*.*"),
    "financiamiento": ("pages", "content/pages/financiamiento.yml"),
}
AGENTE = {"User-Agent": "rn-archivos/1.0"}  # Cloudflare da 403 al User-Agent por defecto de Python


def url_publica(clave):
    return PUBLICO + urllib.parse.quote(clave)


def subir(path, clave):
    token = "".join(os.environ["CLOUDFLARE_API_TOKEN"].split())  # sin espacios ni saltos
    cuenta = os.environ["CLOUDFLARE_ACCOUNT_ID"]
    api = "https://api.cloudflare.com/client/v4/accounts/%s/r2/buckets/%s/objects/%s" % (
        cuenta, BUCKET, urllib.parse.quote(clave, safe=""))
    with open(path, "rb") as f:
        datos = f.read()
    tipo = TIPOS.get(os.path.splitext(path)[1].lower(), "application/octet-stream")
    for intento in range(5):
        req = urllib.request.Request(api, data=datos, method="PUT", headers={
            "Authorization": "Bearer " + token, "Content-Type": tipo})
        try:
            with urllib.request.urlopen(req, timeout=300) as r:
                if r.status in (200, 201):
                    return len(datos)
        except urllib.error.HTTPError as e:
            cuerpo = e.read()[:300].decode("utf-8", "replace")
            if e.code < 500 and e.code != 429:
                raise SystemExit("ERROR subiendo %s: HTTP %d %s" % (clave, e.code, cuerpo))
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(2 ** intento)
    raise SystemExit("ERROR subiendo %s: sin respuesta tras 5 intentos" % clave)


def etag(clave):
    """ETag (md5 del contenido) de lo guardado en R2 con esa clave, o None si no existe."""
    req = urllib.request.Request(url_publica(clave), method="HEAD", headers=AGENTE)
    for intento in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return (r.headers.get("ETag") or "").replace("W/", "").strip('"')
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
        except (urllib.error.URLError, TimeoutError):
            pass
        time.sleep(2 ** intento)
    raise SystemExit("ERROR: el servicio de archivos no responde (%s)" % clave)


def existe(clave):
    return etag(clave) is not None


def subir_sin_pisar(path, clave):
    """Sube path a clave; si allí ya hay OTRO archivo, usa <nombre>-<huella>.<ext>.
    Devuelve (clave usada, bytes)."""
    with open(path, "rb") as f:
        md5 = hashlib.md5(f.read()).hexdigest()
    actual = etag(clave)
    if actual is not None and actual != md5:
        base, ext = os.path.splitext(clave)
        clave = "%s-%s%s" % (base, md5[:8], ext)
        actual = etag(clave)
    if actual == md5:
        return clave, os.path.getsize(path)
    return clave, subir(path, clave)


def es_de_r2(ref):
    return str(ref or "").startswith(PUBLICO)


def local(ref):
    """Ruta en disco de una imagen del contenido, esté en el repo (/media/...) o en R2 (la
    descarga a una carpeta temporal). None si no existe."""
    if not es_de_r2(ref):
        p = os.path.join(ROOT, str(ref or "").lstrip("/"))
        return p if ref and os.path.isfile(p) else None
    ext = os.path.splitext(urllib.parse.urlparse(ref).path)[1]
    p = os.path.join(tempfile.gettempdir(), "rn-r2-" + hashlib.sha256(ref.encode()).hexdigest()[:24] + ext)
    if not os.path.exists(p):
        for intento in range(4):
            try:
                with urllib.request.urlopen(urllib.request.Request(ref, headers=AGENTE), timeout=60) as r:
                    datos = r.read()
                break
            except urllib.error.HTTPError as e:
                if e.code == 404:
                    return None
            except (urllib.error.URLError, TimeoutError):
                pass
            time.sleep(2 ** intento)
        else:
            raise SystemExit("ERROR: no se pudo descargar %s" % ref)
        with open(p + ".tmp", "wb") as f:
            f.write(datos)
        os.replace(p + ".tmp", p)
    return p


def manifiesto(grupo):
    return os.path.join(ROOT, "datos", "imagenes-%s-r2.json" % grupo)


def sha_anotado(grupo):
    """{url pública: sha256} de las imágenes del grupo, para no descargarlas solo para compararlas."""
    return {url_publica(v["clave"]): v["sha256"] for v in leer_json(manifiesto(grupo)).values()}


def leer_json(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def escribir_json(path, obj):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def cmd_og():
    jpgs = sorted(glob.glob(os.path.join(OG_DIR, "*.jpg")))
    pend = [(p, p[:-4] + ".huella") for p in jpgs if os.path.exists(p[:-4] + ".huella")]
    if not pend:
        print("og: nada para subir")
        return
    publicadas = leer_json(OG_PUBLICADAS)

    def una(par):
        jpg, hp = par
        fecha = os.path.basename(jpg)[:-4]
        subir(jpg, "og/lecturas/%s.jpg" % fecha)
        return fecha, open(hp).read().strip(), jpg, hp

    hechas = 0
    try:
        with concurrent.futures.ThreadPoolExecutor(8) as ex:
            for fecha, huella, jpg, hp in ex.map(una, pend):
                publicadas[fecha] = huella
                os.remove(jpg)
                os.remove(hp)
                hechas += 1
    finally:
        escribir_json(OG_PUBLICADAS, publicadas)  # lo ya subido queda anotado aunque algo falle
    print("og: %d miniatura(s) subidas a R2" % hechas)


VALOR_PDF = re.compile(r"^(pdf:[ \t]*)(.+?)[ \t]*$", re.M)


def _valor(crudo):
    crudo = crudo.strip()
    if len(crudo) >= 2 and crudo[0] == crudo[-1] and crudo[0] in "'\"":
        v = crudo[1:-1]
        return v.replace("''", "'") if crudo[0] == "'" else v.replace('\\"', '"')
    return crudo


def cmd_biblioteca():
    tamanos = leer_json(TAMANOS)
    pdfs = sorted(p for p in glob.glob(os.path.join(BIB_DIR, "**", "*"), recursive=True)
                  if os.path.isfile(p) and p.lower().endswith(".pdf"))

    def una(p):
        rel = os.path.relpath(p, BIB_DIR).replace(os.sep, "/")
        clave = "biblioteca/" + rel
        return (rel,) + subir_sin_pisar(p, clave)

    subidos = {}
    with concurrent.futures.ThreadPoolExecutor(4) as ex:
        for rel, clave, n in ex.map(una, pdfs):
            subidos[rel] = clave
            tamanos[clave] = n
            print("  subido: %s (%.1f MB)" % (clave, n / 1048576))
    escribir_json(TAMANOS, tamanos)

    cambiadas = 0
    for ficha in sorted(glob.glob(os.path.join(FICHAS, "*.y*ml"))):
        with open(ficha, encoding="utf-8") as f:
            txt = f.read()

        def cambiar(m):
            v = _valor(m.group(2)).lstrip("/")  # algunas fichas no llevan la barra inicial
            if not v.startswith("media/biblioteca/"):
                return m.group(0)
            rel = urllib.parse.unquote(v[len("media/biblioteca/"):])
            clave = subidos.get(rel) or "biblioteca/" + rel
            if rel not in subidos and not (clave in tamanos and existe(clave)):
                return m.group(0)  # no está ni local ni en R2: lo avisa render_biblioteca
            return m.group(1) + url_publica(clave)

        nuevo = VALOR_PDF.sub(cambiar, txt)
        if nuevo != txt:
            with open(ficha, "w", encoding="utf-8", newline="") as f:
                f.write(nuevo)
            cambiadas += 1
            print("  ficha: %s" % os.path.basename(ficha))
    for rel in subidos:
        subprocess.run(["git", "rm", "-q", "--cached", "--ignore-unmatch", "--",
                        "media/biblioteca/" + rel], cwd=ROOT, check=True)
        os.remove(os.path.join(BIB_DIR, rel))
    print("biblioteca: %d PDF subidos a R2, %d ficha(s) actualizadas" % (len(subidos), cambiadas))


def _patron(carpeta, rel):
    """Encuentra media/<carpeta>/<rel> en un texto, escrito tal cual o con %XX."""
    def car(c):
        if c.isascii() and c.isalnum():
            return c
        return "(?:%s|%s)" % (re.escape(c), "".join("%%(?i:%02x)" % b for b in c.encode("utf-8")))
    return re.compile(r"(?<![\w/.:%%-])(?:https://resurgirnacionaluy\.org/|/)?media/%s/%s(?=$|[\s\"')>\]?#,;])"
                      % (re.escape(carpeta), "".join(car(c) for c in rel)), re.M)


def cmd_imagenes(grupo):
    carpeta, contenido = IMAGENES[grupo]
    base = os.path.join(ROOT, "media", carpeta)
    anotadas = leer_json(manifiesto(grupo))
    textos = {}
    for p in sorted(glob.glob(os.path.join(ROOT, *contenido.split("/")))):
        with open(p, encoding="utf-8", newline="") as f:
            t = f.read()
        if "media/%s/" % carpeta in t:
            textos[p] = t
    # Pudo quedar contenido apuntando a una imagen que ya se movió (p. ej. un borrador viejo).
    locales = {os.path.relpath(p, base).replace(os.sep, "/"): p
               for p in glob.glob(os.path.join(base, "**", "*"), recursive=True)
               if os.path.isfile(p) and os.path.splitext(p)[1].lower() in TIPOS and not p.lower().endswith(".pdf")}
    patrones = {rel: _patron(carpeta, rel) for rel in set(locales) | set(anotadas)}
    usadas = sorted(r for r in patrones if any(patrones[r].search(t) for t in textos.values()))
    subir_estas = [r for r in usadas if r in locales]

    def una(rel):
        p = locales[rel]
        clave, n = subir_sin_pisar(p, "media/%s/%s" % (carpeta, rel))
        with open(p, "rb") as f:
            return rel, {"clave": clave, "bytes": n, "sha256": hashlib.sha256(f.read()).hexdigest()}

    with concurrent.futures.ThreadPoolExecutor(8) as ex:
        nuevas = dict(ex.map(una, subir_estas))   # si algo falla, sale aquí sin tocar el repo
    anotadas.update(nuevas)

    cambiados = 0
    for p, t in textos.items():
        nuevo = t
        for rel in usadas:
            nuevo = patrones[rel].sub(url_publica(anotadas[rel]["clave"]), nuevo)
        if nuevo != t:
            with open(p, "w", encoding="utf-8", newline="") as f:
                f.write(nuevo)
            cambiados += 1
    if nuevas:
        escribir_json(manifiesto(grupo), anotadas)
        for rel in nuevas:
            os.remove(locales[rel])
    print("imagenes %s: %d subidas a R2, %d archivo(s) de contenido actualizados" % (grupo, len(nuevas), cambiados))


if __name__ == "__main__":
    args = sys.argv[1:]
    if args in (["og"], ["biblioteca"]):
        {"og": cmd_og, "biblioteca": cmd_biblioteca}[args[0]]()
    elif len(args) == 2 and args[0] == "imagenes" and args[1] in IMAGENES:
        cmd_imagenes(args[1])
    else:
        sys.exit(__doc__)
