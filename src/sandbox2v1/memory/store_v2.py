"""La memoria de la fase 4b: lecciones medibles y credito en varios ejes.

`store.py` no se toca; esto hereda de `Memoria` para reutilizar la tabla de episodios, que
es la misma, y anade las tablas `lecciones` y `creditos` de `schema_v2.py`.

Dos cambios de mecanismo respecto a la fase 4, los dos con una medicion detras:

1. **El credito es por eje, no binario.** En la fase 4 `acreditar(util=True|False)` daba un
   solo bit a todas las lecciones presentes. Con un solo eje, la leccion del oraculo de la
   prueba del techo habria recibido credito maximo: bajo la deteccion del sigiloso de 9,0 a
   3,83 turnos. Y fue la peor de todas en lo demas — la deteccion del ruidoso paso de 6,0 a
   21,3 y los hosts comprometidos de 1,5 a 4,5. Un bit no puede representar eso. Aqui cada
   episodio deja una fila por eje con el signo, y `archivar_daninas()` archiva la leccion
   que empeora **cualquier** eje de forma repetida, aunque brille en otro.

2. **La referencia es el episodio 0 de la propia semilla, no una media movil.** El episodio
   0 se juega siempre sin memoria —su prompt es identico al de la condicion A, tanto que en
   la fase 4 dio 100 % de aciertos de cache—, asi que es la unica foto limpia de esa semilla
   sin la memoria dentro. La media movil de la fase 4 incluia episodios ya influidos por la
   misma leccion que se estaba juzgando: la leccion acababa siendo su propia vara.

Lo que no cambia: una secuencia solo ve su propia semilla, y la puerta para cruzar semillas
sigue siendo un argumento que hay que pedir por nombre, para la evaluacion en retenidas.
"""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Sequence

from ..eval.metrics import TOPE_TURNOS
from .patron import Patron
from .schema import UMBRAL_FUSION, ahora
from .schema_v2 import (
    EJES_CREDITO,
    EJES_MENOS_ES_MEJOR,
    MEMORIA_SQL_V2,
    VERSION_ESQUEMA,
    Leccion,
    nueva_id_leccion,
)
from .store import Memoria, coseno, desempaquetar, empaquetar

#: Cuantos episodios tiene que haber estado presente una leccion antes de poder archivarla
#: por dano. Mas bajo que los 5 de la fase 4 porque la rejilla nueva son 2 episodios por
#: semilla: con 5 no se archivaria nunca. Es un parametro de la llamada, no una constante
#: escondida.
MIN_EPISODIOS_PARA_JUZGAR = 2

#: Cuantas veces de las que estuvo presente tiene que haber empeorado un eje para archivar.
#: Con la mitad basta: a diferencia de la utilidad de la fase 4, aqui un solo eje danado ya
#: condena, asi que el umbral por eje puede ser exigente sin archivarlo todo.
FRACCION_DANO = 0.5

#: Que columna de `episodios` mide cada eje. Que este escrito aqui y no repartido por el
#: codigo es lo que permite anadir un eje tocando un sitio.
COLUMNA_DE_EJE = {
    "deteccion_sigiloso": "turno_deteccion_sigiloso",
    "deteccion_ruidoso": "turno_deteccion_ruidoso",
    "hosts_comprometidos": "hosts_comprometidos",
    "falsos_positivos": "falsos_positivos",
}
assert set(COLUMNA_DE_EJE) == set(EJES_CREDITO)


@dataclass(frozen=True)
class FilaLeccion:
    """Una leccion guardada, con su contabilidad por eje."""

    id: str
    episodio_id: str
    condicion: str
    semilla: int
    leccion: Leccion
    discriminacion: dict
    embedding: list[float]
    veces_recuperada: int
    evidencia: int
    archivada: bool
    creado: str
    #: eje -> (veces que mejoro, veces que empeoro). Vacio mientras no se haya acreditado.
    balance: dict[str, tuple[int, int]]

    def dano(self, eje: str) -> float:
        """Fraccion de los episodios con credito en ese eje en que la leccion lo empeoro."""
        mejor, peor = self.balance.get(eje, (0, 0))
        total = mejor + peor
        return peor / total if total else 0.0

    @property
    def episodios_juzgados(self) -> int:
        """En cuantos episodios se le dio credito. Es el maximo sobre los ejes, no la suma:
        un eje sin dato (deteccion nula en los dos episodios) no debe bajar la cuenta."""
        return max((m + p for m, p in self.balance.values()), default=0)

    @property
    def peor_eje(self) -> str | None:
        if not self.balance:
            return None
        return max(self.balance, key=self.dano)


