#!/usr/bin/env python3
"""Avisa en Telegram de lo que se acaba de publicar en la web (artículos y libros).

Detecta las publicaciones por las PÁGINAS NUEVAS que el render genera en la raíz del
repositorio (<slug>.html con la marca de artículo o de libro). Así funciona igual si
algo se publica a mano, aprobando un Pull Request o por programación (día y hora).

    python scripts/avisar_telegram.py --desde COMMIT_ANTERIOR --hasta COMMIT_ACTUAL
    python scripts/avisar_telegram.py --dry-run --desde HEAD~50 --hasta HEAD   # solo muestra

Variables de entorno (secretos de GitHub):
    TELEGRAM_BOT_TOKEN       token del bot (@BotFather)
    TELEGRAM_CHAT_ID         canal o grupo público: @micanal o -100123…
    TELEGRAM_ADMIN_CHAT_ID   (opcional) chat(s) privado(s) del administrador: reciben los fallos.
                             Puede haber varios, separados por coma, espacio o salto de línea.
Sin TELEGRAM_BOT_TOKEN o sin TELEGRAM_CHAT_ID no envía nada ni falla.

Antes de avisar espera a que la página ya esté online (GitHub Pages tarda 1-2 minutos).
"""
import argparse
import html
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

SITE = "https://resurgirnacionaluy.org/"
MARCAS = {
    "<!-- generated:formacion-article -->": ("📰", "Nuevo artículo en Formación"),
    "<!-- generated:biblioteca-book -->": ("📖", "Nuevo libro en la Biblioteca"),
}
PAUSA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "telegram-pausa.json")
REGISTRO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "telegram-anunciadas.json")
REPETIR_MIN = 10   # minutos: una misma página no se vuelve a anunciar a mano antes (evita dobles clics por impaciencia)
ESPERA_MAX = 8 * 60   # segundos esperando a que la página esté online
ESPERA_PASO = 15


def pausado():
    """True si un administrador pausó el bot desde el panel (telegram-pausa.json -> {"pausado": true})."""
    try:
        with open(PAUSA, encoding="utf-8") as f:
            return bool(json.load(f).get("pausado"))
    except Exception:
        return False


def leer_registro():
    """{archivo.html: {"cuando": ISO UTC, "titulo": ...}}: lo ya anunciado en el canal (lo muestra el panel)."""
    try:
        with open(REGISTRO, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def anotar(archivo, titulo):
    d = leer_registro()
    d[archivo] = {"cuando": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), "titulo": titulo}
    with open(REGISTRO, "w", encoding="utf-8", newline="\n") as f:
        json.dump(d, f, ensure_ascii=False, indent=1, sort_keys=True)
        f.write("\n")


