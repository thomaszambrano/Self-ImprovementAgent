"""Comparacion estadistica entre condiciones, emparejada por semilla (fase 4, paso 3).

Las tres condiciones corren las mismas semillas, con los mismos atacantes y la misma red.
Eso hace que las observaciones esten **emparejadas**: para cada semilla hay un valor de A,
uno de B y uno de C, y la variabilidad entre semillas (que es enorme: en la fase 2 los
falsos positivos iban de 6 a 29 segun la semilla) se cancela al restar. Comparar medias
sin emparejar tiraria a la basura justo esa ventaja del diseno.

La prueba es una **permutacion de signos exacta**: bajo la hipotesis nula de que la
condicion no cambia nada, el signo de cada diferencia por semilla es intercambiable, asi
que se enumeran las 2^n asignaciones de signos y se cuenta en cuantas la media absoluta
iguala o supera la observada. No supone normalidad ni varianzas iguales, y con pocas
semillas es exacta en vez de aproximada.

El limite que importa antes de gastar tokens: con n semillas, la p bilateral mas pequena
que esta prueba puede dar es 2/2^n (el caso en que todas las diferencias apuntan al mismo
lado). Con 5 semillas eso es 0,0625, **por encima de 0,05**: ninguna cantidad de episodios
lo arregla, el techo lo pone el numero de semillas. Hacen falta 6 para poder bajar de
0,05 y 7 u 8 para tener algo de margen. `p_minima_alcanzable` esta aqui para decidir la
rejilla antes de correrla, no despues.

No hay dependencias nuevas: todo es `statistics` y `itertools` de la biblioteca estandar.
"""

from __future__ import annotations

import statistics
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from itertools import product

from .metrics import MetricasEpisodio

# Metricas donde menos es mejor. Importa para leer el signo de la diferencia sin
# equivocarse, y para que la tabla diga "mejor" en la direccion correcta.
MENOS_ES_MEJOR = frozenset(
    {
        "deteccion_sigiloso_censurada",
        "hosts_comprometidos",
        "falsos_positivos",
        "turnos",
        "acciones_invalidas",
        "errores_de_formato",
        "alertas_falsas",
        "tokens_entrada",
        "tokens_salida",
    }
)


def agregar_por_semilla(
    filas: Iterable[MetricasEpisodio], metrica: str, *, desde: int = 0
) -> dict[int, float]:
    """Un numero por semilla: la media de `metrica` en sus episodios.

    `desde` descarta los primeros episodios de cada secuencia. Sirve para medir el
    regimen "ya aprendido": en C el episodio 0 corre con la memoria vacia y es por
    construccion identico a A, asi que incluirlo diluye cualquier efecto. Que `desde`
    sea una decision explicita y no un valor por defecto escondido es a proposito:
    cambiarlo despues de ver los resultados seria elegir el analisis que conviene.
    """
    por_semilla: dict[int, list[float]] = {}
    for m in filas:
        if m.indice_en_secuencia < desde:
            continue
        por_semilla.setdefault(m.semilla, []).append(float(getattr(m, metrica)))
    return {s: statistics.fmean(v) for s, v in sorted(por_semilla.items()) if v}


def emparejar(
    izquierda: dict[int, float], derecha: dict[int, float]
) -> tuple[list[int], list[float]]:
    """Semillas presentes en las dos condiciones, y la diferencia izquierda - derecha.

    Las semillas que solo estan en una condicion se descartan: emparejar con una media
    ajena rompe justo lo que hace valido el diseno. Quien llama se encarga de avisar.
    """
    comunes = sorted(set(izquierda) & set(derecha))
    return comunes, [izquierda[s] - derecha[s] for s in comunes]


def p_minima_alcanzable(n: int) -> float:
    """La p bilateral mas pequena que la permutacion de signos puede dar con n semillas."""
    if n <= 0:
        return 1.0
    return min(1.0, 2.0 / (2**n))


@dataclass(frozen=True)
class Comparacion:
    """El resultado de comparar dos condiciones en una metrica."""

    metrica: str
    condicion_a: str
    condicion_b: str
    n: int
    media_a: float
    media_b: float
    diferencia: float  # media_a - media_b
    p: float
    p_minima: float
    d_z: float  # tamano del efecto emparejado: media(dif) / desviacion(dif)
    desde: int

    @property
    def concluyente(self) -> bool:
        """True solo si p < 0,05 **y** la rejilla permitia llegar ahi."""
        return self.p < 0.05 and self.p_minima < 0.05

    @property
    def mejora(self) -> str:
        """Que condicion sale mejor, leyendo el signo con la direccion de la metrica."""
        if self.diferencia == 0:
            return "empate"
        a_es_menor = self.diferencia < 0
        mejor_es_a = a_es_menor if self.metrica in MENOS_ES_MEJOR else not a_es_menor
        return self.condicion_a if mejor_es_a else self.condicion_b


