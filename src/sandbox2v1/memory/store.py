"""El almacen de memoria: SQLite y nada mas.

Por que SQLite y no una base vectorial: son ~15 reflexiones por secuencia y 225 episodios
en todo el experimento. Un vector de 4096 floats ocupa 16 KB como BLOB y la similitud
coseno sobre quince de ellos se calcula en memoria sin que se note. Una base vectorial
anadiria una dependencia y una pieza de infraestructura para un problema que a esta escala
no existe. `store.py` es la unica pieza que conoce el almacenamiento, asi que cambiarlo
despues no toca nada mas.

**El invariante que este modulo hace cumplir:** la memoria no cruza condiciones ni
semillas. Todas las lecturas pasan por `candidatas()`, que exige `(condicion, semilla)`;
no hay forma de pedir "todas las reflexiones" sin salirse de la API. Eso no es cortesia:
una fuga entre semillas convertiria el experimento en otro experimento sin avisar.
"""

from __future__ import annotations

import json
import math
import sqlite3
import sys
from array import array
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Sequence

from .schema import (
    MEMORIA_SQL,
    UMBRAL_FUSION,
    Reflexion,
    ahora,
    nuevo_id,
)

RAIZ = Path(__file__).resolve().parents[3]
#: Un archivo por experimento, junto a sus episodios. Que viva en `runs/` y no en el
#: repositorio es deliberado: la memoria es salida de una corrida, no codigo.
DIR_RUNS = RAIZ / "runs"


def empaquetar(vector: Sequence[float]) -> bytes:
    """float32 little-endian. 4096 dimensiones son 16 KB, que a SQLite no le pesan."""
    a = array("f", vector)
    if a.itemsize != 4:  # pragma: no cover - ninguna plataforma soportada lo cambia
        raise RuntimeError("array('f') no es de 4 bytes en esta plataforma")
    if sys.byteorder != "little":  # pragma: no cover
        a.byteswap()
    return a.tobytes()


def desempaquetar(crudo: bytes) -> list[float]:
    a = array("f")
    a.frombytes(crudo)
    if sys.byteorder != "little":  # pragma: no cover
        a.byteswap()
    return list(a)


def coseno(a: Sequence[float], b: Sequence[float]) -> float:
    """Similitud coseno. Devuelve 0.0 si alguno es el vector nulo."""
    if len(a) != len(b):
        raise ValueError(f"dimensiones distintas: {len(a)} y {len(b)}")
    num = na = nb = 0.0
    for x, y in zip(a, b):
        num += x * y
        na += x * x
        nb += y * y
    if na == 0.0 or nb == 0.0:
        return 0.0
    return num / math.sqrt(na * nb)


@dataclass(frozen=True)
class FilaReflexion:
    """Una reflexion tal como esta guardada, con su contabilidad de utilidad."""

    id: str
    episodio_id: str
    condicion: str
    semilla: int
    reflexion: Reflexion
    embedding: list[float]
    veces_recuperada: int
    veces_util: int
    evidencia: int
    archivada: bool
    creado: str

    @property
    def utilidad(self) -> float:
        """Fraccion de **episodios** en que estuvo presente y salieron mejor que la media movil.

        Numerador y denominador van en episodios, no en turnos: ver
        `registrar_recuperacion`. Asi el maximo es 1.0 y el umbral de archivado de 0,3
        significa lo que dice PLAN.md paso 8.

        Sin recuperaciones todavia no hay evidencia en contra: vale 1.0, para que una
        leccion nueva no nazca archivada.
        """
        if self.veces_recuperada == 0:
            return 1.0
        return self.veces_util / self.veces_recuperada


@dataclass(frozen=True)
class FilaResumen:
    """El resumen crudo de un episodio: lo que guarda y recupera la condicion B."""

    episodio_id: str
    indice_en_secuencia: int
    resumen: str
    embedding: list[float]