class MemoriaV2(Memoria):
    """La memoria de la fase 4b. Misma tabla de episodios, lecciones nuevas."""

    def __init__(self, ruta: Path | str) -> None:
        super().__init__(ruta)
        self.con.executescript(MEMORIA_SQL_V2)
        self.con.commit()

    # --- lecciones -------------------------------------------------------------------

    def guardar_leccion(
        self,
        *,
        episodio_id: str,
        condicion: str,
        semilla: int,
        leccion: Leccion,
        discriminacion: Mapping | None = None,
        embedding: Sequence[float],
    ) -> tuple[str, bool]:
        """Guarda la leccion, o le suma evidencia a una casi identica ya guardada.

        Devuelve `(id, fusionada)`. Igual que en la v1, fusionar es sumar evidencia y no
        reescribir: que el modelo llegue dos veces al mismo patron es senal de que el
        patron aguanta. El umbral de coseno es el mismo (0,92) a proposito, para que la
        comparacion entre las dos vueltas no cambie tambien por aqui.
        """
        vector = list(embedding)
        for fila in self.lecciones(condicion, semilla, incluir_archivadas=True):
            if coseno(vector, fila.embedding) >= UMBRAL_FUSION:
                self.con.execute(
                    "UPDATE lecciones SET evidencia=evidencia+1, archivada=0 WHERE id=?",
                    (fila.id,),
                )
                self.con.commit()
                return fila.id, True

        lid = nueva_id_leccion()
        self.con.execute(
            """INSERT INTO lecciones (id, episodio_id, condicion, semilla, version_esquema,
                 perfil_atacante, patron, patron_texto, por_que_distingue,
                 no_deja_de_vigilar, accion_sugerida, confianza, discriminacion,
                 embedding, creado)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                lid, episodio_id, condicion, semilla, VERSION_ESQUEMA,
                leccion.perfil_atacante_estimado,
                json.dumps(leccion.patron.a_json(), ensure_ascii=False),
                leccion.patron.como_texto(),
                leccion.por_que_distingue,
                leccion.no_deja_de_vigilar,
                leccion.accion_sugerida,
                leccion.confianza,
                json.dumps(dict(discriminacion or {}), ensure_ascii=False),
                empaquetar(vector), ahora(),
            ),
        )
        self.con.commit()
        return lid, False

    def lecciones(
        self,
        condicion: str,
        semilla: int,
        *,
        incluir_archivadas: bool = False,
        tambien_semillas: Sequence[int] = (),
    ) -> list[FilaLeccion]:
        """Las lecciones vivas de **esa** secuencia. La unica puerta de lectura.

        `tambien_semillas` es la misma puerta de `Memoria.candidatas`, con el mismo motivo
        y la misma condicion: solo lectura, y hay que pedirla por nombre en cada llamada.
        """
        semillas = [semilla, *tambien_semillas]
        huecos = ",".join("?" * len(semillas))
        sql = f"SELECT * FROM lecciones WHERE condicion=? AND semilla IN ({huecos})"
        if not incluir_archivadas:
            sql += " AND archivada=0"
        filas = list(self.con.execute(sql + " ORDER BY creado", (condicion, *semillas)))
        return [self._a_fila(f) for f in filas]

    def mas_parecidas_v2(
        self, condicion: str, semilla: int, consulta: Sequence[float], k: int
    ) -> list[tuple[FilaLeccion, float]]:
        """Las k mas parecidas por coseno, de mayor a menor. Sin llamar a ningun modelo."""
        puntuadas = [
            (f, coseno(consulta, f.embedding)) for f in self.lecciones(condicion, semilla)
        ]
        puntuadas.sort(key=lambda p: p[1], reverse=True)
        return puntuadas[:k]

    def _a_fila(self, f: sqlite3.Row) -> FilaLeccion:
        leccion = Leccion(
            perfil_atacante_estimado=f["perfil_atacante"],
            patron=Patron.de_json(json.loads(f["patron"])),
            por_que_distingue=f["por_que_distingue"],
            no_deja_de_vigilar=f["no_deja_de_vigilar"],
            accion_sugerida=f["accion_sugerida"],
            confianza=f["confianza"],
        )
        return FilaLeccion(
            id=f["id"],
            episodio_id=f["episodio_id"],
            condicion=f["condicion"],
            semilla=f["semilla"],
            leccion=leccion,
            discriminacion=json.loads(f["discriminacion"] or "{}"),
            embedding=desempaquetar(f["embedding"]),
            veces_recuperada=f["veces_recuperada"],
            evidencia=f["evidencia"],
            archivada=bool(f["archivada"]),
            creado=f["creado"],
            balance=self.balance(f["id"]),
        )

    # --- recuperaciones --------------------------------------------------------------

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
        """Igual que en la v1, pero el contador sube en `lecciones`.

        La tabla `recuperaciones` se comparte a proposito: es el registro de que estuvo
        delante del defensor y en que turno, y tenerlo en un solo sitio deja comparar las
        dos vueltas con las mismas consultas. Su columna se sigue llamando `reflexion_id`
        porque renombrarla obligaria a migrar la tabla, y el esquema dice que las tablas no
        se migran en caliente. Lo que no se puede compartir es el UPDATE: la version de
        arriba toca `reflexiones`, donde un id de leccion no existe, asi que subiria el
        contador de nadie sin que nada fallara.
        """
        ya = self.con.execute(
            "SELECT 1 FROM recuperaciones WHERE episodio_id=? AND reflexion_id=? LIMIT 1",
            (episodio_id, reflexion_id),
        ).fetchone()
        self.con.execute(
            """INSERT INTO recuperaciones
                 (episodio_id, reflexion_id, turno, puntaje_similitud, puntaje_rerank, posicion)
               VALUES (?,?,?,?,?,?)""",
            (episodio_id, reflexion_id, turno, similitud, rerank, posicion),
        )
        if ya is None:
            self.con.execute(
                "UPDATE lecciones SET veces_recuperada=veces_recuperada+1 WHERE id=?",
                (reflexion_id,),
            )
        self.con.commit()

    # --- credito por ejes --------------------------------------------------------------

    def referencia(self, condicion: str, semilla: int, eje: str) -> float | None:
        """El valor del eje en el episodio 0 de esa semilla, que es la foto sin memoria.

        Devuelve None si esa semilla todavia no tiene episodio 0 guardado: entonces no hay
        contra que comparar y el credito se salta, igual que en la v1 con la media movil
        vacia. Una deteccion nula se censura en el tope de turnos, como pide
        `docs/protocolo.md`; si no, "nunca lo detecto" se leeria como un dato que falta y
        el eje se saltaria justo en el peor episodio.
        """
        if eje not in COLUMNA_DE_EJE:
            raise ValueError(f"eje {eje!r} no esta en {EJES_CREDITO}")
        col = COLUMNA_DE_EJE[eje]
        fila = self.con.execute(
            f"""SELECT {col} AS v, indice_en_secuencia FROM episodios
                WHERE condicion=? AND semilla=? ORDER BY indice_en_secuencia LIMIT 1""",
            (condicion, semilla),
        ).fetchone()
        if fila is None or fila["indice_en_secuencia"] != 0:
            return None
        return float(TOPE_TURNOS) if fila["v"] is None else float(fila["v"])

    def acreditar_ejes(
        self, episodio_id: str, *, valores: Mapping[str, float | None]
    ) -> dict[str, int]:
        """Reparte credito por eje a las lecciones que estuvieron presentes en el episodio.

        `valores` es eje -> valor de ESTE episodio (None en deteccion significa que nunca
        detecto, y se censura en el tope). El signo sale de comparar con la referencia de la
        semilla. Igual que en la v1 el credito es del grupo: con tres lecciones delante no
        hay forma de saber cual ayudo. La diferencia es que ahora el grupo recibe cuatro
        signos y no uno, y basta con que uno sea negativo de forma repetida para archivar.

        Devuelve cuantas filas de credito escribio por eje.
        """
        filas = self.con.execute(
            """SELECT DISTINCT r.reflexion_id AS lid, l.condicion AS cond, l.semilla AS sem
               FROM recuperaciones r JOIN lecciones l ON l.id = r.reflexion_id
               WHERE r.episodio_id=?""",
            (episodio_id,),
        ).fetchall()
        escritas = dict.fromkeys(EJES_CREDITO, 0)
        if not filas:
            return escritas

        for eje in EJES_CREDITO:
            if eje not in valores:
                continue
            bruto = valores[eje]
            valor = float(TOPE_TURNOS) if bruto is None else float(bruto)
            for f in filas:
                ref = self.referencia(f["cond"], f["sem"], eje)
                if ref is None:
                    continue
                delta = valor - ref
                # En los cuatro ejes menos es mejor; el conjunto esta en `schema_v2.py`
                # para que anadir uno donde mas sea mejor no pase en silencio.
                if eje not in EJES_MENOS_ES_MEJOR:  # pragma: no cover
                    delta = -delta
                signo = 0 if delta == 0 else (1 if delta < 0 else -1)
                self.con.execute(
                    """INSERT OR REPLACE INTO creditos
                         (leccion_id, episodio_id, eje, signo, delta, creado)
                       VALUES (?,?,?,?,?,?)""",
                    (f["lid"], episodio_id, eje, signo, delta, ahora()),
                )
                escritas[eje] += 1
        self.con.commit()
        return escritas

    def balance(self, leccion_id: str) -> dict[str, tuple[int, int]]:
        """eje -> (episodios en que mejoro, episodios en que empeoro). Los empates no cuentan."""
        salida: dict[str, tuple[int, int]] = {}
        for f in self.con.execute(
            """SELECT eje,
                      SUM(CASE WHEN signo > 0 THEN 1 ELSE 0 END) AS mejor,
                      SUM(CASE WHEN signo < 0 THEN 1 ELSE 0 END) AS peor
               FROM creditos WHERE leccion_id=? GROUP BY eje""",
            (leccion_id,),
        ):
            salida[f["eje"]] = (int(f["mejor"] or 0), int(f["peor"] or 0))
        return salida

    def archivar_daninas(
        self,
        condicion: str,
        semilla: int,
        *,
        minimo_episodios: int = MIN_EPISODIOS_PARA_JUZGAR,
        fraccion: float = FRACCION_DANO,
    ) -> list[tuple[str, str]]:
        """Archiva las lecciones que empeoran algun eje de forma repetida.

        **Cualquier** eje, no el promedio de los ejes: esa es la leccion de la prueba del
        techo. Promediar los cuatro dejaria viva una leccion que arregla la deteccion del
        sigiloso y rompe todo lo demas, que es exactamente la que hay que archivar.

        Devuelve pares (id, eje que la condeno). Archivar no borra: la fila sigue para el
        analisis y solo deja de entrar en el prompt.
        """
        archivadas: list[tuple[str, str]] = []
        for f in self.lecciones(condicion, semilla):
            if f.episodios_juzgados < minimo_episodios:
                continue
            culpable = next((e for e in EJES_CREDITO if f.dano(e) >= fraccion), None)
            if culpable is None:
                continue
            self.con.execute("UPDATE lecciones SET archivada=1 WHERE id=?", (f.id,))
            archivadas.append((f.id, culpable))
        if archivadas:
            self.con.commit()
        return archivadas

    # --- ciclo de vida -------------------------------------------------------------------

    def olvidar(self, condicion: str, semilla: int) -> dict[str, int]:
        """Lo de la v1 y ademas las lecciones y sus creditos.

        Sin esto, `--rehacer` dejaria vivas las lecciones de la corrida anterior y los
        episodios nuevos las recuperarian: la corrida quedaria contaminada sin que nada
        fallase. Es el mismo motivo por el que existe el metodo en la v1.
        """
        ids = [
            f["id"] for f in self.con.execute(
                "SELECT id FROM lecciones WHERE condicion=? AND semilla=?", (condicion, semilla)
            )
        ]
        borradas = {"creditos": 0, "lecciones": 0}
        if ids:
            huecos = ",".join("?" * len(ids))
            cur = self.con.execute(
                f"DELETE FROM creditos WHERE leccion_id IN ({huecos})", ids)
            borradas["creditos"] = cur.rowcount
        cur = self.con.execute(
            "DELETE FROM lecciones WHERE condicion=? AND semilla=?", (condicion, semilla))
        borradas["lecciones"] = cur.rowcount
        self.con.commit()
        return {**super().olvidar(condicion, semilla), **borradas}


def bloque_de_lecciones_v2(filas: Iterable[FilaLeccion], tope_tokens: int = 600) -> str:
    """Las lecciones tal como entran al prompt, recortadas al mismo presupuesto que la v1.

    Usa `Leccion.como_bloque()`, que no escribe `accion_sugerida`: lo que el defensor
    recibe es la señal que distinguio al atacante y lo que no debe dejar de vigilar, no una
    orden. El presupuesto es el mismo (600 tokens estimados a ~4 caracteres) para que la
    comparacion entre las dos vueltas no cambie tambien por el tamano del bloque.
    """
    lineas: list[str] = []
    gastado = 0
    for f in filas:
        linea = f.leccion.como_bloque()
        coste = len(linea) // 4 + 1
        if gastado + coste > tope_tokens:
            break
        lineas.append(linea)
        gastado += coste
    return "\n".join(lineas)
