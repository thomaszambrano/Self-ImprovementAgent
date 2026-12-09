"""Informe grafico del sandbox: SVG a mano, sin dependencias nuevas.

Por que SVG a mano y no matplotlib: anadir una dependencia de graficos pide confirmacion
(CLAUDE.md), el informe se abre en cualquier navegador sin entorno, y al ser texto entra
en el repositorio y se puede versionar y diferenciar como el resto.

Regla que este modulo no rompe: **no dibuja nada que no venga de un episodio corrido**.
Cada funcion recibe datos reales (`ResultadoEpisodio`, las filas de `MetricasEpisodio` de
`runs/` o el JSON de una sonda) y `curva_aprendizaje` levanta una excepcion si la condicion
no tiene episodios, en vez de dibujar una curva plausible. Una condicion con un episodio
por semilla no entra en la curva: su eje seria un punto.

Uso:  PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.report
"""

from __future__ import annotations

import html
import json
import pathlib
from typing import Iterable, Sequence

from ..env.engine import ResultadoEpisodio
from ..env.network import Escenario
from .metrics import MetricasEpisodio
from .stats import pendiente_de_aprendizaje, por_indice, tabla_pendientes

COLORES = {
    "sigiloso": "#5b57c7",
    "ruidoso": "#c25a3a",
    "defensor": "#1f7a73",
    "pasivo": "#8a8f9c",
    "reglas": "#1f7a73",
    "aisla_todo": "#5b57c7",
    # base_reglas lleva el mismo verde que la serie "reglas" de la figura 1; A es gris
    # porque es el control. C no puede repetir el verde: en la figura de la fase 3 saldria
    # junto a base_reglas y las dos barras serian indistinguibles.
    "base_reglas": "#1f7a73",
    "A_sin_memoria": "#8a8f9c",
    "B_memoria_cruda": "#c25a3a",
    "C_reflexion": "#5b57c7",
}
TINTA = "#1d2433"
GRIS = "#6b7280"
REJILLA = "#e3e6ee"


def _color(nombre: str) -> str:
    return COLORES.get(nombre, "#5b57c7")


def _esc(t: object) -> str:
    return html.escape(str(t), quote=True)


def _texto(x: float, y: float, t: object, *, tam: int = 12, color: str = TINTA, anclaje: str = "start", peso: str = "400") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" font-size="{tam}" fill="{color}" '
        f'text-anchor="{anclaje}" font-weight="{peso}" '
        f'font-family="ui-sans-serif,system-ui,sans-serif">{_esc(t)}</text>'
    )


def _marco(ancho: int, alto: int, cuerpo: str, titulo: str, subtitulo: str = "") -> str:
    cab = _texto(0, 16, titulo, tam=15, peso="600")
    if subtitulo:
        cab += _texto(0, 34, subtitulo, tam=12, color=GRIS)
    desplazamiento = 52 if subtitulo else 34
    return (
        f'<svg viewBox="0 0 {ancho} {alto + desplazamiento}" width="100%" '
        f'style="max-width:{ancho}px" role="img" aria-label="{_esc(titulo)}">'
        f"{cab}<g transform=\"translate(0,{desplazamiento})\">{cuerpo}</g></svg>"
    )


def _leyenda(nombres: Iterable[str], x: float, y: float) -> str:
    partes, dx = [], 0.0
    for n in nombres:
        partes.append(
            f'<rect x="{x + dx:.1f}" y="{y - 8:.1f}" width="10" height="10" rx="2" '
            f'fill="{_color(n)}"/>' + _texto(x + dx + 15, y, n, tam=11, color=GRIS)
        )
        dx += 24 + 7.2 * len(n)
    return "".join(partes)


# --- figura 1: la curva de dificultad ---------------------------------------------


