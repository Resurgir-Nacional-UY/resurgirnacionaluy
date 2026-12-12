#!/usr/bin/env python3
"""Publica en el canal de Telegram lo que un administrador le manda al bot por privado.

Pensado para pasar al canal lo que se publica en WhatsApp (u otro sitio) y no está en la web:
el administrador copia o comparte el texto, la imagen o el video al chat privado del bot y, en
la siguiente comprobación (cada ~5 minutos), el bot lo publica en el canal.

  · Solo se hace caso a los chats de TELEGRAM_ADMIN_CHAT_ID (los demás se ignoran).
  · Texto: se pasa del formato de WhatsApp al de Telegram (*negrita*, _cursiva_, ~tachado~), se
    ordena (sin espacios de más ni saltos de línea sobrantes) y se publica.
  · Imagen, video, documento, audio...: se copia tal cual al canal y se le pone el texto ya
    convertido como pie. Si el pie es demasiado largo para un pie (1.024 caracteres), va como
    mensaje aparte debajo. Varias imágenes enviadas juntas (álbum) salen juntas.
  · Si el mensaje ya trae formato de Telegram (negrita, cursiva, enlaces con texto...), se copia
    sin tocar.
  · No repite lo ya publicado: si el mismo texto/archivo ya lo pasó el bot antes, o el mensaje
    lleva el enlace de un video de YouTube que el bot ya anunció, no lo vuelve a publicar y avisa
    al administrador. (El bot no puede leer el historial del canal, así que lo que se publicó a
    mano en el canal no se detecta.)
  · Con el bot en pausa (telegram-pausa.json) no publica nada y lo recibido se descarta.
  · Al terminar, el bot responde al administrador: «✅ Publicado en el canal».
  · No se reenvía nada que sea más viejo que MAX_EDAD_S, ni lo anterior a la primera ejecución
    (para no publicar por error mensajes de prueba antiguos).

Lo llama avisar_periodico.py en cada pasada; el último mensaje leído se recuerda en
telegram-estado.json (clave «updates_offset»).
"""
import hashlib
import html
import json
import re
import sys
import time

import avisar_telegram as tg

MAX_EDAD_S = 3 * 3600      # un mensaje más viejo que esto no se publica
MAX_PIE = 1024             # límite de Telegram para el pie (caption) de una imagen o video
AYUDA = ("Envíame aquí el texto, la imagen o el video que quieras publicar en el canal y lo publicaré "
         "en unos minutos. Paso el formato de WhatsApp (*negrita*, _cursiva_) al de Telegram.")

MAX_HUELLAS = 300          # cuántas publicaciones recuerda para no repetirlas
YT = re.compile(r"(?:youtu\.be/|youtube\.com/(?:watch\?(?:[^\s#]*&)?v=|live/|shorts/|embed/))([\w-]{11})")
URL = re.compile(r"https?://[^\s<>]+")
# Entidades que significan «ya viene con formato de Telegram»: se copia sin tocar.
FORMATO = {"bold", "italic", "underline", "strikethrough", "spoiler", "code", "pre", "text_link", "blockquote"}


def _formato(s):
    s = html.escape(s, quote=False)
    s = re.sub(r"(?<![\w*])\*(?=\S)(.+?)(?<=\S)\*(?![\w*])", r"<b>\1</b>", s)
    s = re.sub(r"(?<![\w_])_(?=\S)(.+?)(?<=\S)_(?![\w_])", r"<i>\1</i>", s)
    s = re.sub(r"(?<![\w~])~(?=\S)(.+?)(?<=\S)~(?![\w~])", r"<s>\1</s>", s)
    return s


def a_html(texto):
    """Texto de WhatsApp -> HTML de Telegram, ordenado. Los enlaces no se tocan."""
    t = (texto or "").replace("\r\n", "\n").replace("\r", "\n")
    t = "\n".join(l.rstrip() for l in t.split("\n"))
    t = re.sub(r"\n{3,}", "\n\n", t).strip()
    salida, ultimo = [], 0
    for m in URL.finditer(t):
        salida.append(_formato(t[ultimo:m.start()]))
        salida.append(html.escape(m.group(0), quote=False))
        ultimo = m.end()
    salida.append(_formato(t[ultimo:]))
    return "".join(salida)


def _plano(h):
    return html.unescape(re.sub(r"<[^>]+>", "", h))


def _texto_y_entidades(m):
    return (m.get("text") or m.get("caption") or ""), (m.get("entities") or m.get("caption_entities") or [])


def _con_formato(m):
    return any(e.get("type") in FORMATO for e in _texto_y_entidades(m)[1])


def _huella(lote):
    """Identificador estable del contenido de un mensaje o álbum: texto normalizado + archivos."""
    partes = []
    for m in lote:
        texto, _ = _texto_y_entidades(m)
        texto = re.sub(r"[*_~\s]+", " ", texto).strip().lower()
        archivos = []
        for k in ("video", "document", "audio", "voice", "animation", "video_note"):
            if m.get(k):
                archivos.append(m[k].get("file_unique_id", ""))
        if m.get("photo"):
            archivos.append(m["photo"][-1].get("file_unique_id", ""))
        partes.append("%s|%s" % (texto, ",".join(archivos)))
    return hashlib.sha1("\n".join(partes).encode("utf-8")).hexdigest()[:16]


