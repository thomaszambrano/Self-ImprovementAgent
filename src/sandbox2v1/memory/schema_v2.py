"""La leccion de la fase 4b: estructura evaluable en vez de una frase imperativa.

`schema.py` sigue intacto y es lo que leen las corridas de la fase 4. Esto es el esquema
nuevo, y existe por tres cosas que la fase 4 dejo medidas (`docs/resultados.md`):

1. **La regla si-entonces no selecciona nada.** 32 de las 60 lecciones tenian esa forma y
   31 de esas 32 mandaban aislar. Aqui el antecedente es un `Patron` estructurado y
   `validar()` lo **mide** contra el episodio recien jugado: si se dispara sobre el ruido
   de fondo tanto como sobre el atacante, la leccion no se guarda. La prueba vive en
   `patron.py`.
2. **La parte imperativa es la que el defensor obedece a ciegas.** `accion_sugerida` se
   guarda para poder analizarla, pero `como_bloque()` **no la escribe en el prompt**: lo
   que se recupera es que distinguia al atacante, no que hacer. Decidir sigue siendo del
   defensor.
3. **Una leccion sobre un atacante, escrita como prioridad global, ciega sobre el otro.**
   Lo midio la prueba del techo: con una leccion perfecta sobre el sigiloso, la deteccion
   del ruidoso paso de 6,0 a 21,3 turnos en las 6 semillas y los hosts comprometidos
   subieron de 1,5 a 4,5. Por eso `no_deja_de_vigilar` es obligatorio y entra al prompt
   junto al patron: la leccion lleva su propio limite dentro.

El contenido de la leccion lo sigue escribiendo el modelo. Lo que cambia es la forma, que
es comprobable, y el filtro de entrada, que es una medicion y no una recomendacion.
"""

from __future__ import annotations

import json
import re
import uuid
from typing import Any, Iterable, Literal, Mapping

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from .patron import Discriminacion, ErrorDePatron, Patron, evaluar
from .schema import ACCIONES, ErrorDeReflexion, ahora, nuevo_id  # noqa: F401  (reexportados)

VERSION_ESQUEMA = "leccion_v2"

#: Tope de palabras del texto libre. Mas bajo que las 120 de la v1 a proposito: la regla
#: ya no vive en la prosa, vive en el patron, asi que el texto solo tiene que explicar por
#: que ese patron no es el ruido y que no deja de vigilar.
MAX_PALABRAS_V2 = 60

#: Los ejes con los que se acredita una leccion. Un solo eje premiaria exactamente el fallo
#: de la prueba del techo: aquella leccion era optima en deteccion del sigiloso y la peor
#: de todas en hosts comprometidos y en episodios ganados.
EJES_CREDITO = (
    "deteccion_sigiloso",
    "deteccion_ruidoso",
    "hosts_comprometidos",
    "falsos_positivos",
)

#: En estos ejes, menos es mejor. Los cuatro, de hecho; se deja explicito para que anadir
#: un eje donde mas sea mejor no pase en silencio.
EJES_MENOS_ES_MEJOR = frozenset(EJES_CREDITO)

MEMORIA_SQL_V2 = """
CREATE TABLE IF NOT EXISTS lecciones (
  id TEXT PRIMARY KEY,
  episodio_id TEXT NOT NULL,
  condicion TEXT NOT NULL,
  semilla INTEGER NOT NULL,
  version_esquema TEXT NOT NULL,
  perfil_atacante TEXT NOT NULL,
  patron TEXT NOT NULL,              -- el JSON de Patron
  patron_texto TEXT NOT NULL,        -- la cadena legible, lo que se embebe y se muestra
  por_que_distingue TEXT NOT NULL,
  no_deja_de_vigilar TEXT NOT NULL,
  accion_sugerida TEXT NOT NULL,     -- se guarda, NO se recupera al prompt
  confianza REAL NOT NULL,
  discriminacion TEXT NOT NULL,      -- el JSON de Discriminacion del episodio que la creo
  embedding BLOB NOT NULL,
  veces_recuperada INTEGER NOT NULL DEFAULT 0,
  evidencia INTEGER NOT NULL DEFAULT 1,
  archivada INTEGER NOT NULL DEFAULT 0,
  creado TEXT NOT NULL
);

-- Un credito por eje y por episodio, en vez de un contador unico de "fue util". Tenerlo
-- como filas y no como columnas deja anadir un eje sin tocar el esquema, y permite
-- preguntar por que se archivo una leccion y no solo que se archivo.
CREATE TABLE IF NOT EXISTS creditos (
  leccion_id TEXT NOT NULL,
  episodio_id TEXT NOT NULL,
  eje TEXT NOT NULL,
  signo INTEGER NOT NULL,            -- +1 mejor que la referencia, -1 peor, 0 igual
  delta REAL,
  creado TEXT NOT NULL,
  PRIMARY KEY (leccion_id, episodio_id, eje)
);

CREATE INDEX IF NOT EXISTS ix_lecciones_secuencia
  ON lecciones (condicion, semilla, archivada);
CREATE INDEX IF NOT EXISTS ix_creditos_leccion
  ON creditos (leccion_id, eje);
"""