def curva_dificultad(datos: dict, banda: tuple[float, float] = (0.30, 0.60)) -> str:
    """Tasa de victoria del defensor contra el nivel de agresividad del atacante.

    `datos` es el JSON que escribe docs/sonda_agresividad.py.
    """
    filas = datos["filas"]
    niveles = [n["nombre"] for n in datos["niveles"]]
    series: dict[str, list[float | None]] = {}
    for f in filas:
        series.setdefault(f["defensor"], [None] * len(niveles))[f["nivel"]] = f["victorias"]

    ancho, alto, m = 680, 318, {"i": 44, "d": 34, "s": 12, "b": 70}
    px, py = ancho - m["i"] - m["d"], alto - m["s"] - m["b"]
    x = lambda i: m["i"] + (px * i / max(1, len(niveles) - 1))  # noqa: E731
    y = lambda v: m["s"] + py * (1 - v)  # noqa: E731

    p = [
        f'<rect x="{m["i"]}" y="{y(banda[1]):.1f}" width="{px}" '
        f'height="{y(banda[0]) - y(banda[1]):.1f}" fill="#1f7a73" opacity="0.08"/>',
        _texto(m["i"] + 6, y(banda[1]) + 14, f"banda de calibracion {banda[0]:.0%}-{banda[1]:.0%}", tam=10, color="#1f7a73"),
    ]
    for v in (0, 0.25, 0.5, 0.75, 1.0):
        p.append(f'<line x1="{m["i"]}" y1="{y(v):.1f}" x2="{ancho - m["d"]}" y2="{y(v):.1f}" stroke="{REJILLA}"/>')
        p.append(_texto(m["i"] - 8, y(v) + 4, f"{v:.0%}", tam=11, color=GRIS, anclaje="end"))
    for i, n in enumerate(niveles):
        p.append(_texto(x(i), alto - m["b"] + 20, n, tam=11, color=GRIS, anclaje="middle"))
    p.append(_texto(ancho / 2, alto - m["b"] + 40, "agresividad del atacante", tam=11, color=GRIS, anclaje="middle"))
    # El primer punto queda pegado a la etiqueta del eje: se ancla a la derecha.

    for nombre, vals in series.items():
        pts = [(x(i), y(v)) for i, v in enumerate(vals) if v is not None]
        c = _color(nombre)
        p.append(
            '<polyline fill="none" stroke-width="2.5" stroke-linejoin="round" '
            f'stroke="{c}" points="{" ".join(f"{a:.1f},{b:.1f}" for a, b in pts)}"/>'
        )
        for i, v in enumerate(vals):
            if v is None:
                continue
            p.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="4.5" fill="#fff" stroke="{c}" stroke-width="2.5"/>')
            dx, anclaje = (4, "start") if i == 0 else (0, "middle")
            p.append(_texto(x(i) + dx, y(v) - 12, f"{v:.0%}", tam=10, color=c, anclaje=anclaje, peso="600"))
    p.append(_leyenda(series, m["i"], alto - 4))

    return _marco(
        ancho,
        alto + 6,
        "".join(p),
        "Dificultad: que le hace la agresividad del atacante a cada defensor",
        f'{datos["semillas"]} semillas por punto · escenario {datos["escenario"]}',
    )


# --- figura 2: la linea de tiempo de un episodio ------------------------------------


