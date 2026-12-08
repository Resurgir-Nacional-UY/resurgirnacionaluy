"""Publicación programada por día.

Un artículo (content/formacion/*.md) o un libro (content/biblioteca/*.yaml) puede
llevar el campo opcional `publish_on: AAAA-MM-DD`. Mientras esa fecha sea posterior
a hoy (hora de Montevideo), el contenido se trata como si fuera borrador: no se
genera su página, ni entra en listados, feed ni sitemap. Desde ese día se publica
solo: lo hace el workflow diario .github/workflows/programadas.yml.
"""
import re
from datetime import date, datetime, timedelta, timezone

UY = timezone(timedelta(hours=-3))   # Uruguay: UTC-3 fijo, sin horario de verano


def hoy_uy():
    return datetime.now(UY).date()


def fecha_programada(meta):
    """Devuelve la fecha de `publish_on` como date, o None si no hay o no se entiende."""
    v = (meta or {}).get("publish_on")
    if not v:
        return None
    if isinstance(v, datetime):
        return v.date()
    if isinstance(v, date):
        return v
    m = re.match(r"\s*(\d{4})-(\d{2})-(\d{2})", str(v))
    if not m:
        return None
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def programado(meta, hoy=None):
    """True si el contenido está programado para un día que todavía no llegó."""
    f = fecha_programada(meta)
    return bool(f and f > (hoy or hoy_uy()))
