#!/usr/bin/env python3
"""Sube a Cloudflare R2 (bucket "rn-archivos") los archivos pesados de la web, para
que no ocupen lugar en el repositorio ni en GitHub Pages. Los sirve en público el
worker workers/rn-archivos (https://rn-archivos.avvedit.workers.dev/<clave>).

    python scripts/archivos_r2.py og           # miniaturas nuevas de og/lecturas/
    python scripts/archivos_r2.py biblioteca   # PDFs de media/biblioteca/

og: cada og/lecturas/<fecha>.jpg que dejó render_lecturas.py (con su .huella) se sube
    a og/lecturas/<fecha>.jpg, se anota la huella en datos/og-lecturas-publicadas.json
    y se borra el archivo local.
biblioteca: cada PDF de media/biblioteca/ se sube a biblioteca/<nombre>, se anota su
    tamaño en datos/archivos-r2.json, las fichas de content/biblioteca/ que lo usan
    pasan a apuntar a la dirección de R2 y el PDF se quita del repo (git rm). Si una
    ficha apunta a un PDF local que ya no está pero sí existe en R2, también se corrige.

Necesita CLOUDFLARE_API_TOKEN (permiso Workers R2 Storage: Editar) y
CLOUDFLARE_ACCOUNT_ID en el entorno. Nunca borra nada en R2.
"""
import concurrent.futures
import glob
import json
import os
import re
import subprocess
import sys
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
         ".png": "image/png", ".webp": "image/webp"}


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


def existe(clave):
    # Cloudflare responde 403 al User-Agent por defecto de Python.
    req = urllib.request.Request(url_publica(clave), method="HEAD",
                                 headers={"User-Agent": "rn-archivos/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status == 200
    except urllib.error.URLError:
        return False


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
        return rel, clave, subir(p, clave)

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


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("og", "biblioteca"):
        sys.exit(__doc__)
    {"og": cmd_og, "biblioteca": cmd_biblioteca}[sys.argv[1]]()
