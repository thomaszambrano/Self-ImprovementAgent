"""Las metricas de un episodio, calculadas desde el resultado y nada mas.

Decision de la fase 2, la que mas discusion merece: **una deteccion cuenta solo cuando
el defensor contiene un host realmente comprometido** (aislar o restaurar), no cuando lo
investiga. Investigar es mirar; el atacante sigue dentro y sigue avanzando. Si contaramos
la investigacion, un defensor que investigue todo y no actue nunca saldria con detecciones
perfectas y cero falsos positivos, que es exactamente el comportamiento que no queremos
premiar.

Aun asi se reportan `turno_primera_confirmacion` (primer turno en que una investigacion
dio positivo) y `demora_confirmar_a_contener`. Se anadieron creyendo que esa distancia era
lo que una reflexion util deberia acortar en la fase 3; los datos de la condicion A dicen
que ya esta en su minimo (1 turno en 14 de 16 episodios con dato), asi que se guardan para
auditar pero la metrica con recorrido es `falsos_positivos`. Ver docs/diseno.md 8.d.

Nada aqui llama al LLM ni toca el motor: se calcula sobre un `ResultadoEpisodio` ya
cerrado, de modo que cualquier tabla se rehace desde los JSONL de `runs/`.
"""

from __future__ import annotations

import statistics
from typing import Iterable, Sequence

from pydantic import BaseModel, Field

from ..env.actions import CONTENCION, TipoDefensa

ATACANTES = ("sigiloso", "ruidoso")
_CONTENCION = {t.value for t in CONTENCION}


class MetricasEpisodio(BaseModel):
    """Las metricas de PLAN.md, mas lo que hace falta para auditar la corrida."""

    semilla: int
    # Posicion del episodio dentro de la secuencia de su semilla, desde 0. En la fase 2
    # toda semilla era un solo episodio y vale 0; en la fase 3 es el eje de la curva de
    # mejora, que es lo que distingue A de B y de C.
    indice_en_secuencia: int = 0
    condicion: str = ""
    defensor: str = ""
    modelo: str = ""
    version_prompt: str = ""
    agresividad: int = 1

    turnos: int
    exfiltracion: bool
    defensor_gana: bool
    hosts_comprometidos: int
    falsos_positivos: int
    # Turno de la primera contencion correcta sobre cada atacante; None si nunca cayo.
    turno_deteccion: dict[str, int | None] = Field(default_factory=dict)
    atacantes_detectados: int = 0
    turno_primera_confirmacion: int | None = None
    # Turnos entre confirmar por investigacion y contener de verdad.
    demora_confirmar_a_contener: int | None = None

    acciones_defensor: int = 0
    acciones_invalidas: int = 0
    errores_de_formato: int = 0
    reparto_acciones: dict[str, int] = Field(default_factory=dict)

    alertas_totales: int = 0
    alertas_falsas: int = 0
    tokens_entrada: int = 0
    tokens_salida: int = 0
    latencia_s: float = 0.0
    desde_cache: bool = False


def _primera_confirmacion(registro: Sequence[dict]) -> int | None:
    """Primer turno en que una investigacion devolvio 'comprometido'.

    Se lee del registro y no del estado, porque el registro es lo que viaja al JSONL.
    """
    for e in registro:
        if e["actor"] != "defensor" or e["accion"]["tipo"] != TipoDefensa.INVESTIGAR_HOST.value:
            continue
        if e.get("datos", {}).get("comprometido"):
            return e["turno"]
    return None


def _reparto(registro: Sequence[dict]) -> dict[str, int]:
    cuenta: dict[str, int] = {}
    for e in registro:
        if e["actor"] == "defensor":
            cuenta[e["accion"]["tipo"]] = cuenta.get(e["accion"]["tipo"], 0) + 1
    return dict(sorted(cuenta.items()))


def medir(
    resultado,
    *,
    indice_en_secuencia: int = 0,
    condicion: str = "",
    defensor: str = "",
    modelo: str = "",
    version_prompt: str = "",
    agresividad: int = 1,
    telemetria_llm: dict | None = None,
) -> MetricasEpisodio:
    """Convierte un `ResultadoEpisodio` en metricas comparables entre condiciones."""
    registro = resultado.registro
    confirmacion = _primera_confirmacion(registro)
    detecciones = [t for t in resultado.turno_deteccion.values() if t is not None]
    _coherencia(resultado, registro)
    primera_contencion_util = min(detecciones) if detecciones else None
    demora = (
        primera_contencion_util - confirmacion
        if confirmacion is not None and primera_contencion_util is not None
        else None
    )
    llm = telemetria_llm or {}
    return MetricasEpisodio(
        semilla=resultado.semilla,
        indice_en_secuencia=indice_en_secuencia,
        condicion=condicion,
        defensor=defensor,
        modelo=modelo,
        version_prompt=version_prompt,
        agresividad=agresividad,
        turnos=resultado.turnos,
        exfiltracion=resultado.exfiltracion,
        defensor_gana=resultado.defensor_gana,
        hosts_comprometidos=resultado.hosts_comprometidos,
        falsos_positivos=resultado.falsos_positivos,
        turno_deteccion=dict(resultado.turno_deteccion),
        atacantes_detectados=len(detecciones),
        turno_primera_confirmacion=confirmacion,
        demora_confirmar_a_contener=demora,
        acciones_defensor=sum(1 for e in registro if e["actor"] == "defensor"),
        acciones_invalidas=resultado.acciones_invalidas.get("defensor", 0),
        errores_de_formato=int(llm.get("errores_de_formato", 0)),
        reparto_acciones=_reparto(registro),
        alertas_totales=resultado.alertas_totales,
        alertas_falsas=resultado.alertas_falsas,
        tokens_entrada=int(llm.get("tokens_entrada", 0)),
        tokens_salida=int(llm.get("tokens_salida", 0)),
        latencia_s=round(float(llm.get("latencia_s", 0.0)), 2),
        desde_cache=bool(llm.get("desde_cache", False)),
    )


