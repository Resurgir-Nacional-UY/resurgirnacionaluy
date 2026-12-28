#!/usr/bin/env python3
"""Avisos periódicos en el canal de Telegram: lectura del día, videos nuevos y directos.

Complementa a avisar_telegram.py (que anuncia artículos y libros nuevos). Corre justo
después de cada comprobación de YouTube (el workflow «YouTube · chequear si esta en vivo»,
cada ~20 minutos) y decide qué hay que anunciar:

  1. LECTURAS DE LA MISA  «🙏 Lecturas de la Santa Misa de hoy»: SOLO los domingos y los días de
     precepto en Uruguay (6 ene, 8 dic, 25 dic), desde las HORA_LECTURA (hora de Uruguay), con el
     formato «Lectura del Santo Evangelio para hoy <día> … +<celebración>+ <enlace>», si existe
     content/lecturas/AAAA-MM-DD.yml (sin draft) y su página ya está online.
  2. VIDEO NUEVO     «🎬 Nuevo video en YouTube»: videos horizontales del canal. Se
     descartan los Shorts, los directos (y sus repeticiones) y lo publicado hace más de
     VENTANA_VIDEO_H horas. La primera vez solo se anota lo que ya hay, sin anunciarlo.
  3. DIRECTO         «🔴 Estamos en vivo ahora»: cuando live-status.json (lo escribe
     check_youtube_live.py, también con el interruptor manual del CMS) pasa a «en vivo».
     Cada directo se anuncia una sola vez (si primero se activa el interruptor manual y luego
     la API ve el mismo directo, no se repite).
  4. PROGRAMADO      «📅 Directo programado en YouTube»: una vez por cada directo que el canal
     deja programado, con día y hora de Uruguay.

  5. CALENDARIO        la imagen del calendario del mes que empieza, el ÚLTIMO DÍA del mes anterior
     desde las HORA_CALENDARIO (la web lo muestra ese mismo día). Si se subió tarde, se publica
     igual en los primeros DIAS_DE_RESCATE días del mes.

Lo ya anunciado se recuerda en telegram-estado.json (lo guarda el workflow en el repo).

    python scripts/avisar_periodico.py            # envía de verdad
    python scripts/avisar_periodico.py --dry-run  # solo muestra qué enviaría, sin tocar nada

Variables de entorno: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID, YOUTUBE_API_KEY.
Sin las de Telegram no envía nada; sin la de YouTube se omiten los videos. Nunca falla a
propósito: un fallo pasajero de la API no debe mandar un correo de error cada 20 minutos.
"""
import argparse
import datetime
import html
import io
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request

import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import avisar_telegram as tg  # noqa: E402  (enviar, mensaje, esta_online, SITE)
import archivos_r2  # noqa: E402  (imágenes que ya están en Cloudflare)
import calendario_liturgico  # noqa: E402  (tiempo litúrgico y ciclo del día)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ESTADO = os.path.join(ROOT, "telegram-estado.json")
LIVE = os.path.join(ROOT, "live-status.json")
LECTURAS = os.path.join(ROOT, "content", "lecturas")
CHANNEL_ID = "UCHZVDhnLmw73slFZadO7oFw"  # @ResurgirNacional (el mismo de check_youtube_live.py)
UY = datetime.timezone(datetime.timedelta(hours=-3))   # Uruguay: UTC-3 fijo, sin horario de verano
HORA_LECTURA = 7          # hora de Uruguay a partir de la cual sale la lectura del día
HORA_CALENDARIO = 9       # hora de Uruguay a partir de la cual sale el calendario del mes
DIAS_DE_RESCATE = 3       # si el calendario se sube tarde, aún se publica hasta este día del mes
CALENDARIOS = os.path.join(ROOT, "content", "calendario")
VENTANA_VIDEO_H = 48      # un video más viejo que esto no se anuncia (evita avalanchas)
MAX_VIDEOS = 3            # tope de videos anunciados por corrida
MANUAL_MAX_H = 12         # tope con el que check_youtube_live.py mantiene el aviso manual
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
# Días de precepto en Uruguay además de TODOS los domingos (Conferencia Episcopal Uruguaya,
# «Recomendaciones al finalizar la emergencia sanitaria», 29/04/2022): el 6 de enero (Epifanía del
# Señor), el 8 de diciembre (Inmaculada Concepción) y el 25 de diciembre (Navidad). Son fechas fijas.
DIAS_DE_PRECEPTO = {(1, 6), (12, 8), (12, 25)}