class Leccion(BaseModel):
    """Lo que el defensor escribe al final de un episodio, en la fase 4b.

    No hay campo `leccion` de texto libre, y es la decision central del esquema: en la v1
    ese campo era donde aparecia la orden ("entonces aislar pc-03") que el defensor
    obedecia sin condicion. Aqui el antecedente es `patron`, medible, y el texto libre solo
    puede explicar y acotar.
    """

    model_config = ConfigDict(arbitrary_types_allowed=True, frozen=True)

    perfil_atacante_estimado: Literal["sigiloso", "ruidoso", "ambos", "ninguno"]
    patron: Patron
    por_que_distingue: str = Field(min_length=1)
    no_deja_de_vigilar: str = Field(min_length=1)
    accion_sugerida: str
    confianza: float = Field(ge=0.0, le=1.0)

    @field_validator("patron", mode="before")
    @classmethod
    def _patron_desde_json(cls, v: Any) -> Patron:
        if isinstance(v, Patron):
            return v
        if isinstance(v, Mapping):
            return Patron.de_json(v)
        raise ErrorDePatron("`patron` tiene que ser un objeto con `eslabones`")

    @field_validator("accion_sugerida")
    @classmethod
    def _del_catalogo(cls, v: str) -> str:
        if v not in ACCIONES:
            raise ValueError(f"accion {v!r} fuera del catalogo {ACCIONES}")
        return v

    @field_validator("por_que_distingue", "no_deja_de_vigilar")
    @classmethod
    def _no_es_un_hueco(cls, v: str) -> str:
        limpio = v.strip()
        if not limpio:
            raise ValueError("no puede venir vacio")
        if limpio.lower().strip(" .") in {"nada", "ninguno", "ninguna", "n/a", "na", "-"}:
            raise ValueError(
                f"{limpio!r} no dice nada; escribe que senal lo distingue o que sigues vigilando"
            )
        return limpio

    def palabras(self) -> int:
        return len(f"{self.por_que_distingue} {self.no_deja_de_vigilar}".split())

    def texto_a_embeber(self) -> str:
        """Situacion, no redaccion: perfil y patron. La accion queda fuera a proposito.

        Si la accion entrara aqui, dos lecciones que mandan aislar se parecerian entre si
        aunque describan situaciones distintas, y la recuperacion traeria la redaccion en
        vez de la situacion.
        """
        return " | ".join(
            [
                f"perfil: {self.perfil_atacante_estimado}",
                f"patron: {self.patron.como_texto()}",
                f"distingue: {self.por_que_distingue}",
            ]
        )

    def como_bloque(self) -> str:
        """Como se ve dentro del prompt del defensor.

        Sin `accion_sugerida`, y con `no_deja_de_vigilar` pegado: las dos cosas salen de lo
        medido en la fase 4 y en la prueba del techo, y estan explicadas en el encabezado
        del modulo. Lo que el defensor recibe es una señal que distinguio al atacante y un
        recordatorio de lo que no debe dejar de mirar, no una orden.
        """
        return (
            f"- Señal que distinguio al atacante {self.perfil_atacante_estimado}: "
            f"{self.patron.como_texto()}. {self.por_que_distingue} "
            f"Sin dejar de vigilar: {self.no_deja_de_vigilar} "
            f"[confianza {self.confianza:.1f}]"
        )

    def a_json(self) -> dict:
        """Serializacion explicita: `model_dump` no sabe serializar `Patron`."""
        return {
            "version_esquema": VERSION_ESQUEMA,
            "perfil_atacante_estimado": self.perfil_atacante_estimado,
            "patron": self.patron.a_json(),
            "patron_texto": self.patron.como_texto(),
            "por_que_distingue": self.por_que_distingue,
            "no_deja_de_vigilar": self.no_deja_de_vigilar,
            "accion_sugerida": self.accion_sugerida,
            "confianza": self.confianza,
        }