def _ya_publicado(estado, lote, huella):
    """Devuelve el motivo si el contenido ya está en el canal, o '' si es nuevo."""
    if huella in estado.get("reenviados", []):
        return "ya lo habías pasado antes al canal"
    conocidos = set(estado.get("videos", [])) | set(estado.get("programados", []))
    for m in lote:
        for vid in YT.findall(_texto_y_entidades(m)[0]):
            if vid in conocidos:
                return "ese video de YouTube ya lo anunció el bot"
    return ""


def _copiar(token, canal, chat, mensajes):
    """Copia uno o varios mensajes al canal. Devuelve (ok, error)."""
    primero = mensajes[0]
    texto, _ = _texto_y_entidades(primero)
    es_texto = "text" in primero
    ya_formateado = _con_formato(primero)
    conv = "" if ya_formateado else a_html(texto)

    if es_texto:
        if ya_formateado:
            r, err = tg.api(token, "copyMessage", chat_id=canal, from_chat_id=chat, message_id=primero["message_id"])
            return bool(r), err
        if not conv:
            return False, "mensaje vacío"
        return tg.enviar(token, canal, conv)

    # Con archivo (imagen, video, documento, audio...) o álbum.
    pie_aparte = ""
    params = {}
    if texto and not ya_formateado:
        if len(_plano(conv)) <= MAX_PIE and len(mensajes) == 1:
            params = {"caption": conv, "parse_mode": "HTML"}
        else:
            params = {"remove_caption": "true"}
            pie_aparte = conv
    elif texto and ya_formateado and len(texto) > MAX_PIE:
        params = {"remove_caption": "true"}
        pie_aparte = a_html(texto)

    if len(mensajes) == 1:
        r, err = tg.api(token, "copyMessage", chat_id=canal, from_chat_id=chat,
                        message_id=primero["message_id"], **params)
    else:
        if texto and not ya_formateado:
            params = {"remove_caption": "true"}
            pie_aparte = conv
        ids = json.dumps([x["message_id"] for x in mensajes][:100])
        r, err = tg.api(token, "copyMessages", chat_id=canal, from_chat_id=chat, message_ids=ids, **params)
    if not r:
        return False, err
    if pie_aparte:
        ok, err = tg.enviar(token, canal, pie_aparte)
        return ok, err
    return True, ""


def reenviar(estado, token, canal, admins, dry=False, pausado=False):
    if not token or not canal or not admins:
        return
    primera = "updates_offset" not in estado
    params = {"limit": 100, "timeout": 0, "allowed_updates": json.dumps(["message"])}
    if not primera:
        params["offset"] = estado["updates_offset"]
    ups, err = tg.api(token, "getUpdates", **params)
    if ups is None:
        print("Reenvíos: no se pudieron leer los mensajes del bot (%s)." % err)
        return
    if not ups:
        if primera and not dry:
            estado["updates_offset"] = 0   # ya inicializado: lo que llegue desde ahora sí se publica
        return
    ultimo = max(u["update_id"] for u in ups)
    if primera:
        print("Reenvíos: primera pasada; se ignoran los %d mensajes anteriores." % len(ups))
        if not dry:
            estado["updates_offset"] = ultimo + 1
        return

    ahora = time.time()
    lotes, vistos_grupo = [], {}
    for u in ups:
        m = u.get("message")
        if not m or (m.get("chat") or {}).get("type") != "private" or str((m.get("chat") or {}).get("id")) not in admins:
            continue
        if ahora - m.get("date", 0) > MAX_EDAD_S:
            print("Reenvíos: se ignora un mensaje de hace más de %d h." % (MAX_EDAD_S // 3600))
            continue
        g = m.get("media_group_id")
        if g and g in vistos_grupo:
            vistos_grupo[g].append(m)
        else:
            lote = [m]
            lotes.append(lote)
            if g:
                vistos_grupo[g] = lote

    for lote in lotes:
        m = lote[0]
        chat = m["chat"]["id"]
        texto, _ = _texto_y_entidades(m)
        if "text" in m and texto.startswith("/"):
            if not dry:
                tg.enviar(token, str(chat), html.escape(AYUDA, quote=False))
            continue
        if pausado:
            print("Reenvíos: bot en pausa; no se publica el mensaje de %s." % chat)
            if not dry:
                tg.enviar(token, str(chat), "⏸ El bot está en pausa: no he publicado nada en el canal. "
                          "Lo que me mandes mientras tanto no se publicará cuando se reactive.")
            continue
        huella = _huella(lote)
        motivo = _ya_publicado(estado, lote, huella)
        if motivo:
            print("Reenvíos: se omite un mensaje repetido (%s)." % motivo)
            if not dry:
                tg.enviar(token, str(chat), "↩️ No lo publico porque %s." % motivo)
            continue
        print("Reenvíos: %d mensaje(s) de %s -> canal" % (len(lote), chat))
        if dry:
            print("    [simulación] texto: %r" % (a_html(texto)[:200],))
            continue
        ok, e = _copiar(token, canal, chat, lote)
        print("    publicado" if ok else "    ERROR: %s" % e)
        if ok:
            estado["reenviados"] = (estado.get("reenviados", []) + [huella])[-MAX_HUELLAS:]
        tg.enviar(token, str(chat), "✅ Publicado en el canal." if ok else "❌ No se pudo publicar en el canal: %s" % html.escape(str(e), quote=False))

    if not dry:
        estado["updates_offset"] = ultimo + 1