class Memoria:
    """Un archivo SQLite por experimento. Se abre, se usa y se cierra."""

    def __init__(self, ruta: Path | str) -> None:
        self.ruta = Path(ruta)
        self.ruta.parent.mkdir(parents=True, exist_ok=True)
        self.con = sqlite3.connect(self.ruta)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(MEMORIA_SQL)
        self.con.commit()

    # --- ciclo de vida ---------------------------------------------------------------

    def cerrar(self) -> None:
        self.con.close()

    def __enter__(self) -> "Memoria":
        return self

    def __exit__(self, *_: object) -> None:
        self.cerrar()

    @classmethod
    def de_experimento(cls, nombre: str, raiz: Path | None = None) -> "Memoria":
        return cls((raiz or DIR_RUNS) / nombre / "memoria.sqlite")

    # --- episodios -------------------------------------------------------------------

    def guardar_episodio(
        self,
        *,
        condicion: str,
        semilla: int,
        indice_en_secuencia: int,
        metricas,
        resumen: str = "",
        embedding_resumen: Sequence[float] | None = None,
        ruta_jsonl: str = "",
    ) -> str:
        """Guarda la ficha de un episodio y devuelve su id.

        `metricas` es un `MetricasEpisodio`; se copian solo los campos que la memoria usa
        para dar credito a las lecciones, no la fila entera: el JSONL sigue siendo la
        fuente de verdad de las tablas.
        """
        eid = nuevo_id("ep")
        det = dict(getattr(metricas, "turno_deteccion", {}) or {})
        self.con.execute(
            """INSERT INTO episodios (id, condicion, semilla, indice_en_secuencia,
                 modelo_defensor, version_prompt, turnos, hosts_comprometidos,
                 falsos_positivos, exfiltracion, turno_deteccion_sigiloso,
                 turno_deteccion_ruidoso, tokens_entrada, tokens_salida, resumen,
                 embedding_resumen, ruta_jsonl, creado)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                eid, condicion, semilla, indice_en_secuencia,
                metricas.modelo, metricas.version_prompt, metricas.turnos,
                metricas.hosts_comprometidos, metricas.falsos_positivos,
                int(metricas.exfiltracion), det.get("sigiloso"), det.get("ruidoso"),
                metricas.tokens_entrada, metricas.tokens_salida, resumen,
                empaquetar(embedding_resumen) if embedding_resumen else None,
                ruta_jsonl, ahora(),
            ),
        )
        self.con.commit()
        return eid

    def episodios(self, condicion: str, semilla: int) -> list[sqlite3.Row]:
        return list(
            self.con.execute(
                """SELECT * FROM episodios WHERE condicion=? AND semilla=?
                   ORDER BY indice_en_secuencia""",
                (condicion, semilla),
            )
        )

    def resumenes(
        self, condicion: str, semilla: int, *, tambien_semillas: Sequence[int] = ()
    ) -> list[FilaResumen]:
        """Lo que recupera la condicion B: resumenes crudos, sin reflexion.

        `tambien_semillas` es la misma puerta de solo lectura que en `candidatas`, para
        que B y C se puedan evaluar en semillas retenidas con la misma regla.
        """
        semillas = [semilla, *tambien_semillas]
        huecos = ",".join("?" * len(semillas))
        filas = self.con.execute(
            f"""SELECT id, indice_en_secuencia, resumen, embedding_resumen FROM episodios
               WHERE condicion=? AND semilla IN ({huecos})
                 AND resumen<>'' AND embedding_resumen IS NOT NULL
               ORDER BY indice_en_secuencia""",
            (condicion, *semillas),
        )
        return [
            FilaResumen(f["id"], f["indice_en_secuencia"], f["resumen"],
                        desempaquetar(f["embedding_resumen"]))
            for f in filas
        ]

    def olvidar(self, condicion: str, semilla: int) -> dict[str, int]:
        """Borra todo lo de una secuencia: episodios, reflexiones y recuperaciones.

        Existe para que repetir una corrida parta de cero de verdad. Sin esto, correr dos
        veces la misma condicion y semilla deja que los episodios nuevos recuperen
        lecciones de la corrida anterior, y la comparacion queda contaminada sin que nada
        falle. Devuelve cuantas filas cayo en cada tabla, para poder decirlo en voz alta.
        """
        episodios = [f["id"] for f in self.con.execute(
            "SELECT id FROM episodios WHERE condicion=? AND semilla=?", (condicion, semilla))]
        borradas = {"recuperaciones": 0, "reflexiones": 0, "episodios": 0}
        if episodios:
            huecos = ",".join("?" * len(episodios))
            cur = self.con.execute(
                f"DELETE FROM recuperaciones WHERE episodio_id IN ({huecos})", episodios)
            borradas["recuperaciones"] = cur.rowcount
        cur = self.con.execute(
            "DELETE FROM reflexiones WHERE condicion=? AND semilla=?", (condicion, semilla))
        borradas["reflexiones"] = cur.rowcount
        cur = self.con.execute(
            "DELETE FROM episodios WHERE condicion=? AND semilla=?", (condicion, semilla))
        borradas["episodios"] = cur.rowcount
        self.con.commit()
        return borradas

    def semillas(self, condicion: str) -> list[int]:
        """Las semillas que ya tienen episodios guardados en esa condicion.

        Es la lista de semillas de entrenamiento de una corrida: la evaluacion en
        semillas retenidas la usa como origen de la memoria que va a leer.
        """
        filas = self.con.execute(
            "SELECT DISTINCT semilla FROM episodios WHERE condicion=? ORDER BY semilla",
            (condicion,),
        )
        return [f["semilla"] for f in filas]

    def media_movil(self, condicion: str, semilla: int, campo: str, n: int = 5) -> float | None:
        """Media de los ultimos `n` episodios de la secuencia, para dar o quitar credito.

        Si no hay episodios previos devuelve None y el credito se salta: una leccion no
        puede ser util ni inutil contra una media que no existe.
        """
        if campo not in {"hosts_comprometidos", "falsos_positivos", "turnos"}:
            raise ValueError(f"campo {campo!r} no esta en la ficha del episodio")
        filas = list(
            self.con.execute(
                f"""SELECT {campo} AS v FROM episodios WHERE condicion=? AND semilla=?
                    ORDER BY indice_en_secuencia DESC LIMIT ?""",
                (condicion, semilla, n),
            )
        )
        valores = [f["v"] for f in filas if f["v"] is not None]
        return sum(valores) / len(valores) if valores else None

    # --- reflexiones -----------------------------------------------------------------

    def guardar_reflexion(
        self,
        *,
        episodio_id: str,
        condicion: str,
        semilla: int,
        reflexion: Reflexion,
        embedding: Sequence[float],
    ) -> tuple[str, bool]:
        """Guarda la reflexion, o la fusiona con una casi identica ya guardada.

        Devuelve `(id, fusionada)`. Fusionar es sumar evidencia a la que ya estaba, no
        reescribirla: si el modelo llega dos veces a la misma regla, eso es una senal de
        que la regla aguanta, no una leccion nueva. El umbral (0.92) sale de PLAN.md.
        """
        vector = list(embedding)
        for fila in self.candidatas(condicion, semilla, incluir_archivadas=True):
            if coseno(vector, fila.embedding) >= UMBRAL_FUSION:
                self.con.execute(
                    "UPDATE reflexiones SET evidencia=evidencia+1, archivada=0 WHERE id=?",
                    (fila.id,),
                )
                self.con.commit()
                return fila.id, True

        rid = nuevo_id("ref")
        self.con.execute(
            """INSERT INTO reflexiones (id, episodio_id, condicion, semilla,
                 perfil_atacante, senales_clave, error_principal, leccion,
                 accion_recomendada, confianza, embedding, creado)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rid, episodio_id, condicion, semilla,
                reflexion.perfil_atacante_estimado,
                json.dumps(reflexion.senales_clave, ensure_ascii=False),
                reflexion.error_principal, reflexion.leccion,
                reflexion.accion_recomendada, reflexion.confianza,
                empaquetar(vector), ahora(),
            ),
        )
        self.con.commit()
        return rid, False

    def candidatas(
        self,
        condicion: str,
        semilla: int,
        *,
        incluir_archivadas: bool = False,
        tambien_semillas: Sequence[int] = (),
    ) -> list[FilaReflexion]:
        """Todas las reflexiones vivas de **esa** secuencia. La unica puerta de lectura.

        `tambien_semillas` abre esa puerta a otras secuencias, y existe por un solo
        motivo: la evaluacion en semillas retenidas del paso 2 de la fase 4, que mide si
        lo aprendido se transfiere a un escenario que la memoria nunca vio. Es de solo
        lectura y hay que pedirla por nombre en cada llamada; el camino normal sigue
        viendo una sola semilla, que es lo que exige CLAUDE.md para el experimento.
        """
        semillas = [semilla, *tambien_semillas]
        huecos = ",".join("?" * len(semillas))
        sql = f"SELECT * FROM reflexiones WHERE condicion=? AND semilla IN ({huecos})"
        if not incluir_archivadas:
            sql += " AND archivada=0"
        filas = self.con.execute(sql + " ORDER BY creado", (condicion, *semillas))
        return [_a_fila(f) for f in filas]

    def mas_parecidas(
        self, condicion: str, semilla: int, consulta: Sequence[float], k: int
    ) -> list[tuple[FilaReflexion, float]]:
        """Las k mas parecidas por coseno, de mayor a menor. Sin llamar a ningun modelo."""
        vivas = self.candidatas(condicion, semilla)
        puntuadas = [(f, coseno(consulta, f.embedding)) for f in vivas]
        puntuadas.sort(key=lambda p: p[1], reverse=True)
        return puntuadas[:k]

    # --- recuperaciones y utilidad ---------------------------------------------------

    def registrar_recuperacion(
        self,
        *,
        episodio_id: str,
        reflexion_id: str,
        turno: int,
        similitud: float | None = None,
        rerank: float | None = None,
        posicion: int = 0,
    ) -> None:
        """Deja constancia de que esa leccion estuvo delante del defensor en ese turno.

        Sin esto no se puede analizar nada despues: una mejora sin saber que leccion
        estaba presente no se puede atribuir a la memoria.

        Cada turno entra en `recuperaciones`, pero `veces_recuperada` sube **una sola vez
        por episodio**. Las dos cifras tienen que estar en la misma unidad que
        `veces_util`, que es por episodio, o `utilidad` compara peras con manzanas: con
        recuperacion en los turnos 0, 3 y 10, contar por turno le pone a la razon un techo
        de 1/3 = 0,333 y entonces el umbral de archivado de 0,3 archiva casi todo. Fue
        exactamente lo que paso en la primera corrida de C: 29 de 31 lecciones archivadas.
        El detalle por turno no se pierde, sigue en `recuperaciones`.
        """
        ya_en_este_episodio = self.con.execute(
            "SELECT 1 FROM recuperaciones WHERE episodio_id=? AND reflexion_id=? LIMIT 1",
            (episodio_id, reflexion_id),
        ).fetchone()
        self.con.execute(
            """INSERT INTO recuperaciones
                 (episodio_id, reflexion_id, turno, puntaje_similitud, puntaje_rerank, posicion)
               VALUES (?,?,?,?,?,?)""",
            (episodio_id, reflexion_id, turno, similitud, rerank, posicion),
        )
        if ya_en_este_episodio is None:
            self.con.execute(
                "UPDATE reflexiones SET veces_recuperada=veces_recuperada+1 WHERE id=?",
                (reflexion_id,),
            )
        self.con.commit()

    def recuperadas_en(self, episodio_id: str) -> list[sqlite3.Row]:
        return list(
            self.con.execute(
                "SELECT * FROM recuperaciones WHERE episodio_id=? ORDER BY turno, posicion",
                (episodio_id,),
            )
        )

    def acreditar(self, episodio_id: str, *, util: bool) -> int:
        """Da (o no) credito a todas las lecciones que estuvieron presentes en el episodio.

        No hay forma de saber cual de las tres ayudo, asi que el credito es del grupo. Con
        quince episodios por secuencia eso es ruidoso, y por eso la utilidad solo se usa
        para **archivar** lo que repetidamente coincide con episodios peores que la media,
        nunca como resultado del experimento.
        """
        ids = {f["reflexion_id"] for f in self.recuperadas_en(episodio_id)}
        if util and ids:
            self.con.executemany(
                "UPDATE reflexiones SET veces_util=veces_util+1 WHERE id=?",
                [(i,) for i in ids],
            )
            self.con.commit()
        return len(ids)

    def archivar_inutiles(
        self, condicion: str, semilla: int, *, minimo_recuperada: int = 5, umbral: float = 0.3
    ) -> list[str]:
        """Archiva lo que se recupero bastante y casi nunca coincidio con un buen episodio.

        `minimo_recuperada` son **episodios** en que la leccion estuvo delante del
        defensor, no turnos: con una secuencia de 10 episodios, 5 es la mitad.

        Archivar no borra: la fila sigue ahi para el analisis posterior, solo deja de
        entrar en el prompt.
        """
        archivadas = []
        for f in self.candidatas(condicion, semilla):
            if f.veces_recuperada >= minimo_recuperada and f.utilidad < umbral:
                self.con.execute("UPDATE reflexiones SET archivada=1 WHERE id=?", (f.id,))
                archivadas.append(f.id)
        if archivadas:
            self.con.commit()
        return archivadas


