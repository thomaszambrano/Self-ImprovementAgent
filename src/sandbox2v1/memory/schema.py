"""Lo que se guarda en la memoria, y la validacion que decide si algo merece guardarse.

El riesgo real de este proyecto no es que la memoria falle: es que produzca lecciones
genericas -"hay que investigar antes de aislar"- que suenan bien y no cambian ninguna
decision. Si la condicion C se llena de eso, la fase 4 mide la verbosidad del modelo y no
la reflexion. Por eso la validacion de aqui es dura y es codigo, no una recomendacion en
el prompt: una reflexion que no cite una alerta que de verdad ocurrio en ese episodio y
una accion del catalogo cerrado **no se guarda**.

Tres invariantes que el resto del paquete da por hechas:

- Toda fila lleva `(condicion, semilla)`. La memoria no cruza ni condiciones ni semillas,
  asi que una secuencia nunca puede contaminar a otra.
- El vector se guarda junto al texto, en la misma fila. No hay un indice aparte que se
  pueda desincronizar.
- Las tablas no se borran ni se migran en caliente: `MEMORIA_SQL` se aplica con
  `CREATE TABLE IF NOT EXISTS`, y cambiar el esquema significa un archivo nuevo.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import datetime, timezone
from typing import Iterable, Literal

from pydantic import BaseModel, Field, field_validator

from ..env.actions import TipoDefensa
from ..env.telemetry import TIPOS_ALERTA

#: Tope de palabras de una reflexion. Mas que un limite de coste es un limite de forma:
#: una leccion que no cabe en 120 palabras casi nunca es una regla, es un resumen.
MAX_PALABRAS = 120

#: Por encima de esto, dos reflexiones se consideran la misma y se fusionan sumando
#: evidencia en vez de duplicar. Sale de PLAN.md.
UMBRAL_FUSION = 0.92

#: Cuantas lecciones entran al prompt, y cuantas candidatas se traen antes de reordenar.
K_PROMPT = 3
K_CANDIDATAS = 20

ACCIONES = tuple(t.value for t in TipoDefensa)

PERFILES = ("sigiloso", "ruidoso", "ambos", "ninguno")

MEMORIA_SQL = """
CREATE TABLE IF NOT EXISTS episodios (
  id TEXT PRIMARY KEY,
  condicion TEXT NOT NULL,
  semilla INTEGER NOT NULL,
  indice_en_secuencia INTEGER NOT NULL,
  modelo_defensor TEXT,
  version_prompt TEXT,
  turnos INTEGER,
  hosts_comprometidos INTEGER,
  falsos_positivos INTEGER,
  exfiltracion INTEGER,
  turno_deteccion_sigiloso INTEGER,
  turno_deteccion_ruidoso INTEGER,
  tokens_entrada INTEGER,
  tokens_salida INTEGER,
  resumen TEXT,
  embedding_resumen BLOB,
  ruta_jsonl TEXT,
  creado TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reflexiones (
  id TEXT PRIMARY KEY,
  episodio_id TEXT NOT NULL REFERENCES episodios(id),
  condicion TEXT NOT NULL,
  semilla INTEGER NOT NULL,
  perfil_atacante TEXT,
  senales_clave TEXT NOT NULL,
  error_principal TEXT,
  leccion TEXT NOT NULL,
  accion_recomendada TEXT NOT NULL,
  confianza REAL NOT NULL,
  embedding BLOB NOT NULL,
  veces_recuperada INTEGER NOT NULL DEFAULT 0,
  veces_util INTEGER NOT NULL DEFAULT 0,
  evidencia INTEGER NOT NULL DEFAULT 1,
  archivada INTEGER NOT NULL DEFAULT 0,
  creado TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS recuperaciones (
  episodio_id TEXT NOT NULL,
  reflexion_id TEXT NOT NULL,
  turno INTEGER NOT NULL,
  puntaje_similitud REAL,
  puntaje_rerank REAL,
  posicion INTEGER
);

-- La memoria se consulta siempre acotada a (condicion, semilla): ese es el indice que
-- importa, y tenerlo explicito deja claro que ninguna consulta deberia prescindir de el.
CREATE INDEX IF NOT EXISTS ix_reflexiones_secuencia
  ON reflexiones (condicion, semilla, archivada);
CREATE INDEX IF NOT EXISTS ix_episodios_secuencia
  ON episodios (condicion, semilla, indice_en_secuencia);
CREATE INDEX IF NOT EXISTS ix_recuperaciones_episodio
  ON recuperaciones (episodio_id);
"""


#: Que guarda y que recupera cada condicion. Tenerlo como dato y no como `if` repartido
#: por el runner es lo que hace que "la condicion A no lee la memoria" sea comprobable de
#: un vistazo y en una sola prueba.
CONTENIDO_MEMORIA: dict[str, str | None] = {
    "sin_memoria": None,                        # A: no se guarda ni se recupera nada
    "memoria_sin_reflexion": "resumen",         # B: el resumen crudo del episodio
    "memoria_con_reflexion": "reflexion",       # C: la reflexion validada
    # C2, la fase 4b: el patron medido contra el ruido del propio episodio. Vive en
    # `schema_v2.py` y `store_v2.py`, en tablas aparte, para que las corridas de las fases
    # 3 y 4 se sigan leyendo igual. Esta entrada es lo unico que la v1 necesita saber de
    # ella: que usa memoria y que lo que guarda no es ni un resumen ni una reflexion.
    "memoria_con_patron": "patron",             # C2: la leccion con patron evaluable
}


def usa_memoria(condicion: str) -> bool:
    """Si esta condicion lee o escribe memoria entre episodios.

    Unica fuente de esa decision. Si alguna vez devuelve True para `sin_memoria`, el
    control del experimento deja de ser un control y la comparacion A/B/C no vale nada.
    """
    if condicion not in CONTENIDO_MEMORIA:
        raise ValueError(f"condicion {condicion!r}; esperaba una de {sorted(CONTENIDO_MEMORIA)}")
    return CONTENIDO_MEMORIA[condicion] is not None


def que_guarda(condicion: str) -> str | None:
    """"resumen", "reflexion" o None. Lo que distingue B de C."""
    if condicion not in CONTENIDO_MEMORIA:
        raise ValueError(f"condicion {condicion!r}; esperaba una de {sorted(CONTENIDO_MEMORIA)}")
    return CONTENIDO_MEMORIA[condicion]


def nuevo_id(prefijo: str) -> str:
    return f"{prefijo}_{uuid.uuid4().hex[:12]}"


def ahora() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class ErrorDeReflexion(ValueError):
    """La reflexion no cumple el esquema o no es concreta. No se guarda."""


class Reflexion(BaseModel):
    """Lo que el defensor escribe al final de un episodio, con la verdad ya revelada.

    `leccion` se pide en forma de regla si-entonces a proposito: es lo que se embebe
    junto con `senales_clave`, para que la busqueda compare situaciones y no redaccion.
    """

    perfil_atacante_estimado: Literal["sigiloso", "ruidoso", "ambos", "ninguno"]
    senales_clave: list[str] = Field(min_length=1, max_length=4)
    error_principal: str = Field(min_length=1)
    leccion: str = Field(min_length=1)
    accion_recomendada: str
    confianza: float = Field(ge=0.0, le=1.0)

    @field_validator("accion_recomendada")
    @classmethod
    def _del_catalogo(cls, v: str) -> str:
        if v not in ACCIONES:
            raise ValueError(f"accion {v!r} fuera del catalogo {ACCIONES}")
        return v

    @field_validator("senales_clave")
    @classmethod
    def _senales_no_vacias(cls, v: list[str]) -> list[str]:
        limpias = [s.strip() for s in v if s and s.strip()]
        if not limpias:
            raise ValueError("senales_clave no puede venir vacia")
        return limpias

    def palabras(self) -> int:
        """Cuenta sobre el texto libre, no sobre el JSON: lo que se mide es la leccion."""
        libre = " ".join([self.error_principal, self.leccion, *self.senales_clave])
        return len(libre.split())

    def tipos_citados(self) -> set[str]:
        """Tipos de alerta nombrados en el texto libre, en mayusculas tal cual existen."""
        libre = " ".join([self.error_principal, self.leccion, *self.senales_clave]).upper()
        return {t for t in TIPOS_ALERTA if t in libre}

    def texto_a_embeber(self) -> str:
        """Situacion + regla. El perfil entra porque es parte de la situacion."""
        return " | ".join(
            [
                f"perfil: {self.perfil_atacante_estimado}",
                "senales: " + "; ".join(self.senales_clave),
                f"leccion: {self.leccion}",
                f"accion: {self.accion_recomendada}",
            ]
        )

    def como_bloque(self) -> str:
        """Como se ve dentro del prompt del defensor. Corto a proposito."""
        return (
            f"- Si {', '.join(self.senales_clave)} (atacante {self.perfil_atacante_estimado}): "
            f"{self.leccion} → {self.accion_recomendada} "
            f"[confianza {self.confianza:.1f}]"
        )


def validar(reflexion: Reflexion, tipos_del_episodio: Iterable[str]) -> Reflexion:
    """Decide si una reflexion merece entrar en la memoria.

    Tres filtros, los tres de PLAN.md, y ninguno es opcional:

    1. Cita al menos un tipo de alerta **que ocurrio en ese episodio**. No basta con
       nombrar un tipo que existe en el catalogo: si el defensor nunca vio esa alerta, la
       leccion no sale de lo que vivio, sale de lo que imagina.
    2. La accion recomendada esta en el catalogo cerrado (ya lo exige el modelo, aqui solo
       queda registrado como parte de la regla).
    3. No pasa de `MAX_PALABRAS`.

    Levanta `ErrorDeReflexion` con el motivo, que es lo que se le devuelve al modelo en el
    unico reintento antes de descartarla.
    """
    reales = {t.upper() for t in tipos_del_episodio}
    citados = reflexion.tipos_citados()
    if not citados:
        raise ErrorDeReflexion(
            "la reflexion no cita ningun tipo de alerta; nombra al menos uno de los que "
            f"aparecieron en el episodio: {sorted(reales) or 'ninguno'}"
        )
    if not (citados & reales):
        raise ErrorDeReflexion(
            f"cita {sorted(citados)}, que no ocurrieron en este episodio. Los que si "
            f"ocurrieron: {sorted(reales) or 'ninguno'}"
        )
    n = reflexion.palabras()
    if n > MAX_PALABRAS:
        raise ErrorDeReflexion(f"{n} palabras; el tope son {MAX_PALABRAS}")
    return reflexion


def extraer(texto: str) -> Reflexion:
    """Saca la reflexion de la respuesta del modelo. Tolera prosa y cercas de codigo."""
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
        return Reflexion.model_validate(datos)
    except Exception as e:  # pydantic ValidationError u otra
        raise ErrorDeReflexion(str(e)) from e