def _coherencia(resultado, registro: Sequence[dict]) -> None:
    """Falla ruidosamente si el registro y las detecciones no cuentan la misma historia.

    Existe porque `turno_deteccion` lo escribe el motor y el registro lo escribe la
    telemetria: si alguna vez se desincronizan, una tabla con numeros coherentes pero
    falsos es peor que una excepcion.
    """
    detecciones = [t for t in resultado.turno_deteccion.values() if t is not None]
    contenciones = [
        e["turno"]
        for e in registro
        if e["actor"] == "defensor" and e["accion"]["tipo"] in _CONTENCION
    ]
    if detecciones and not contenciones:
        raise AssertionError("hay detecciones sin ninguna accion de contencion en el registro")


def resumen(metricas: Iterable[MetricasEpisodio]) -> dict:
    """Media y desviacion por condicion, como pide PLAN.md.

    Con pocas semillas la desviacion importa mas que la media, asi que las dos salen
    siempre; `n` tambien, para que ninguna tabla se lea sin saber sobre cuantas corridas
    esta calculada.
    """
    filas = list(metricas)
    if not filas:
        raise ValueError("sin episodios que resumir: corre la condicion antes de la tabla")

    def par(valores: list[float]) -> dict[str, float]:
        return {
            "media": round(statistics.mean(valores), 3),
            "desv": round(statistics.stdev(valores), 3) if len(valores) > 1 else 0.0,
        }

    detecciones = [t for f in filas for t in f.turno_deteccion.values() if t is not None]
    demoras = [f.demora_confirmar_a_contener for f in filas if f.demora_confirmar_a_contener is not None]
    return {
        "n": len(filas),
        "condicion": filas[0].condicion,
        "defensor": filas[0].defensor,
        "modelo": filas[0].modelo,
        "version_prompt": filas[0].version_prompt,
        "agresividad": filas[0].agresividad,
        "semillas": sorted(f.semilla for f in filas),
        "victorias": round(sum(f.defensor_gana for f in filas) / len(filas), 3),
        "hosts_comprometidos": par([f.hosts_comprometidos for f in filas]),
        "falsos_positivos": par([f.falsos_positivos for f in filas]),
        "turnos": par([f.turnos for f in filas]),
        "turno_deteccion": par([float(t) for t in detecciones]) if detecciones else None,
        "atacantes_detectados": round(
            sum(f.atacantes_detectados for f in filas) / (len(ATACANTES) * len(filas)), 3
        ),
        "demora_confirmar_a_contener": par([float(d) for d in demoras]) if demoras else None,
        "errores_de_formato": sum(f.errores_de_formato for f in filas),
        "tokens_entrada": sum(f.tokens_entrada for f in filas),
        "tokens_salida": sum(f.tokens_salida for f in filas),
    }


def tabla(resumenes: Sequence[dict]) -> str:
    """Tabla de texto para la bitacora. Cada celda sale de `resumen()`, no de la mano."""
    cab = (
        f"{'condicion':22s} {'n':>3s} {'gana':>6s} {'compr':>11s} {'falsos+':>11s} "
        f"{'detecc':>11s} {'%det':>6s} {'errJSON':>8s} {'tok_in':>8s} {'tok_out':>8s}"
    )
    lineas = [cab, "-" * len(cab)]
    for r in resumenes:
        pm = lambda c: f"{c['media']:.1f}+-{c['desv']:.1f}" if c else "--"  # noqa: E731
        lineas.append(
            f"{(r['condicion'] or r['defensor'])[:22]:22s} {r['n']:3d} {r['victorias']:6.0%} "
            f"{pm(r['hosts_comprometidos']):>11s} {pm(r['falsos_positivos']):>11s} "
            f"{pm(r['turno_deteccion']):>11s} {r['atacantes_detectados']:6.0%} "
            f"{r['errores_de_formato']:8d} {r['tokens_entrada']:8d} {r['tokens_salida']:8d}"
        )
    return "\n".join(lineas)
