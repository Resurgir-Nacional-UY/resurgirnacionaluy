#!/usr/bin/env python3
"""Avisa POR PRIVADO a los administradores, en Telegram, cuando un articulista deja contenido
pendiente de revisión en el editor (el Pull Request pasa a «En revisión» o «Listo»).

No escribe nada en el canal: solo en los chats de TELEGRAM_ADMIN_CHAT_ID.

  · Se avisa una sola vez por Pull Request: se marca con la etiqueta `avisado-admins`. Si el
    contenido vuelve a Borrador (o se fusiona/cierra) la etiqueta se quita, y si se vuelve a
    enviar a revisión se avisa de nuevo.
  · Los Pull Requests de administradores no se avisan (ellos mismos los publican).
  · Solo cuenta lo que sale del editor (ramas cms/<colección>/<slug>).

Variables de entorno: GH_TOKEN (token con acceso al repo), REPO (owner/nombre),
TELEGRAM_BOT_TOKEN, TELEGRAM_ADMIN_CHAT_ID.

    python scripts/avisar_revision.py            # avisa de verdad
    python scripts/avisar_revision.py --dry-run  # muestra qué avisaría, sin enviar ni etiquetar
"""
import argparse
import base64
import html
import json
import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import avisar_telegram as tg  # noqa: E402

ETIQUETA = "avisado-admins"
PENDIENTES = {
    "sveltia-cms/pending_review": "En revisión",
    "sveltia-cms/pending_publish": "Marcado como «Listo»",
}
TIPOS = {"formacion": ("✍️", "Artículo"), "biblioteca": ("📖", "Libro")}
PANEL = "https://resurgirnacionaluy.org/admin/"


def gh(*args, entrada=None):
    r = subprocess.run(["gh"] + list(args), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", input=entrada)
    return r.returncode, r.stdout.strip(), r.stderr.strip()


def gh_json(*args):
    code, out, err = gh(*args)
    if code != 0:
        raise RuntimeError(err or "gh falló")
    return json.loads(out or "null")


def es_admin(repo, usuario):
    code, out, _ = gh("api", "repos/%s/collaborators/%s/permission" % (repo, usuario), "--jq", ".permission")
    return code == 0 and out == "admin"


def titulo_real(repo, numero, sha):
    """Título del artículo/libro leído del archivo de contenido del PR, o None."""
    try:
        archivos = gh_json("api", "--paginate", "repos/%s/pulls/%s/files" % (repo, numero))
    except Exception:
        return None
    for a in archivos or []:
        f = a.get("filename", "")
        if re.match(r"^content/(formacion|biblioteca)/[^/]+\.(md|ya?ml)$", f) and a.get("status") != "removed":
            code, out, _ = gh("api", "repos/%s/contents/%s?ref=%s" % (repo, f, sha), "--jq", ".content")
            if code != 0:
                continue
            try:
                txt = base64.b64decode(out).decode("utf-8", "replace")
            except Exception:
                continue
            m = re.search(r'^title:\s*(.+?)\s*$', txt, re.M)
            if m:
                return m.group(1).strip().strip("'\"")
    return None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    repo = os.environ.get("REPO", "").strip()
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    admins = [x for x in re.split(r"[\s,;]+", os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "")) if x]
    if not repo:
        print("Falta REPO.")
        return 0
    if not a.dry_run and (not token or not admins):
        print("Sin bot o chat de administrador configurado: no se avisa.")
        return 0

    try:
        prs = gh_json("api", "--paginate", "repos/%s/pulls?state=open&per_page=100" % repo)
    except Exception as e:
        print("No se pudo leer la lista de Pull Requests (%s)." % e)
        return 0

    for pr in prs or []:
        n = pr["number"]
        ref = (pr.get("head") or {}).get("ref", "")
        etiquetas = {l["name"] for l in pr.get("labels") or []}
        estado = next((txt for et, txt in PENDIENTES.items() if et in etiquetas), None)
        avisado = ETIQUETA in etiquetas

        if not estado:
            if avisado and not a.dry_run:
                gh("api", "-X", "DELETE", "repos/%s/issues/%s/labels/%s" % (repo, n, ETIQUETA))
                print("#%s: ya no está pendiente; se quita la marca de aviso." % n)
            continue
        if avisado:
            continue
        m = re.match(r"^cms/([^/]+)/(.+)$", ref)
        if not m:
            continue
        autor = (pr.get("user") or {}).get("login", "")
        if not autor or es_admin(repo, autor):
            continue

        coleccion, slug = m.group(1), m.group(2)
        emoji, tipo = TIPOS.get(coleccion, ("📝", "Contenido"))
        titulo = titulo_real(repo, n, (pr.get("head") or {}).get("sha", "")) or slug
        texto = "\n".join([
            "%s <b>%s pendiente de revisión</b>" % (emoji, html.escape(tipo)),
            "",
            "<b>%s</b>" % html.escape(titulo),
            "Autor: %s · Estado: %s" % (html.escape(autor), html.escape(estado)),
            "",
            "Revísalo en el panel (Flujo editorial): " + html.escape(PANEL),
            "Detalle en GitHub: " + html.escape(pr.get("html_url", "")),
        ])
        print("#%s (%s): %s por %s -> aviso a %d admin(s)" % (n, estado, titulo, autor, len(admins)))
        if a.dry_run:
            print("\n".join("    | " + l for l in texto.splitlines()))
            continue
        enviados = 0
        for adm in admins:
            ok, err = tg.enviar(token, adm, texto)
            print("    a %s: %s" % (adm, "enviado" if ok else "ERROR " + err))
            enviados += 1 if ok else 0
        if enviados:   # si no llegó a nadie, no se marca: se reintenta en la próxima pasada
            gh("api", "-X", "POST", "repos/%s/issues/%s/labels" % (repo, n), "-f", "labels[]=" + ETIQUETA)
    return 0


if __name__ == "__main__":
    sys.exit(main())
