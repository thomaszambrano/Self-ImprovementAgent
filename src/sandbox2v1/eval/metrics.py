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
que ya esta en su minimo (1 turno en 14 de 16 episodios con dato), asi que se guardan solo
con fines de auditoria. Ver docs/diseno.md 8.d.

**La metrica principal no se elige aqui.** Esta preregistrada en docs/protocolo.md desde la
fase 0: turnos hasta la primera deteccion correcta del atacante sigiloso, censurada en el
tope de turnos cuando no ocurre. Elegirla despues de ver los datos seria escoger el
analisis que conviene, y un preregistro existe justamente como defensa contra eso. En las
notas de la fase 2 se llamo "metrica con recorrido" a `falsos_positivos` porque es la que
tiene mas rango; eso sigue siendo cierto y no la convierte en la metrica de la hipotesis.

Nada aqui llama al LLM ni toca el motor: se calcula sobre un `ResultadoEpisodio` ya
cerrado, de modo que cualquier tabla se rehace desde los JSONL de `runs/`.
"""

from __future__ import annotations

import statistics
from typing import Iterable, Sequence

from pydantic import BaseModel, Field

from ..env.actions import CONTENCION, TipoDefensa

ATACANTES = ("sigiloso", "ruidoso")
# La metrica principal esta preregistrada en docs/protocolo.md: turnos hasta la primera
# deteccion correcta del atacante **sigiloso**. El ruidoso se detecta casi siempre por
# volumen de alertas, asi que ahi una leccion pasada no cambia la decision. El protocolo
# tambien fija la via de escape: si el sigiloso resultara indetectable en todas las
# condiciones no habria margen que medir y pasaria a ser hosts_comprometidos. Los datos
# de la fase 2 dicen que no es el caso (5 % de censura en A), asi que sigue siendo esta.
METRICA_PRINCIPAL = "sigiloso"
# Tope de turnos del escenario, que es el valor con el que se censura una deteccion que
# nunca ocurrio. Coincide con `turnos_maximos` de configs/scenarios/red_10_hosts.yaml.
TOPE_TURNOS = 40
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

    @property
    def deteccion_sigiloso_censurada(self) -> int:
        """La metrica principal del protocolo, ya lista para restar semilla a semilla.

        Es un campo calculado y no uno guardado porque el JSONL tiene que conservar la
        verdad cruda: `None` significa "no se detecto", y censurar en el tope es una
        decision de analisis que esta escrita en docs/protocolo.md. Guardar 40 en el
        JSONL haria imposible distinguir despues un 40 real de un nunca.
        """
        t = self.turno_deteccion.get(METRICA_PRINCIPAL)
        return TOPE_TURNOS if t is None else t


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


def resumen(metricas: Iterable[MetricasEpisodio], *, tope_turnos: int = TOPE_TURNOS) -> dict:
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

    # Deteccion por atacante y **censurada**, como pide docs/protocolo.md: si nunca se
    # detecta, se registra el tope de turnos y se reporta aparte el porcentaje censurado.
    # Promediar solo los episodios con deteccion premiaba fallar: un defensor que detecta
    # al sigiloso 2 veces de 10, pero rapido, salia con mejor media que uno que lo detecta
    # siempre. Y promediar los dos atacantes juntos escondia la metrica principal, que es
    # el sigiloso: el ruidoso se detecta casi siempre por volumen de alertas.
    deteccion = {}
    for a in ATACANTES:
        crudos = [f.turno_deteccion.get(a) for f in filas]
        censurados = [x for x in crudos if x is None]
        valores = [float(tope_turnos if x is None else x) for x in crudos]
        deteccion[a] = {
            **par(valores),
            "censura": round(len(censurados) / len(crudos), 3),
            "tope": tope_turnos,
        }

    # La desviacion entre semillas, que es la que vale para comparar condiciones. Dentro
    # de una secuencia los episodios comparten memoria y no son independientes, asi que
    # su desviacion mide variacion interna, no variabilidad entre corridas.
    def entre_semillas(campo: str) -> dict[str, float]:
        por_semilla: dict[int, list[float]] = {}
        for f in filas:
            por_semilla.setdefault(f.semilla, []).append(float(getattr(f, campo)))
        medias = [statistics.mean(v) for v in por_semilla.values()]
        return par(medias)

    principal = deteccion[METRICA_PRINCIPAL]
    demoras = [f.demora_confirmar_a_contener for f in filas if f.demora_confirmar_a_contener is not None]
    return {
        "n": len(filas),
        "n_semillas": len({f.semilla for f in filas}),
        "episodios_por_semilla": round(len(filas) / len({f.semilla for f in filas}), 2),
        "principal": {"atacante": METRICA_PRINCIPAL, **principal},
        "entre_semillas": {
            c: entre_semillas(c)
            for c in ("hosts_comprometidos", "falsos_positivos", "turnos")
        },
        "condicion": filas[0].condicion,
        "defensor": filas[0].defensor,
        "modelo": filas[0].modelo,
        "version_prompt": filas[0].version_prompt,
        "agresividad": filas[0].agresividad,
        "semillas": sorted({f.semilla for f in filas}),
        "victorias": round(sum(f.defensor_gana for f in filas) / len(filas), 3),
        "hosts_comprometidos": par([f.hosts_comprometidos for f in filas]),
        "falsos_positivos": par([f.falsos_positivos for f in filas]),
        "turnos": par([f.turnos for f in filas]),
        "turno_deteccion": deteccion,
        "atacantes_detectados": round(
            sum(f.atacantes_detectados for f in filas) / (len(ATACANTES) * len(filas)), 3
        ),
        "demora_confirmar_a_contener": par([float(d) for d in demoras]) if demoras else None,
        "errores_de_formato": sum(f.errores_de_formato for f in filas),
        "tokens_entrada": sum(f.tokens_entrada for f in filas),
        "tokens_salida": sum(f.tokens_salida for f in filas),
    }


def tabla(resumenes: Sequence[dict]) -> str:
    """Tabla de texto para la bitacora. Cada celda sale de `resumen()`, no de la mano.

    La columna `sigiloso` es la metrica principal del protocolo, ya censurada en el tope
    de turnos, con el porcentaje censurado al lado: sin ese porcentaje la media no se
    puede leer. La desviacion de `compr` y `falsos+` es **entre semillas**, no entre
    episodios, porque los episodios de una secuencia comparten memoria.
    """
    cab = (
        f"{'condicion':22s} {'n':>3s} {'sem':>4s} {'gana':>6s} {'sigiloso':>12s} {'cens':>5s} "
        f"{'ruidoso':>12s} {'compr':>11s} {'falsos+':>11s} {'errJSON':>8s} "
        f"{'tok_in':>8s} {'tok_out':>8s}"
    )
    lineas = [cab, "-" * len(cab)]
    for r in resumenes:
        pm = lambda c: f"{c['media']:.1f}+-{c['desv']:.1f}" if c else "--"  # noqa: E731
        det = r["turno_deteccion"]
        entre = r.get("entre_semillas") or {}
        lineas.append(
            f"{(r['condicion'] or r['defensor'])[:22]:22s} {r['n']:3d} "
            f"{r.get('n_semillas', 0):4d} {r['victorias']:6.0%} "
            f"{pm(det['sigiloso']):>12s} {det['sigiloso']['censura']:5.0%} "
            f"{pm(det['ruidoso']):>12s} "
            f"{pm(entre.get('hosts_comprometidos') or r['hosts_comprometidos']):>11s} "
            f"{pm(entre.get('falsos_positivos') or r['falsos_positivos']):>11s} "
            f"{r['errores_de_formato']:8d} {r['tokens_entrada']:8d} {r['tokens_salida']:8d}"
        )
    por_semilla = {r.get("episodios_por_semilla") for r in resumenes}
    if por_semilla - {1, 1.0, None}:
        lineas.append("compr y falsos+: desviacion entre semillas (los episodios de una "
                      "secuencia no son independientes).")
    return "\n".join(lineas)
