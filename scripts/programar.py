"""Publicación programada por día y hora.

Un artículo (content/formacion/*.md) o un libro (content/biblioteca/*.yaml) puede
llevar el campo opcional `publish_on`: "AAAA-MM-DD HH:mm" (o solo "AAAA-MM-DD", que
equivale a las 00:00). Es hora de Montevideo. Mientras ese momento no llegue, el
contenido se trata como si fuera borrador: no se genera su página, ni entra en
listados, feed ni sitemap. Lo publica solo el workflow horario
.github/workflows/programadas.yml, en la primera revisión posterior a esa hora.
"""
import re
from datetime import date, datetime, timedelta, timezone

UY = timezone(timedelta(hours=-3))   # Uruguay: UTC-3 fijo, sin horario de verano

_RX = re.compile(r"\s*(\d{4})-(\d{1,2})-(\d{1,2})(?:[T ]+(\d{1,2}):(\d{2}))?")


def ahora_uy():
    return datetime.now(UY)


def momento_programado(meta):
    """Momento de `publish_on` como datetime con zona (Montevideo), o None si no hay o no se entiende."""
    v = (meta or {}).get("publish_on")
    if not v:
        return None
    if isinstance(v, datetime):
        # sin zona = hora de Montevideo; con zona se convierte
        return v.replace(tzinfo=UY) if v.tzinfo is None else v.astimezone(UY)
    if isinstance(v, date):
        return datetime(v.year, v.month, v.day, tzinfo=UY)
    txt = str(v).strip()
    try:   # ISO completo (con o sin zona): "2026-12-08T11:00", "2026-12-08 11:00", "...Z", "...-03:00"
        t = datetime.fromisoformat(txt)
        return t.replace(tzinfo=UY) if t.tzinfo is None else t.astimezone(UY)
    except ValueError:
        pass
    m = _RX.match(txt)   # formas sueltas, p. ej. "2026-12-8 9:30"
    if not m:
        return None
    y, mo, d, h, mi = m.groups()
    try:
        return datetime(int(y), int(mo), int(d), int(h or 0), int(mi or 0), tzinfo=UY)
    except ValueError:
        return None


def programado(meta, ahora=None):
    """True si el contenido está programado para un momento que todavía no llegó."""
    t = momento_programado(meta)
    return bool(t and t > (ahora or ahora_uy()))


def fecha_programada(meta):
    """Texto legible del momento programado, para los avisos del log."""
    t = momento_programado(meta)
    return t.strftime("%Y-%m-%d %H:%M (Montevideo)") if t else ""