def validar(
    leccion: Leccion,
    alertas: Iterable[Mapping],
    comprometidos_por: Mapping[str, Iterable[str]],
    *,
    turno_deteccion: int | None = None,
) -> tuple[Leccion, Discriminacion]:
    """Decide si una leccion merece entrar en la memoria, midiendola.

    Dos filtros, y el segundo es el que no existia en la fase 4:

    1. No pasa de `MAX_PALABRAS_V2` palabras de texto libre.
    2. **La prueba de discriminacion**: el patron, evaluado sobre las alertas que el
       defensor vio en este episodio y contra la verdad de quien estaba comprometido, tiene
       que acertar al menos una vez, acertar mas que fallar, y acertar al menos el doble de
       lo que acertaria disparar sobre cualquier host que tuvo alguna alerta.

    Devuelve tambien la `Discriminacion`, que se guarda junto a la leccion: sin ella no se
    puede auditar despues por que una leccion entro.

    Levanta `ErrorDeReflexion` con el motivo, que es lo que se le devuelve al modelo en el
    unico reintento antes de descartarla.
    """
    n = leccion.palabras()
    if n > MAX_PALABRAS_V2:
        raise ErrorDeReflexion(f"{n} palabras de texto libre; el tope son {MAX_PALABRAS_V2}")
    d = evaluar(
        leccion.patron,
        alertas,
        comprometidos_por,
        perfil=leccion.perfil_atacante_estimado,
        turno_deteccion=turno_deteccion,
    )
    if not d.discrimina:
        fallo = ErrorDeReflexion(d.motivo() or "el patron no discrimina")
        # La medicion viaja pegada al rechazo: quien la atrape puede guardarla en el JSONL
        # y contar despues **por que** se cayeron las lecciones, que es la pregunta de la
        # fase 4b, sin gastar una sola llamada mas.
        fallo.discriminacion = d
        raise fallo
    return leccion, d


def extraer(texto: str) -> Leccion:
    """Saca la leccion de la respuesta del modelo. Tolera prosa y cercas de codigo."""
    crudo = texto.strip()
    if "```" in crudo:
        bloques = re.findall(r"```(?:json)?\s*(.*?)```", crudo, re.S)
        if bloques:
            crudo = bloques[0].strip()
    ini, fin = crudo.find("{"), crudo.rfind("}")
    if ini == -1 or fin <= ini:
        raise ErrorDeReflexion("la respuesta no trae ningun objeto JSON")
    try:
        datos = json.loads(crudo[ini : fin + 1])
    except json.JSONDecodeError as e:
        raise ErrorDeReflexion(f"JSON invalido: {e}") from e
    if not isinstance(datos, dict):
        raise ErrorDeReflexion("el JSON no es un objeto")
    try:
        return Leccion.model_validate(datos)
    except ValidationError as e:
        # Compacto a proposito: esto se le devuelve al modelo en el reintento, y el volcado
        # entero de pydantic son ~15 lineas por campo que no ayudan a corregir.
        fallos = "; ".join(
            f"{'.'.join(str(p) for p in err['loc']) or 'leccion'}: {err['msg']}"
            for err in e.errors()
        )
        raise ErrorDeReflexion(fallos) from e
    except ErrorDePatron as e:
        raise ErrorDeReflexion(str(e)) from e


def nueva_id_leccion() -> str:
    return f"lec_{uuid.uuid4().hex[:12]}"
