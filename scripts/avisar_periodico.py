#!/usr/bin/env python3
"""Avisos periódicos en el canal de Telegram: lectura del día, videos nuevos y directos.

Complementa a avisar_telegram.py (que anuncia artículos y libros nuevos). Corre justo
después de cada comprobación de YouTube (el workflow «YouTube · chequear si esta en vivo»,
cada ~20 minutos) y decide qué hay que anunciar:

  1. LECTURA DEL DÍA  «🙏 Lecturas de la Santa Misa de hoy»: una vez al día, desde las
     HORA_LECTURA (hora de Uruguay), con las citas y la celebración, si existe
     content/lecturas/AAAA-MM-DD.yml (sin draft) y su página ya está online.
  2. VIDEO NUEVO     «🎬 Nuevo video en YouTube»: videos horizontales del canal. Se
     descartan los Shorts, los directos (y sus repeticiones) y lo publicado hace más de
     VENTANA_VIDEO_H horas. La primera vez solo se anota lo que ya hay, sin anunciarlo.
  3. DIRECTO         «🔴 Estamos en vivo ahora»: cuando live-status.json (lo escribe
     check_youtube_live.py, también con el interruptor manual del CMS) pasa a «en vivo».
     Cada directo se anuncia una sola vez.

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

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ESTADO = os.path.join(ROOT, "telegram-estado.json")
LIVE = os.path.join(ROOT, "live-status.json")
LECTURAS = os.path.join(ROOT, "content", "lecturas")
CHANNEL_ID = "UCHZVDhnLmw73slFZadO7oFw"  # @ResurgirNacional (el mismo de check_youtube_live.py)
UY = datetime.timezone(datetime.timedelta(hours=-3))   # Uruguay: UTC-3 fijo, sin horario de verano
HORA_LECTURA = 7          # hora de Uruguay a partir de la cual sale la lectura del día
VENTANA_VIDEO_H = 48      # un video más viejo que esto no se anuncia (evita avalanchas)
MAX_VIDEOS = 3            # tope de videos anunciados por corrida
MESES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio",
         "agosto", "septiembre", "octubre", "noviembre", "diciembre"]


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


def enviar(token, canal, texto, dry):
    """True si se envió (o si es una simulación)."""
    if dry:
        print("    [simulación] se enviaría:\n" + "\n".join("      | " + l for l in texto.splitlines()))
        return True
    ok, err = tg.enviar(token, canal, texto)
    print("    enviado" if ok else "    ERROR al enviar: %s" % err)
    return ok


# ---------------------------------------------------------------- 1. lectura del día
def lectura_del_dia(estado, ahora, token, canal, dry):
    hoy = ahora.date().isoformat()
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
    with io.open(ruta_html, encoding="utf-8") as f:
        txt = f.read()
    m = re.search(r'<meta name="description" content="([^"]*)"', txt)
    meta = html.unescape(m.group(1)).strip() if m else ""
    citas = re.match(r"^[^:]+:\s*(.+?)\.\s", meta)
    desc = citas.group(1) if citas else meta
    santo = str(datos.get("santo") or "").strip()
    if santo:
        desc = (desc + "\n" + santo) if desc else santo
    titulo = str(datos.get("celebracion") or "").strip() or "%d de %s de %d" % (d.day, MESES[d.month - 1], d.year)
    print("Lectura del día: %s -> %s" % (titulo, url))
    if enviar(token, canal, tg.mensaje("🙏", "Lecturas de la Santa Misa de hoy", titulo, desc, url), dry):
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
def directo(estado, token, canal, dry):
    try:
        with io.open(LIVE, encoding="utf-8") as f:
            st = json.load(f)
    except Exception:
        return
    if not st.get("live"):
        return
    clave = st.get("videoId") or ("manual:" + str(st.get("since") or st.get("url") or ""))
    if clave == estado.get("directo"):
        return
    titulo = st.get("title") or "Transmisión en vivo"
    url = st.get("url") or "https://www.youtube.com/@ResurgirNacional/live"
    print("Directo: %s -> %s" % (titulo, url))
    if enviar(token, canal, tg.mensaje("🔴", "Estamos en vivo ahora", titulo, "", url), dry):
        estado["directo"] = clave
        guardar_estado(estado, dry)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--dry-run", action="store_true", help="solo muestra qué enviaría; no envía ni guarda nada")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")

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
                 lambda: videos_nuevos(estado, api_key, token, canal, a.dry_run),
                 lambda: lectura_del_dia(estado, ahora, token, canal, a.dry_run)):
        try:
            paso()
        except Exception as e:  # un paso roto no debe impedir los demás
            print("AVISO: un paso falló (%s: %s); se sigue con el resto." % (e.__class__.__name__, e))
    return 0


if __name__ == "__main__":
    sys.exit(main())