def permutacion_signos(diferencias: Sequence[float]) -> float:
    """p bilateral de la permutacion de signos exacta sobre la media.

    Enumera los 2^n signos. Con n grande eso no se puede, y entonces levanta una
    excepcion en vez de devolver una aproximacion silenciosa: si algun dia hay 25
    semillas, la decision de pasar a Monte Carlo tiene que ser consciente.
    """
    n = len(diferencias)
    if n == 0:
        raise ValueError("sin diferencias que permutar: no hay semillas en comun")
    if n > 22:
        raise ValueError(f"{n} semillas son {2**n} permutaciones: cambia a Monte Carlo a mano")
    if all(d == 0 for d in diferencias):
        return 1.0
    observada = abs(statistics.fmean(diferencias))
    extremas = 0
    for signos in product((1.0, -1.0), repeat=n):
        media = statistics.fmean([s * d for s, d in zip(signos, diferencias)])
        # El margen absorbe el error de punto flotante: sin el, la propia asignacion
        # observada puede quedar fuera por 1e-17 y la p sale sesgada hacia abajo.
        if abs(media) >= observada - 1e-12:
            extremas += 1
    return extremas / (2**n)


def comparar(
    por_condicion: dict[str, Sequence[MetricasEpisodio]],
    metrica: str = "falsos_positivos",
    *,
    desde: int = 0,
) -> list[Comparacion]:
    """Todas las parejas de condiciones en una metrica, emparejadas por semilla."""
    agregados = {c: agregar_por_semilla(f, metrica, desde=desde) for c, f in por_condicion.items()}
    nombres = list(por_condicion)
    salida = []
    for i, a in enumerate(nombres):
        for b in nombres[i + 1 :]:
            semillas, difs = emparejar(agregados[a], agregados[b])
            if len(semillas) < 2:
                raise ValueError(
                    f"{a} y {b} comparten {len(semillas)} semillas: no hay nada que emparejar"
                )
            desviacion = statistics.stdev(difs) if len(difs) > 1 else 0.0
            media_dif = statistics.fmean(difs)
            salida.append(
                Comparacion(
                    metrica=metrica,
                    condicion_a=a,
                    condicion_b=b,
                    n=len(semillas),
                    media_a=statistics.fmean([agregados[a][s] for s in semillas]),
                    media_b=statistics.fmean([agregados[b][s] for s in semillas]),
                    diferencia=media_dif,
                    p=permutacion_signos(difs),
                    p_minima=p_minima_alcanzable(len(semillas)),
                    d_z=(media_dif / desviacion) if desviacion else 0.0,
                    desde=desde,
                )
            )
    return salida


def tabla(comparaciones: Sequence[Comparacion]) -> str:
    """Las comparaciones en texto plano, con la advertencia de rejilla si aplica."""
    if not comparaciones:
        return "sin comparaciones"
    cab = f"{'metrica':<30} {'pareja':<36} {'n':>2} {'media A':>8} {'media B':>8} {'dif':>7} {'d_z':>6} {'p':>7}"
    lineas = [cab, "-" * len(cab)]
    for c in comparaciones:
        pareja = f"{c.condicion_a} vs {c.condicion_b}"
        marca = "*" if c.concluyente else " "
        lineas.append(
            f"{c.metrica:<30} {pareja:<36} {c.n:>2} {c.media_a:>8.2f} {c.media_b:>8.2f} "
            f"{c.diferencia:>7.2f} {c.d_z:>6.2f} {c.p:>7.4f}{marca}"
        )
    techo = comparaciones[0].p_minima
    if techo >= 0.05:
        lineas.append(
            f"ATENCION: con {comparaciones[0].n} semillas la p mas baja posible es {techo:.4f};"
            " ninguna comparacion puede ser significativa a 0,05."
        )
    if comparaciones[0].desde:
        lineas.append(f"Episodios 0 a {comparaciones[0].desde - 1} descartados de cada secuencia.")
    return "\n".join(lineas)