def es_dia_de_precepto(d):
    """Domingo o fiesta de guardar en Uruguay."""
    return d.weekday() == 6 or (d.month, d.day) in DIAS_DE_PRECEPTO


# ---------------------------------------------------------------- estado
def leer_estado():
    try:
        with io.open(ESTADO, encoding="utf-8") as f:
            e = json.load(f)
        return e if isinstance(e, dict) else {}
    except Exception:
        return {}


def guardar_estado(e, dry):
    if dry:
        return
    e["videos"] = e.get("videos", [])[-100:]
    with io.open(ESTADO, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(e, ensure_ascii=False, indent=1) + "\n")


PAUSADO = False   # se activa en main() si el administrador pausó el bot


def enviar(token, canal, texto, dry):
    """True si se envió (o si es una simulación). Con el bot en pausa no envía nada pero devuelve
    True: así el aviso queda como «ya visto» y, al reactivar, no sale de golpe lo acumulado."""
    if PAUSADO and not dry:
        print("    (bot en pausa: no se envía; se da por visto)")
        return True
    if dry:
        print("    [simulación] se enviaría:\n" + "\n".join("      | " + l for l in texto.splitlines()))
        return True
    ok, err = tg.enviar(token, canal, texto)
    print("    enviado" if ok else "    ERROR al enviar: %s" % err)
    if ok:
        try:
            tg.compartir_whatsapp(token, texto)
        except Exception as e:   # la copia privada nunca debe romper el aviso del canal
            print("    (copia para WhatsApp no enviada: %s)" % e.__class__.__name__)
    return ok


# ---------------------------------------------------------------- 1. lectura del día
def lectura_del_dia(estado, ahora, token, canal, dry):
    hoy = ahora.date().isoformat()
    if not es_dia_de_precepto(ahora.date()):
        return   # entre semana no se anuncia la lectura
    if ahora.hour < HORA_LECTURA or estado.get("lectura") == hoy:
        return
    ruta = os.path.join(LECTURAS, hoy + ".yml")
    if not os.path.exists(ruta):
        print("Lectura del día: no hay content/lecturas/%s.yml todavía." % hoy)
        return
    try:
        with io.open(ruta, encoding="utf-8") as f:
            datos = yaml.safe_load(f) or {}
    except Exception as e:
        print("Lectura del día: no se pudo leer %s (%s)." % (ruta, e))
        return
    if datos.get("draft"):
        print("Lectura del día: %s está en borrador; no se anuncia." % hoy)
        return
    d = ahora.date()
    pagina = "lecturas-de-la-misa-%d-de-%s-de-%d.html" % (d.day, MESES[d.month - 1], d.year)
    ruta_html = os.path.join(ROOT, pagina)
    if not os.path.exists(ruta_html):
        print("Lectura del día: la página %s aún no está generada." % pagina)
        return
    url = tg.SITE + pagina
    if not dry and not tg.esta_online(url):
        print("Lectura del día: %s todavía no está online; se reintenta en la próxima corrida." % pagina)
        return
    celebracion = str(datos.get("celebracion") or "").strip()
    # Formato fijado por el administrador (en negrita y entre cruces la celebración):
    #   Lectura del Santo Evangelio para hoy martes 8 de diciembre del año 2026 después de la venida de Nuestro Señor Jesucristo
    #   +Solemnidad de la Inmaculada Concepción de la Virgen María+
    #   Tiempo de Adviento · Ciclo B        (el tiempo litúrgico y el ciclo, calculados por la fecha)
    #   https://resurgirnacionaluy.org/lecturas-de-la-misa-8-de-diciembre-de-2026.html
    lineas = ["Lectura del Santo Evangelio para hoy %s %d de %s del año %d después de la venida de Nuestro Señor Jesucristo"
              % (DIAS[d.weekday()], d.day, MESES[d.month - 1], d.year)]
    if celebracion:
        lineas.append("+%s+" % celebracion)
    lineas.append(calendario_liturgico.etiqueta_corta(d))
    lineas.append(url)
    texto = "\n".join(html.escape(l, quote=False) for l in lineas)
    print("Lectura del día: %s -> %s" % (celebracion or hoy, url))
    if enviar(token, canal, texto, dry):
        estado["lectura"] = hoy
        guardar_estado(estado, dry)


# ---------------------------------------------------------------- 2. videos nuevos
def api_get(endpoint, params):
    url = "https://www.googleapis.com/youtube/v3/%s?%s" % (endpoint, urllib.parse.urlencode(params))
    with urllib.request.urlopen(url, timeout=20) as r:
        return json.loads(r.read().decode("utf-8"))


