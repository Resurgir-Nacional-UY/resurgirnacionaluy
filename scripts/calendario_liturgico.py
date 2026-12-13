#!/usr/bin/env python3
"""Calendario litúrgico (rito romano, forma ordinaria) calculado por fecha, sin datos externos.

Sirve para que la tarjeta que sale al compartir cada lectura del día (descripción de la página)
diga en qué tiempo litúrgico estamos y qué ciclo toca, en vez de repetir el título y la fecha.

    info(date) -> {"tiempo": "adviento", "frase": "Adviento, tiempo de espera y conversión",
                   "ciclo": "B" (solo domingos) , "anio_ferial": "II" (solo ordinario entre semana),
                   "semana": 3 (solo tiempo ordinario)}

Reglas usadas (Uruguay: la Epifanía se celebra el 6 de enero, y el Bautismo del Señor es el domingo
siguiente):
  · Adviento: desde el 4.º domingo antes del 25 de diciembre hasta el 24.
  · Navidad: del 25 de diciembre al Bautismo del Señor.
  · Tiempo ordinario: del lunes siguiente al Bautismo hasta el Martes de Carnaval (víspera del Miércoles
    de Ceniza), y del lunes siguiente a Pentecostés hasta la víspera del Adviento. La semana 34 es la
    que termina con Cristo Rey, y se cuenta hacia atrás.
  · Cuaresma: Miércoles de Ceniza hasta el Jueves Santo por la mañana (el día se trata como Triduo).
  · Triduo Pascual: Jueves Santo al Sábado Santo. Pascua: domingo de Resurrección a Pentecostés.
  · Ciclo de los domingos (A, B, C): el año litúrgico que empieza en el Adviento de 2026 es el B.
  · Año de los días de semana del tiempo ordinario: I si el año civil es impar, II si es par.
"""
import datetime


def pascua(anio):
    """Domingo de Resurrección (calendario gregoriano; algoritmo de Meeus/Jones/Butcher)."""
    a, b, c = anio % 19, anio // 100, anio % 100
    d, e = b // 4, b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    mes = (h + l - 7 * m + 114) // 31
    dia = (h + l - 7 * m + 114) % 31 + 1
    return datetime.date(anio, mes, dia)


def adviento(anio):
    """Primer domingo de Adviento del año civil dado (el domingo 4 semanas antes de Navidad)."""
    navidad = datetime.date(anio, 12, 25)
    # El domingo anterior (o el mismo día si Navidad cae en domingo) es el 4.º de Adviento.
    cuarto = navidad - datetime.timedelta(days=(navidad.weekday() + 1) % 7 or 7)
    return cuarto - datetime.timedelta(days=21)


def bautismo(anio):
    """Bautismo del Señor: el domingo siguiente al 6 de enero."""
    r = datetime.date(anio, 1, 6)
    return r + datetime.timedelta(days=7 - ((r.weekday() + 1) % 7) if (r.weekday() + 1) % 7 else 7)


def ciclo_dominical(d):
    """A, B o C. El año litúrgico cambia en el Adviento: el de Adviento 2025 es A, el de 2026 es B."""
    fin = d.year + 1 if d >= adviento(d.year) else d.year   # año civil en que termina el año litúrgico
    return {1: "A", 2: "B", 0: "C"}[fin % 3]


def info(d):
    r = {"ciclo": "", "anio_ferial": "", "semana": 0}
    p = pascua(d.year)
    ceniza = p - datetime.timedelta(days=46)
    jueves_santo = p - datetime.timedelta(days=3)
    pentecostes = p + datetime.timedelta(days=49)
    adv = adviento(d.year)
    bau = bautismo(d.year)
    domingo = d.weekday() == 6

    if adv <= d < datetime.date(d.year, 12, 25):
        r["tiempo"], r["frase"] = "adviento", "Adviento, tiempo de espera y conversión"
    elif d >= datetime.date(d.year, 12, 25) or d <= bau:
        r["tiempo"], r["frase"] = "navidad", "Tiempo de Navidad"
    elif d < ceniza:
        r["tiempo"] = "ordinario"
        r["semana"] = 1 + ((d - datetime.timedelta(days=(d.weekday() + 1) % 7)) - bau).days // 7
    elif d < jueves_santo:
        r["tiempo"], r["frase"] = "cuaresma", "Cuaresma, camino de conversión hacia la Pascua"
    elif d < p:
        r["tiempo"], r["frase"] = "triduo", "Triduo Pascual"
    elif d <= pentecostes:
        r["tiempo"], r["frase"] = "pascua", "Tiempo pascual"
    else:
        r["tiempo"] = "ordinario"
        domingo_semana = d - datetime.timedelta(days=(d.weekday() + 1) % 7)
        r["semana"] = 35 - (adv - domingo_semana).days // 7

    if r["tiempo"] == "ordinario":
        r["frase"] = "Tiempo ordinario, semana %d" % r["semana"]
        if not domingo:
            r["anio_ferial"] = "I" if d.year % 2 else "II"
    if domingo:
        r["ciclo"] = ciclo_dominical(d)
    return r


def etiqueta_corta(d):
    """Para el aviso de Telegram: «Tiempo de Adviento · Ciclo B» (sin la frase de la tarjeta)."""
    r = info(d)
    nombre = {"adviento": "Tiempo de Adviento", "navidad": "Tiempo de Navidad", "cuaresma": "Tiempo de Cuaresma",
              "triduo": "Triduo Pascual", "pascua": "Tiempo de Pascua"}.get(r["tiempo"]) or r["frase"]
    if r["ciclo"]:
        return "%s · Ciclo %s" % (nombre, r["ciclo"])
    if r["anio_ferial"]:
        return "%s · Año %s" % (nombre, r["anio_ferial"])
    return nombre


def etiqueta(d):
    """Texto corto para la tarjeta: «Adviento, tiempo de espera y conversión · Ciclo B»."""
    r = info(d)
    partes = [r["frase"]]
    if r["ciclo"]:
        partes.append("Ciclo %s" % r["ciclo"])
    elif r["anio_ferial"]:
        partes.append("Año %s" % r["anio_ferial"])
    return " · ".join(partes)


if __name__ == "__main__":
    import sys
    for s in sys.argv[1:] or [datetime.date.today().isoformat()]:
        print(s, "->", etiqueta(datetime.date.fromisoformat(s)))