def anunciada_hace_poco(archivo):
    try:
        t = datetime.strptime(leer_registro()[archivo]["cuando"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except Exception:
        return False
    return (datetime.now(timezone.utc) - t).total_seconds() < REPETIR_MIN * 60


def git(*args):
    r = subprocess.run(["git"] + list(args), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return r.returncode, r.stdout


def paginas_nuevas(desde, hasta):
    """[(archivo, emoji, rotulo, titulo, autor)] de las páginas de contenido añadidas."""
    code, out = git("diff", "--name-only", "--diff-filter=A", desde, hasta)
    if code != 0:
        print("AVISO: no se pudo comparar %s..%s; no se avisa de nada." % (desde, hasta))
        return []
    res = []
    for f in out.splitlines():
        f = f.strip()
        if not f.endswith(".html") or "/" in f:
            continue
        code, txt = git("show", "%s:%s" % (hasta, f))
        if code != 0:
            continue
        p = datos_pagina(f, txt)
        if p:
            res.append(p)
    return res


def datos_pagina(f, txt):
    """(archivo, emoji, rotulo, titulo, autor) de una página de artículo o libro, o None."""
    marca = next((m for m in MARCAS if m in txt), None)
    if not marca:
        return None
    t = re.search(r"<title>(.*?)</title>", txt, re.S)
    a = re.search(r'"author":\s*\{[^}]*?"name":\s*("(?:[^"\\]|\\.)*")', txt)
    titulo = html.unescape(t.group(1)).strip() if t else f
    titulo = re.sub(r"\s*[·|–-]\s*Resurgir Nacional\s*$", "", titulo)
    try:
        autor = html.unescape(json.loads(a.group(1))).strip() if a else ""
    except ValueError:
        autor = ""
    return (f, MARCAS[marca][0], MARCAS[marca][1], titulo, autor)


def esta_online(url):
    try:
        req = urllib.request.Request(url, method="GET", headers={"User-Agent": "Mozilla/5.0 (avisos-rn)"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return 200 <= r.status < 300
    except (urllib.error.URLError, TimeoutError, OSError):
        return False


def esperar_online(url):
    fin = time.time() + ESPERA_MAX
    while time.time() < fin:
        if esta_online(url):
            return True
        time.sleep(ESPERA_PASO)
    return False


def enviar(token, chat, texto, boton=None):
    """boton: (rótulo, url) opcional: añade un botón de enlace bajo el mensaje."""
    campos = {
        "chat_id": chat, "text": texto, "parse_mode": "HTML", "disable_web_page_preview": "false",
    }
    if boton:
        campos["reply_markup"] = json.dumps({"inline_keyboard": [[{"text": boton[0], "url": boton[1]}]]})
    datos = urllib.parse.urlencode(campos).encode()
    try:
        with urllib.request.urlopen("https://api.telegram.org/bot%s/sendMessage" % token, datos, timeout=30) as r:
            return json.loads(r.read().decode()).get("ok", False), ""
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read().decode()).get("description", "")
        except Exception:
            detalle = ""
        return False, "HTTP %s %s" % (e.code, detalle)
    except Exception as e:  # red caída, etc.
        return False, e.__class__.__name__


def enviar_foto(token, chat, jpg, pie):
    """Sube una imagen JPEG (bytes) con su pie de foto en HTML. Devuelve (ok, error)."""
    limite = "----avisos-rn-%d" % int(time.time() * 1000)
    partes = []
    for nombre, valor in (("chat_id", chat), ("caption", pie), ("parse_mode", "HTML")):
        partes.append(('--%s\r\nContent-Disposition: form-data; name="%s"\r\n\r\n%s\r\n'
                       % (limite, nombre, valor)).encode("utf-8"))
    partes.append(('--%s\r\nContent-Disposition: form-data; name="photo"; filename="calendario.jpg"\r\n'
                   'Content-Type: image/jpeg\r\n\r\n' % limite).encode("utf-8"))
    partes.append(jpg)
    partes.append(("\r\n--%s--\r\n" % limite).encode("utf-8"))
    req = urllib.request.Request("https://api.telegram.org/bot%s/sendPhoto" % token, b"".join(partes),
                                 {"Content-Type": "multipart/form-data; boundary=" + limite})
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.loads(r.read().decode()).get("ok", False), ""
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read().decode()).get("description", "")
        except Exception:
            detalle = ""
        return False, "HTTP %s %s" % (e.code, detalle)
    except Exception as e:  # red caída, etc.
        return False, e.__class__.__name__


def texto_para_whatsapp(texto_html):
    """Pasa el aviso de Telegram (HTML) a texto de WhatsApp: <b>x</b> -> *x*."""
    t = re.sub(r"</?b>", "*", texto_html)
    t = re.sub(r"<[^>]+>", "", t)
    return html.unescape(t).strip()


def compartir_whatsapp(token, texto_html, admins=None):
    """Manda a los administradores, por privado, una copia del aviso con el botón
    «Compartir en WhatsApp» (abre WhatsApp con el texto ya escrito). No publica nada en WhatsApp."""
    if admins is None:
        admins = [x for x in re.split(r"[\s,;]+", os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "")) if x]
    if not token or not admins:
        return
    enlace = "https://wa.me/?text=" + urllib.parse.quote(texto_para_whatsapp(texto_html), safe="")
    cuerpo = "📲 <b>Para compartir en WhatsApp</b>\n\n" + texto_html
    for adm in admins:
        ok, err = enviar(token, adm, cuerpo, ("📲 Compartir en WhatsApp", enlace))
        print("    copia para WhatsApp a %s: %s" % (adm, "enviada" if ok else "ERROR " + err))


def api(token, metodo, **params):
    """Llama a un método de la API de Telegram. Devuelve (resultado | None, error)."""
    datos = urllib.parse.urlencode(params).encode()
    try:
        with urllib.request.urlopen("https://api.telegram.org/bot%s/%s" % (token, metodo), datos, timeout=30) as r:
            return json.loads(r.read().decode()).get("result"), ""
    except urllib.error.HTTPError as e:
        try:
            detalle = json.loads(e.read().decode()).get("description", "")
        except Exception:
            detalle = ""
        return None, "HTTP %s %s" % (e.code, detalle)
    except Exception as e:
        return None, e.__class__.__name__


def probar(token, canal, admins):
    """Comprueba el bot, el canal y los chats de administrador SIN publicar nada en el canal:
    solo manda un mensaje de prueba a los chats privados de los administradores."""
    bien = True
    if not token or not canal:
        print("Faltan TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID.")
        return 1
    me, err = api(token, "getMe")
    if not me:
        print("ERROR: el token del bot no es válido (%s)." % err)
        return 1
    print("Bot: @%s (id %s)" % (me.get("username"), me.get("id")))
    chat, err = api(token, "getChat", chat_id=canal)
    if not chat:
        print("ERROR: no se encuentra el canal %r (%s). Revisa TELEGRAM_CHAT_ID y que el bot esté en el canal." % (canal, err))
        bien = False
    else:
        print("Canal: %s (%s) %s" % (chat.get("title"), chat.get("type"), ("@" + chat["username"]) if chat.get("username") else ""))
        m, err = api(token, "getChatMember", chat_id=canal, user_id=me["id"])
        if not m:
            print("ERROR: no se pudo ver el estado del bot en el canal (%s)." % err)
            bien = False
        elif m.get("status") == "creator" or (m.get("status") == "administrator" and m.get("can_post_messages", True)):
            print("OK: el bot es administrador del canal y puede publicar.")
        else:
            print("ERROR: el bot está en el canal como %r pero NO puede publicar. Hazlo administrador con permiso para publicar mensajes." % m.get("status"))
            bien = False
    if not admins:
        print("Aviso: no hay TELEGRAM_ADMIN_CHAT_ID; no se prueban los avisos privados.")
    for adm in admins:
        ok, err = enviar(token, adm, "✅ <b>Prueba del bot de Resurgir Nacional</b>\n\nSi lees esto, los avisos de fallos te llegarán a este chat.")
        print("Mensaje de prueba a %s: %s" % (adm, "enviado" if ok else "ERROR " + err))
        bien = bien and ok
    return 0 if bien else 1


# Modelo de los avisos del canal: rótulo, título (y autor si lo hay), invitación corta y enlace. La
# descripción y la imagen NO se escriben: la tarjeta de vista previa del enlace ya las muestra.
INVITACION = {
    "📖": "¡Ya pueden leerlo y descargarlo!",
    "📰": "¡Ya pueden leerlo!",
    "🎬": "¡Ya pueden verlo!",
}


def mensaje(emoji, rotulo, titulo, autor, url):
    """titulo y autor son opcionales (el aviso de directo en vivo no lleva ninguno)."""
    partes = ["%s <b>%s</b>" % (emoji, html.escape(rotulo)), ""]
    if titulo:
        partes.append("<b>%s</b>" % html.escape(titulo))
        if autor:
            partes.append("Autor: %s" % html.escape(autor))
        partes.append("")
    if INVITACION.get(emoji):
        partes += [INVITACION[emoji], ""]
    partes.append(html.escape(url))
    return "\n".join(partes)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--desde", help="commit desde el que se buscan páginas nuevas (obligatorio salvo con --probar)")
    ap.add_argument("--hasta", default="HEAD")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--probar", action="store_true", help="comprueba bot, canal y administradores sin publicar nada en el canal")
    ap.add_argument("--pagina", metavar="ARCHIVO", help="anuncia a mano una página ya publicada (artículo o libro), p. ej. las-moradas-santa-teresa-de-jesus.html")
    ap.add_argument("--fallo", metavar="TEXTO", help="en vez de avisar de publicaciones, avisa al administrador de un fallo")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):  # consolas de Windows (cp1252)
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    canal = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    admins = [x for x in re.split(r"[\s,;]+", os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "")) if x]

    if a.probar:
        return probar(token, canal, admins)
    if pausado() and not a.dry_run:
        # Con el bot pausado no se envía nada, ni al canal ni por privado. Lo que se publique
        # mientras tanto no se anuncia después (el workflow igualmente mueve la etiqueta «avisado»).
        print("El bot de Telegram está en pausa (telegram-pausa.json): no se envía nada.")
        return 1 if a.pagina else 0
    if a.pagina:
        # Anuncio manual de una página ya publicada (p. ej. algo que salió antes de activar el bot).
        f = a.pagina.strip().lstrip("/")
        if not f.endswith(".html"):
            f += ".html"
        ruta = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), os.path.basename(f))
        if not os.path.exists(ruta):
            print("ERROR: no existe la página %s en el repositorio." % f)
            return 1
        with open(ruta, encoding="utf-8") as fh:
            p = datos_pagina(os.path.basename(f), fh.read())
        if not p:
            print("ERROR: %s no es un artículo ni un libro generado por la web." % f)
            return 1
        _, emoji, rotulo, titulo, desc = p
        url = SITE + p[0]
        print("  %s %s -> %s" % (emoji, titulo, url))
        if a.dry_run:
            print(mensaje(emoji, rotulo, titulo, desc, url))
            return 0
        if not token or not canal:
            print("ERROR: Telegram no está configurado.")
            return 1
        if anunciada_hace_poco(p[0]):
            print("Ya se anunció hace menos de %d minutos: no se repite el aviso." % REPETIR_MIN)
            return 0
        if not esperar_online(url):
            print("ERROR: la página no está online: %s" % url)
            return 1
        texto = mensaje(emoji, rotulo, titulo, desc, url)
        ok, err = enviar(token, canal, texto)
        print("    enviado" if ok else "    ERROR al enviar: %s" % err)
        if ok:
            anotar(p[0], titulo)
            compartir_whatsapp(token, texto, admins)
        return 0 if ok else 1
    if not a.desde:
        ap.error("falta --desde")

    if a.fallo:
        if not token or not admins:
            print("Sin bot o chat de administrador configurado: no se avisa del fallo.")
            return 0
        for admin in admins:
            ok, err = enviar(token, admin, "⚠️ <b>Fallo en la web</b>\n\n%s" % html.escape(a.fallo))
            print("Aviso de fallo enviado a %s." % admin if ok else "No se pudo avisar a %s del fallo: %s" % (admin, err))
        return 0

    nuevas = paginas_nuevas(a.desde, a.hasta)
    if not nuevas:
        print("Nada nuevo que avisar.")
        return 0
    print("Publicaciones nuevas: %d" % len(nuevas))
    for f, emoji, rotulo, titulo, desc in nuevas:
        url = SITE + f
        print("  %s %s -> %s" % (emoji, titulo, url))
        if a.dry_run:
            print(mensaje(emoji, rotulo, titulo, desc, url))
            continue
        if not token or not canal:
            print("    (Telegram no está configurado: no se envía)")
            continue
        if not esperar_online(url):
            print("    ERROR: la página no estuvo online a tiempo; no se avisa: %s" % url)
            return 1
        texto = mensaje(emoji, rotulo, titulo, desc, url)
        ok, err = enviar(token, canal, texto)
        print("    enviado" if ok else "    ERROR al enviar: %s" % err)
        if not ok:
            return 1
        anotar(f, titulo)
        compartir_whatsapp(token, texto, admins)
    return 0


if __name__ == "__main__":
    sys.exit(main())