def segundos(iso):
    m = re.match(r"^PT(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?$", iso or "")
    if not m:
        return None
    h, mi, s = (int(x or 0) for x in m.groups())
    return h * 3600 + mi * 60 + s


class _SinRedireccion(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


def es_short(video_id, dur):
    """True si es un Short. youtube.com/shorts/ID responde 200 para un Short y redirige
    al video normal para el resto; si no se puede saber, se decide por la duración (<= 60 s)."""
    req = urllib.request.Request("https://www.youtube.com/shorts/" + video_id,
                                 headers={"User-Agent": "Mozilla/5.0 (avisos-rn)",
                                          "Cookie": "SOCS=CAI; CONSENT=YES+1"})   # sin esto, en algunas regiones redirige al aviso de cookies
    try:
        with urllib.request.build_opener(_SinRedireccion()).open(req, timeout=15) as r:
            if r.status == 200:
                return True
    except urllib.error.HTTPError as e:
        if e.code in (301, 302, 303, 307, 308) and "consent" not in (e.headers.get("Location") or ""):
            return False
    except Exception:
        pass
    return dur is not None and dur <= 60


def videos_nuevos(estado, api_key, token, canal, dry):
    if not api_key:
        print("Videos: sin YOUTUBE_API_KEY, se omiten.")
        return
    try:
        pl = api_get("playlistItems", {"part": "contentDetails", "playlistId": "UU" + CHANNEL_ID[2:],
                                       "maxResults": "15", "key": api_key})
        ids = [i["contentDetails"]["videoId"] for i in pl.get("items") or [] if i.get("contentDetails")]
        if not ids:
            return
        vd = api_get("videos", {"part": "snippet,contentDetails,liveStreamingDetails", "id": ",".join(ids), "key": api_key})
    except Exception as e:
        print("Videos: no se pudo consultar YouTube (%s); se reintenta luego." % e)
        return
    vistos = estado.get("videos")
    if vistos is None:
        estado["videos"] = list(ids)   # primera vez: se anota lo que ya hay, sin anunciarlo
        guardar_estado(estado, dry)
        print("Videos: primera corrida; se anotan %d videos existentes sin anunciarlos." % len(ids))
        return
    ahora = datetime.datetime.now(datetime.timezone.utc)
    items = sorted(vd.get("items") or [], key=lambda v: v.get("snippet", {}).get("publishedAt", ""))
    enviados = 0
    for v in items:
        vid = v["id"]
        if vid in vistos:
            continue
        sn = v.get("snippet") or {}
        if sn.get("liveBroadcastContent") in ("live", "upcoming"):
            continue   # el directo en curso o programado no se anota: lo cubre el aviso de directo
        publicado = sn.get("publishedAt", "")
        try:
            hace_h = (ahora - datetime.datetime.fromisoformat(publicado.replace("Z", "+00:00"))).total_seconds() / 3600
        except Exception:
            hace_h = 0
        motivo = None
        if v.get("liveStreamingDetails"):
            motivo = "es la grabación de un directo"
        elif hace_h > VENTANA_VIDEO_H:
            motivo = "tiene más de %d h" % VENTANA_VIDEO_H
        elif es_short(vid, segundos((v.get("contentDetails") or {}).get("duration"))):
            motivo = "es un Short"
        if motivo:
            print("Videos: %s no se anuncia (%s)." % (vid, motivo))
            vistos.append(vid)
            guardar_estado(estado, dry)
            continue
        if enviados >= MAX_VIDEOS:
            break
        url = "https://www.youtube.com/watch?v=" + vid
        print("Videos: nuevo video %s -> %s" % (sn.get("title", ""), url))
        if enviar(token, canal, tg.mensaje("🎬", "Nuevo video en YouTube", sn.get("title", ""), "", url), dry):
            vistos.append(vid)
            enviados += 1
            guardar_estado(estado, dry)


# ---------------------------------------------------------------- 3. directo
def leer_live():
    try:
        with io.open(LIVE, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def ahora_utc():
    return datetime.datetime.now(datetime.timezone.utc)


def directo(estado, token, canal, dry):
    """Anuncia un directo cuando live-status.json pasa a «en vivo». Sirve tanto para el que detecta
    la API de YouTube como para el interruptor manual del panel (que publica el estado al
    instante). Cada directo se anuncia una sola vez."""
    st = leer_live()
    if not st.get("live"):
        return
    manual = not st.get("videoId")
    clave = st.get("videoId") or ("manual:" + str(st.get("since") or st.get("url") or ""))
    if clave == estado.get("directo"):
        return
    # Se activó el interruptor manual (aviso genérico) y después la API encontró ese mismo
    # directo con su videoId: es el mismo directo, no se repite el anuncio.
    previo = str(estado.get("directo") or "")
    if not manual and previo.startswith("manual:") and estado.get("directo_en"):
        try:
            hace_h = (ahora_utc() - datetime.datetime.fromisoformat(estado["directo_en"])).total_seconds() / 3600
        except Exception:
            hace_h = 99
        if hace_h < MANUAL_MAX_H:
            print("Directo: la API ya ve el directo anunciado a mano; no se repite.")
            estado["directo"] = clave
            guardar_estado(estado, dry)
            return
    titulo = st.get("title") or "Transmisión en vivo"
    url = st.get("url") or "https://www.youtube.com/@ResurgirNacional/live"
    print("Directo: %s -> %s" % (titulo, url))
    if enviar(token, canal, tg.mensaje("🔴", "Estamos en vivo ahora", "", "", url), dry):
        estado["directo"] = clave
        estado["directo_en"] = ahora_utc().strftime("%Y-%m-%dT%H:%M:%S+00:00")
        guardar_estado(estado, dry)


# ---------------------------------------------------------------- 3b. directos programados
def _cuando(t):
    d = t.astimezone(UY)
    return "%s %d de %s, %02d:%02d (hora de Uruguay)" % (DIAS[d.weekday()], d.day, MESES[d.month - 1], d.hour, d.minute)


def programado(estado, token, canal, dry):
    """Anuncia cada directo programado que ve check_youtube_live.py, con el día y la hora que el
    canal le puso en YouTube. Si después cambian esa hora, avisa del cambio (la hora manda siempre
    la de YouTube). Sin título ni descripción: la tarjeta del enlace ya los muestra."""
    live = leer_live()
    lista = live.get("upcoming_all") or ([live["upcoming"]] if live.get("upcoming") else [])
    anunciados = estado.setdefault("programados", [])
    inicios = estado.setdefault("programados_inicio", {})   # videoId -> hora (UTC, ISO) ya anunciada
    cambios = False
    for up in lista:
        vid, inicio = up.get("videoId"), up.get("start")
        if not vid or not inicio:
            continue
        try:
            t = datetime.datetime.fromisoformat(inicio.replace("Z", "+00:00"))
        except Exception:
            continue
        if t <= ahora_utc():
            continue   # ya empezó: lo cubre el aviso de directo
        url = up.get("url") or "https://www.youtube.com/watch?v=" + vid
        cuando = _cuando(t)
        if vid in anunciados:
            previo = inicios.get(vid)
            if previo is None:   # anunciado antes de guardar la hora: se anota, sin avisar
                inicios[vid] = inicio
                cambios = True
                continue
            try:
                antes = datetime.datetime.fromisoformat(previo.replace("Z", "+00:00"))
            except Exception:
                antes = None
            if antes is not None and abs((t - antes).total_seconds()) < 60:
                continue   # misma hora: nada que decir
            rotulo = "🔄 <b>Cambio de horario del directo</b>"
            print("Programado: CAMBIO de hora %s -> %s (%s)" % (vid, url, cuando))
        else:
            rotulo = "📅 <b>Directo programado en YouTube</b>"
            print("Programado: %s -> %s (%s)" % (up.get("title", ""), url, cuando))
        texto = "\n".join([rotulo, "", "🗓 <b>%s</b>" % html.escape(cuando), "", "¡No se lo pierdan!", "", html.escape(url)])
        if enviar(token, canal, texto, dry):
            if vid not in anunciados:
                anunciados.append(vid)
            inicios[vid] = inicio
            cambios = True
    if cambios:
        estado["programados"] = anunciados[-50:]
        estado["programados_inicio"] = {k: v for k, v in inicios.items() if k in estado["programados"]}
        guardar_estado(estado, dry)


# ---------------------------------------------------------------- calendario del mes
def mes_del_calendario(hoy):
    """(año, mes) del calendario que toca publicar en la fecha `hoy`, o None: el del mes siguiente
    el último día del mes; el del mes en curso en sus primeros días (por si se subió tarde)."""
    manana = hoy + datetime.timedelta(days=1)
    if manana.day == 1:
        return manana.year, manana.month
    if hoy.day <= DIAS_DE_RESCATE:
        return hoy.year, hoy.month
    return None


def foto_jpg(ruta):
    """La imagen del calendario (suele ser WebP) como JPEG, que es lo que Telegram muestra como foto."""
    from PIL import Image
    salida = io.BytesIO()
    with Image.open(ruta) as im:
        im.convert("RGB").save(salida, "JPEG", quality=92)
    return salida.getvalue()


def calendario_del_mes(estado, ahora, token, canal, dry):
    toca = mes_del_calendario(ahora.date())
    if not toca or ahora.hour < HORA_CALENDARIO:
        return
    clave = "%04d-%02d" % toca
    if estado.get("calendario", "") >= clave:
        return
    ruta = next((r for r in (os.path.join(CALENDARIOS, clave + x) for x in (".yml", ".yaml"))
                 if os.path.exists(r)), None)
    if not ruta:
        print("Calendario: no hay content/calendario/%s.yml todavía." % clave)
        return
    with io.open(ruta, encoding="utf-8") as f:
        datos = yaml.safe_load(f) or {}
    if datos.get("draft"):
        print("Calendario: %s está en borrador; no se publica." % clave)
        return
    imagen = str(datos.get("imagen") or "").strip()
    en_r2 = archivos_r2.es_de_r2(imagen)
    archivo = archivos_r2.local(imagen)
    if not archivo:
        print("Calendario: %s no tiene una imagen válida." % clave)
        return
    if not dry and not en_r2 and not tg.esta_online(tg.SITE + urllib.parse.quote(imagen.lstrip("/"))):
        print("Calendario: la imagen todavía no está online; se reintenta en la próxima corrida.")
        return
    url = tg.SITE + "catolicismo-en-uruguay.html#calendario"
    texto = "\n".join(["🗓 <b>Calendario de %s de %d</b>" % (MESES[toca[1] - 1], toca[0]), "",
                       "El santo o la fiesta de cada día.", "", url])
    print("Calendario: %s -> %s" % (clave, imagen))
    if PAUSADO and not dry:
        print("    (bot en pausa: no se envía; se da por visto)")
        ok = True
    elif dry:
        print("    [simulación] se enviaría la foto %s (%d KB) con el texto:\n%s"
              % (imagen, len(foto_jpg(archivo)) // 1024, "\n".join("      | " + l for l in texto.splitlines())))
        ok = True
    else:
        ok, err = tg.enviar_foto(token, canal, foto_jpg(archivo), texto)
        print("    enviado" if ok else "    ERROR al enviar: %s" % err)
        if ok:
            try:
                tg.compartir_whatsapp(token, texto)
            except Exception as e:   # la copia privada nunca debe romper el aviso del canal
                print("    (copia para WhatsApp no enviada: %s)" % e.__class__.__name__)
    if ok:
        estado["calendario"] = clave
        guardar_estado(estado, dry)


# ---------------------------------------------------------------- 5. lo que los administradores mandan al bot
def reenvios(estado, token, canal, dry):
    """Publica en el canal lo que un administrador le manda al bot por privado (ver reenviar_al_canal.py)."""
    if token == "simulacion":
        return
    admins = [x for x in re.split(r"[\s,;]+", os.environ.get("TELEGRAM_ADMIN_CHAT_ID", "")) if x]
    import reenviar_al_canal
    reenviar_al_canal.reenviar(estado, token, canal, admins, dry, pausado=PAUSADO)
    guardar_estado(estado, dry)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="solo muestra qué enviaría; no envía ni guarda nada")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

    global PAUSADO
    PAUSADO = tg.pausado()
    if PAUSADO:
        print("El bot está en pausa: se sigue la actividad pero no se envía nada.")
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    canal = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    api_key = os.environ.get("YOUTUBE_API_KEY", "").strip()
    if not token or not canal:
        if not a.dry_run:
            print("Telegram no está configurado: no se envía nada.")
            return 0
        token = canal = "simulacion"

    estado = leer_estado()
    ahora = datetime.datetime.now(UY)
    # El directo va primero: es lo más urgente.
    for paso in (lambda: directo(estado, token, canal, a.dry_run),
                 lambda: programado(estado, token, canal, a.dry_run),
                 lambda: videos_nuevos(estado, api_key, token, canal, a.dry_run),
                 lambda: lectura_del_dia(estado, ahora, token, canal, a.dry_run),
                 lambda: calendario_del_mes(estado, ahora, token, canal, a.dry_run),
                 lambda: reenvios(estado, token, canal, a.dry_run)):
        try:
            paso()
        except Exception as e:  # un paso roto no debe impedir los demás
            print("AVISO: un paso falló (%s: %s); se sigue con el resto." % (e.__class__.__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