def linea_de_tiempo(resultado: ResultadoEpisodio, escenario: Escenario) -> str:
    """Un episodio, turno a turno: quien toco que host y cuando lo vio el defensor."""
    hosts = [h.id for s in escenario.subredes for h in escenario.hosts_de(s)]
    fila = {h: i for i, h in enumerate(hosts)}
    turnos = max(1, resultado.turnos)

    ancho, m = 680, {"i": 152, "d": 12, "s": 24, "b": 58}
    paso = 17
    alto = m["s"] + paso * len(hosts) + m["b"]
    px = ancho - m["i"] - m["d"]
    x = lambda t: m["i"] + px * (t - 0.5) / turnos  # noqa: E731
    y = lambda h: m["s"] + paso * fila[h] + paso / 2  # noqa: E731

    p = []
    for s_id in escenario.subredes:
        ids = [h.id for h in escenario.hosts_de(s_id)]
        y0 = m["s"] + paso * fila[ids[0]]
        p.append(f'<rect x="0" y="{y0}" width="{ancho}" height="{paso * len(ids)}" fill="{_color(s_id)}" opacity="0.04"/>')
        p.append(_texto(0, y0 + 12, s_id, tam=10, color=GRIS, peso="600"))
    for h in hosts:
        p.append(f'<line x1="{m["i"]}" y1="{y(h):.1f}" x2="{ancho - m["d"]}" y2="{y(h):.1f}" stroke="{REJILLA}"/>')
        etiqueta = h + (" *" if escenario.host(h).datos_sensibles else "")
        p.append(_texto(m["i"] - 8, y(h) + 4, etiqueta, tam=10, color=TINTA, anclaje="end"))

    for t in range(0, turnos + 1, max(1, turnos // 10)):
        if t:
            p.append(f'<line x1="{x(t + 0.5):.1f}" y1="{m["s"]}" x2="{x(t + 0.5):.1f}" y2="{alto - m["b"]}" stroke="{REJILLA}"/>')
        p.append(_texto(x(t + 0.5), alto - m["b"] + 16, t, tam=10, color=GRIS, anclaje="middle"))
    p.append(_texto((m["i"] + ancho) / 2, alto - m["b"] + 36, "turno", tam=11, color=GRIS, anclaje="middle"))

    for a, turno in resultado.turno_deteccion.items():
        if turno is None:
            continue
        p.append(
            f'<line x1="{x(turno):.1f}" y1="{m["s"]}" x2="{x(turno):.1f}" y2="{alto - m["b"]}" '
            f'stroke="{_color(a)}" stroke-width="1.5" stroke-dasharray="3 3"/>'
            + _texto(x(turno), m["s"] - 6, f"visto: {a}", tam=9, color=_color(a), anclaje="middle")
        )

    for e in resultado.registro:
        objetivo = e["accion"].get("destino") or e["accion"].get("objetivo")
        if objetivo not in fila:
            continue
        cx, cy, actor = x(e["turno"]), y(objetivo), e["actor"]
        c = _color(actor)
        if actor == "defensor":
            p.append(
                f'<rect x="{cx - 3.5:.1f}" y="{cy - 3.5:.1f}" width="7" height="7" rx="1.5" '
                f'fill="{c if e["exito"] else "#fff"}" stroke="{c}" stroke-width="1.4"/>'
            )
        else:
            p.append(
                f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="3.6" '
                f'fill="{c if e["exito"] else "none"}" stroke="{c}" stroke-width="1.4" '
                f'opacity="{1 if e["exito"] else 0.55}"/>'
            )
        p.append(f'<title>t{e["turno"]} {actor}: {_esc(e["accion"]["tipo"])} {_esc(objetivo)} - {_esc(e["detalle"])}</title>')

    p.append(_leyenda(("sigiloso", "ruidoso", "defensor"), m["i"], alto - 4))
    final = "el defensor aguanta" if resultado.defensor_gana else f"exfiltro {resultado.atacante_exfiltro}"
    return _marco(
        ancho,
        alto + 6,
        "".join(p),
        "Un episodio turno a turno",
        f"semilla {resultado.semilla} · {resultado.turnos} turnos · {final} · "
        f"relleno = accion con exito, hueco = intento fallido · * = datos sensibles",
    )


# --- figura 3: el estado final de la red --------------------------------------------


def mapa_red(resultado: ResultadoEpisodio, escenario: Escenario) -> str:
    """La red al cerrar el episodio: que quedo en manos del atacante."""
    comprometidos = set(resultado.hosts_comprometidos_ids)
    subredes = list(escenario.subredes)
    cw, ch, hpad = 196, 34, 10
    columnas = [[h.id for h in escenario.hosts_de(s)] for s in subredes]
    ancho = 24 + len(subredes) * (cw + hpad)
    alto = 40 + ch * max(len(c) for c in columnas) + 30

    p = []
    for i, (s_id, ids) in enumerate(zip(subredes, columnas)):
        x0 = 12 + i * (cw + hpad)
        p.append(
            f'<rect x="{x0}" y="4" width="{cw}" height="{alto - 34}" rx="10" '
            f'fill="{_color(s_id)}" opacity="0.05"/>'
            + _texto(x0 + 12, 26, s_id, tam=12, peso="600")
            + _texto(x0 + cw - 12, 26, f"{len(ids)} hosts", tam=10, color=GRIS, anclaje="end")
        )
        for j, h in enumerate(ids):
            y0 = 38 + j * ch
            caido = h in comprometidos
            sensible = escenario.host(h).datos_sensibles
            trazo = 'stroke-dasharray="4 3" ' if sensible and not caido else ""
            p.append(
                f'<rect x="{x0 + 12}" y="{y0}" width="{cw - 24}" height="{ch - 8}" rx="6" '
                f'fill="{"#fdecea" if caido else "#f4f6fb"}" '
                f'stroke="{"#c25a3a" if caido else REJILLA}" stroke-width="{2 if caido else 1}" '
                f"{trazo}/>"
                + _texto(x0 + 22, y0 + 17, h, tam=11, color="#8c2f16" if caido else TINTA, peso="600" if caido else "400")
                + _texto(
                    x0 + cw - 22,
                    y0 + 17,
                    ("comprometido" if caido else "limpio") + (" *" if sensible else ""),
                    tam=9,
                    color="#8c2f16" if caido else GRIS,
                    anclaje="end",
                )
            )
    return _marco(
        ancho,
        alto,
        "".join(p),
        "La red al final del episodio",
        f"{len(comprometidos)} de {len(escenario.hosts)} hosts comprometidos · "
        f"{resultado.falsos_positivos} falsos positivos · * = datos sensibles",
    )


# --- figura 4: la curva de aprendizaje A/B/C (fases 3 y 4) ---------------------------


def curva_aprendizaje(
    por_condicion: dict[str, Sequence[MetricasEpisodio]],
    metrica: str = "deteccion_sigiloso_censurada",
) -> str:
    """La metrica contra el indice del episodio, una linea por condicion.

    Esta es la figura de la hipotesis: si la reflexion sirve, la linea de C baja mas
    rapido que las de A y B. Cada punto es la media **entre semillas** en ese indice, con
    una banda de una desviacion entre semillas; la dispersion dentro de una semilla no se
    dibuja porque sus episodios no son independientes (la memoria se acumula de uno al
    siguiente).

    Levanta ValueError si alguna condicion viene vacia: sin episodios corridos no hay
    curva que dibujar, y una curva inventada no es un resultado (CLAUDE.md).
    """
    vacias = [c for c, eps in por_condicion.items() if not eps]
    if not por_condicion or vacias:
        raise ValueError(
            "sin episodios para " + (", ".join(vacias) or "ninguna condicion")
            + ": corre la secuencia antes de graficar (fases 3 y 4)"
        )

    series = {c: por_indice(filas, metrica) for c, filas in por_condicion.items()}
    n = max(max(pts) for pts in series.values()) + 1
    techo = max(med + dsv for pts in series.values() for med, dsv, _ in pts.values()) or 1.0
    una_semilla = {c for c, pts in series.items() if max(k for _, _, k in pts.values()) < 2}

    ancho, alto, m = 680, 318, {"i": 44, "d": 20, "s": 12, "b": 70}
    px, py = ancho - m["i"] - m["d"], alto - m["s"] - m["b"]
    x = lambda i: m["i"] + (px * i / max(1, n - 1))  # noqa: E731
    y = lambda v: m["s"] + py * (1 - min(v, techo) / techo)  # noqa: E731

    p = []
    for k in range(5):
        v = techo * k / 4
        p.append(f'<line x1="{m["i"]}" y1="{y(v):.1f}" x2="{ancho - m["d"]}" y2="{y(v):.1f}" stroke="{REJILLA}"/>')
        p.append(_texto(m["i"] - 8, y(v) + 4, f"{v:.1f}", tam=11, color=GRIS, anclaje="end"))
    for i in range(n):
        p.append(_texto(x(i), alto - m["b"] + 18, i + 1, tam=10, color=GRIS, anclaje="middle"))
    p.append(_texto(ancho / 2, alto - m["b"] + 38, "episodio de la secuencia", tam=11, color=GRIS, anclaje="middle"))
    for c, pts in series.items():
        idx = sorted(pts)
        # La banda primero, para que las lineas queden encima y se puedan seguir.
        if any(pts[i][1] for i in idx):
            arriba = " ".join(f"{x(i):.1f},{y(pts[i][0] + pts[i][1]):.1f}" for i in idx)
            abajo = " ".join(f"{x(i):.1f},{y(max(0.0, pts[i][0] - pts[i][1])):.1f}" for i in reversed(idx))
            p.append(f'<polygon fill="{_color(c)}" fill-opacity="0.11" points="{arriba} {abajo}"/>')
        p.append(
            '<polyline fill="none" stroke-width="2.5" stroke-linejoin="round" '
            f'stroke="{_color(c)}" points="{" ".join(f"{x(i):.1f},{y(pts[i][0]):.1f}" for i in idx)}"/>'
        )
    p.append(_leyenda(series, m["i"], alto - 4))
    pie = "media entre semillas, banda de una desviacion entre semillas"
    if una_semilla:
        pie += f" · {', '.join(sorted(una_semilla))}: una sola semilla, sin banda"
    return _marco(ancho, alto + 6, "".join(p), f"Aprendizaje: {metrica} por episodio", pie)


# --- la pagina ----------------------------------------------------------------------

_ESTILO = """
:root{color-scheme:light}
body{margin:0;background:#fbfbfd;color:#1d2433;
 font:400 15px/1.6 ui-sans-serif,system-ui,-apple-system,sans-serif}
main{max-width:760px;margin:0 auto;padding:40px 20px 72px}
h1{font-size:25px;margin:0 0 4px;letter-spacing:-.01em}
.sub{color:#6b7280;font-size:13px;margin:0 0 32px}
section{background:#fff;border:1px solid #e9ebf2;border-radius:12px;padding:20px;margin:0 0 20px}
section > p{color:#4b5563;font-size:13.5px;margin:14px 0 0}
.falta{border-style:dashed;background:#fcfcfe;color:#6b7280}
.falta h2{font-size:15px;margin:0 0 8px;color:#1d2433}
table{border-collapse:collapse;width:100%;font-size:13px;margin-top:14px}
th,td{text-align:right;padding:5px 8px;border-bottom:1px solid #eef0f6}
th:first-child,td:first-child,th:nth-child(2),td:nth-child(2){text-align:left}
th{color:#6b7280;font-weight:600}
code{background:#f3f4f8;padding:1px 5px;border-radius:4px;font-size:12.5px}
"""


# --- figura 5: las lineas base de la fase 2 -----------------------------------------


def comparacion_defensores(resumenes: Sequence[dict]) -> str:
    """Barras por metrica para comparar condiciones ya corridas.

    Recibe la salida de `eval.metrics.resumen()`, una por condicion, y dibuja cuatro
    paneles con barra de error de una desviacion. Las metricas donde menos es mejor se
    marcan con una flecha hacia abajo, porque en esta tabla conviven las dos direcciones
    y leerlas al reves es el error facil.

    Levanta ValueError si no hay nada que comparar: la figura nunca se inventa una barra.
    """
    if not resumenes:
        raise ValueError("sin condiciones que comparar: corre los experimentos primero")
    enes = {r["n"] for r in resumenes}
    desigual = len(enes) > 1

    paneles = [
        ("victorias", "defensor gana", "{:.0%}", True, None),
        ("hosts_comprometidos", "hosts comprometidos", "{:.1f}", False, None),
        ("falsos_positivos", "falsos positivos", "{:.1f}", False, None),
        # La metrica principal del protocolo: el sigiloso, censurado en el tope de turnos.
        # `turno_deteccion` entero es un dict por atacante, asi que no vale como panel.
        ("principal", "1a deteccion del sigiloso", "{:.1f}", False, None),
    ]
    # La etiqueta es el nombre del experimento, no la condicion: base_reglas y
    # A_sin_memoria son los dos "sin_memoria" y se confundirian.
    nombres = [r.get("etiqueta") or r["condicion"] for r in resumenes]

    ancho, alto_p, m = 680, 150, {"i": 150, "d": 56, "s": 26, "b": 10}
    px = ancho - m["i"] - m["d"]
    p, y0 = [], 0.0

    for clave, titulo, formato, mas_es_mejor, _ in paneles:
        vals, desvs = [], []
        for r in resumenes:
            v = r[clave]
            if isinstance(v, dict):
                vals.append(v["media"]); desvs.append(v["desv"])
            elif v is None:
                vals.append(None); desvs.append(0.0)
            else:
                vals.append(float(v)); desvs.append(0.0)
        tope = max([v + d for v, d in zip(vals, desvs) if v is not None] or [1.0]) or 1.0
        flecha = "" if mas_es_mejor else "  (menos es mejor)"
        p.append(_texto(0, y0 + 14, titulo + flecha, tam=12, peso="600"))
        alto_barra = min(26.0, (alto_p - 30) / max(1, len(resumenes)) - 8)
        for i, (nombre, v, d) in enumerate(zip(nombres, vals, desvs)):
            yb = y0 + 28 + i * (alto_barra + 8)
            p.append(_texto(m["i"] - 10, yb + alto_barra * 0.7, nombre, tam=11,
                            color=GRIS, anclaje="end"))
            if v is None:
                p.append(_texto(m["i"] + 4, yb + alto_barra * 0.7, "sin dato", tam=11, color=GRIS))
                continue
            w = px * v / tope
            c = _color(nombre)
            p.append(f'<rect x="{m["i"]}" y="{yb:.1f}" width="{max(1.0, w):.1f}" '
                     f'height="{alto_barra:.1f}" rx="3" fill="{c}" opacity="0.85"/>')
            if d > 0:
                xa, xb = m["i"] + px * max(0.0, v - d) / tope, m["i"] + px * (v + d) / tope
                yc = yb + alto_barra / 2
                p.append(f'<line x1="{xa:.1f}" y1="{yc:.1f}" x2="{xb:.1f}" y2="{yc:.1f}" '
                         f'stroke="{TINTA}" stroke-width="1.2" opacity="0.55"/>')
                for xe in (xa, xb):
                    p.append(f'<line x1="{xe:.1f}" y1="{yc - 4:.1f}" x2="{xe:.1f}" '
                             f'y2="{yc + 4:.1f}" stroke="{TINTA}" stroke-width="1.2" opacity="0.55"/>')
            etiqueta = formato.format(v) + (f" +-{formato.format(d)}" if d > 0 else "")
            p.append(_texto(m["i"] + max(1.0, w) + 7, yb + alto_barra * 0.72, etiqueta,
                            tam=11, color=TINTA, peso="600"))
        y0 += alto_p

    if desigual:
        # Comparar n distintos sesga la lectura, asi que se dice cuantas tiene cada una
        # en vez de un numero unico que seria falso.
        detalle = ", ".join(f'{r.get("etiqueta") or r["condicion"]}: {r["n"]}' for r in resumenes)
        sub = f"ATENCION: distinto numero de semillas por condicion ({detalle})"
    else:
        sem = resumenes[0].get("semillas") or []
        sub = (f'{resumenes[0]["n"]} semillas por condicion'
               + (f' ({min(sem)}-{max(sem)})' if sem else ""))
    return _marco(ancho, int(y0) + 8, f'<g>{"".join(p)}</g>',
                  "Lineas base de la fase 2, metrica por metrica", sub)


def _tabla(filas: list[dict], columnas: list[tuple[str, str, str]]) -> str:
    cab = "".join(f"<th>{_esc(t)}</th>" for _, t, _ in columnas)
    cuerpo = "".join(
        "<tr>" + "".join(f"<td>{_esc(fmt.format(f[k]) if f.get(k) is not None else '--')}</td>" for k, _, fmt in columnas) + "</tr>"
        for f in filas
    )
    return f"<table><thead><tr>{cab}</tr></thead><tbody>{cuerpo}</tbody></table>"


def pagina(titulo: str, subtitulo: str, bloques: list[str]) -> str:
    return (
        f"<!DOCTYPE html>\n<html lang=\"es\"><head><meta charset=\"utf-8\">"
        f'<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_esc(titulo)}</title><style>{_ESTILO}</style></head><body><main>"
        f"<h1>{_esc(titulo)}</h1><p class=\"sub\">{_esc(subtitulo)}</p>"
        + "".join(bloques)
        + "</main></body></html>\n"
    )


def _seccion(svg: str, nota: str = "") -> str:
    return f"<section>{svg}" + (f"<p>{nota}</p>" if nota else "") + "</section>"


def _pendiente(titulo: str, cuerpo: str) -> str:
    return f'<section class="falta"><h2>{_esc(titulo)}</h2><p>{cuerpo}</p></section>'


def informe(
    datos_agresividad: dict,
    episodio: ResultadoEpisodio,
    escenario: Escenario,
    aprendizaje: dict[str, Sequence[MetricasEpisodio]] | None = None,
    lineas_base: Sequence[dict] | None = None,
) -> str:
    """Arma la pagina entera a partir de datos corridos."""
    bloques = [
        _seccion(
            curva_dificultad(datos_agresividad),
            "La agresividad es un eje de dificultad, no una mejora del atacante: subirla "
            "mueve la tasa de victoria y por eso hay que volver a medir la banda de "
            "calibracion en cada nivel. Dentro de una comparacion A/B/C el nivel se queda "
            "fijo en las tres condiciones.",
        ),
        _seccion(
            _tabla(
                sorted(datos_agresividad["filas"], key=lambda f: (f["nivel"], f["defensor"])),
                [
                    ("nombre_nivel", "nivel", "{}"),
                    ("defensor", "defensor", "{}"),
                    ("victorias", "gana", "{:.0%}"),
                    ("turnos", "turnos", "{:.1f}"),
                    ("comprometidos", "compr.", "{:.1f}"),
                    ("falsos_pos", "falsos +", "{:.1f}"),
                    ("deteccion", "deteccion", "{:.1f}"),
                    ("detectados", "% det.", "{:.0%}"),
                ],
            ),
            f'Medido con <code>docs/sonda_agresividad.py</code> sobre '
            f'{datos_agresividad["semillas"]} semillas por celda.',
        ),
        _seccion(linea_de_tiempo(episodio, escenario)),
        _seccion(mapa_red(episodio, escenario)),
    ]
    if lineas_base:
        bloques.append(
            _seccion(
                comparacion_defensores(lineas_base),
                "Las dos lineas base de la fase 2 sobre la misma lista de semillas, el "
                "mismo escenario y el mismo nivel de agresividad. El defensor por reglas "
                "es el suelo: no es el objetivo a batir, es la referencia que dice si el "
                "LLM esta jugando o adivinando. Barra de error: una desviacion.",
            )
        )
    else:
        bloques.append(
            _pendiente(
                "Lineas base de la fase 2",
                "No hay JSONL en <code>runs/</code> para las dos lineas base. Correlas con "
                "<code>-m sandbox2v1.runner.episode --config configs/experiments/"
                "base_reglas.yaml</code> y con <code>A_sin_memoria.yaml</code>.",
            )
        )
    if aprendizaje:
        bloques.append(
            _seccion(
                curva_aprendizaje(aprendizaje),
                "La metrica principal esta preregistrada en <code>docs/protocolo.md</code>: "
                "turnos hasta la primera deteccion correcta del atacante sigiloso, censurada "
                "en 40 cuando no ocurre. Si la reflexion sirve, la linea de C baja a lo largo "
                "de la secuencia y las de A y B no. El eje son episodios de una misma semilla, "
                "asi que solo A y B comparten que su episodio 5 no sabe nada del 4.",
            )
        )
        tabla_q = tabla_pendientes(
            [
                pendiente_de_aprendizaje(filas, "deteccion_sigiloso_censurada", condicion=c)
                for c, filas in aprendizaje.items()
                if len({m.indice_en_secuencia for m in filas}) > 1
            ]
        )
        if tabla_q != "sin pendientes":
            bloques.append(
                _seccion(
                    f"<pre>{_esc(tabla_q)}</pre>",
                    "La pendiente que pide el protocolo: una recta por semilla y la media de "
                    "esas pendientes, no una recta sobre todos los episodios juntos. La p sale "
                    "de la permutacion de signos sobre esas pendientes.",
                )
            )
    else:
        bloques.append(
            _pendiente(
                "Curva de aprendizaje A contra B contra C",
                "Todavia no hay secuencias corridas en <code>runs/</code> para mas de una "
                "condicion. La figura y la pendiente ya existen "
                "(<code>curva_aprendizaje()</code> y <code>stats.pendiente_de_aprendizaje()</code>) "
                "y levantan una excepcion si una condicion viene vacia, para que ninguna version "
                "de este informe muestre una curva que no salio de episodios corridos.",
            )
        )
    return pagina(
        "Sandbox 2v1 · informe grafico",
        f'escenario {datos_agresividad["escenario"]} · generado desde runs/, sin cifras a mano',
        bloques,
    )


def main() -> None:
    from ..agents.baseline_defenders import DefensorPorReglas
    from ..agents.scripted_attackers import preparar
    from ..env.engine import Motor
    from ..env.network import RAIZ, cargar_escenario
    from ..runner.episode import cargar_metricas
    from .metrics import resumen

    sondas = sorted((RAIZ / "runs").glob("agresividad_*.json"))
    if not sondas:
        raise SystemExit(
            "falta la medicion: corre PYTHONPATH=src .venv/bin/python docs/sonda_agresividad.py 200"
        )
    ruta = max(sondas, key=lambda p: int(p.stem.split("_")[1]))
    datos = json.loads(ruta.read_text(encoding="utf-8"))

    base = cargar_escenario()
    # Un episodio concreto para las figuras 2 y 3: semilla fija y nivel normal, el mismo
    # que quedo calibrado en la fase 1.
    esc, atacantes = preparar(base, 7, agresividad=1)
    episodio = Motor(esc, 7, atacantes, DefensorPorReglas(esc)).correr()

    # Lineas base de la fase 2: solo si existen sus JSONL. Si no, la seccion sale
    # marcada como pendiente; nunca se dibuja una barra sin episodios detras.
    lineas_base = []
    for nombre in ("base_reglas", "A_sin_memoria"):
        filas = cargar_metricas(nombre)
        if not filas:
            continue
        r = resumen(filas)
        r["etiqueta"] = nombre
        lineas_base.append(r)

    # Curva de aprendizaje: las condiciones que tengan secuencias de verdad en runs/.
    # Una condicion con un episodio por semilla no tiene curva (el eje seria un punto) y
    # se queda fuera; con menos de dos condiciones la seccion sale marcada como pendiente.
    aprendizaje = {}
    for nombre in ("A_sin_memoria", "B_memoria_cruda", "C_reflexion"):
        filas = cargar_metricas(nombre)
        if len({m.indice_en_secuencia for m in filas}) > 1:
            aprendizaje[nombre] = filas

    salida = RAIZ / "runs" / "informe.html"
    salida.write_text(
        informe(datos, episodio, esc, aprendizaje=aprendizaje or None, lineas_base=lineas_base),
        encoding="utf-8",
    )
    cuales = ", ".join(r["etiqueta"] for r in lineas_base) or "ninguna"
    curvas = ", ".join(aprendizaje) or "ninguna"
    print(f"{salida.relative_to(RAIZ)} · desde {ruta.relative_to(RAIZ)}, 1 episodio "
          f"(semilla 7), lineas base: {cuales} · curva: {curvas}")


if __name__ == "__main__":
    main()