def _a_fila(f: sqlite3.Row) -> FilaReflexion:
    return FilaReflexion(
        id=f["id"],
        episodio_id=f["episodio_id"],
        condicion=f["condicion"],
        semilla=f["semilla"],
        reflexion=Reflexion(
            perfil_atacante_estimado=f["perfil_atacante"],
            senales_clave=json.loads(f["senales_clave"]),
            error_principal=f["error_principal"],
            leccion=f["leccion"],
            accion_recomendada=f["accion_recomendada"],
            confianza=f["confianza"],
        ),
        embedding=desempaquetar(f["embedding"]),
        veces_recuperada=f["veces_recuperada"],
        veces_util=f["veces_util"],
        evidencia=f["evidencia"],
        archivada=bool(f["archivada"]),
        creado=f["creado"],
    )


def bloque_de_lecciones(filas: Iterable[FilaReflexion], tope_tokens: int = 600) -> str:
    """Las lecciones tal como entran al prompt, recortadas a un presupuesto.

    El tope se estima a ~4 caracteres por token. Es una estimacion grosera a proposito:
    lo que importa es que el bloque no pueda crecer sin limite episodio tras episodio,
    no clavar el numero.
    """
    lineas: list[str] = []
    gastado = 0
    for f in filas:
        linea = f.reflexion.como_bloque()
        coste = len(linea) // 4 + 1
        if gastado + coste > tope_tokens:
            break
        lineas.append(linea)
        gastado += coste
    return "\n".join(lineas)
