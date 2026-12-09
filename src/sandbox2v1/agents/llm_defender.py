"""El defensor LLM: traduce una observacion parcial en una accion del catalogo cerrado.

Lo que este modulo cuida, y que no es decoracion:

- **La frontera de informacion.** Solo recibe `ObservacionDefensor.a_texto()`. No tiene
  acceso al motor ni al escenario completo, asi que no hay forma de que la verdad se
  cuele en el prompt aunque alguien se equivoque editando esto.
- **Un JSON malo no rompe el episodio.** Se valida con Pydantic; si falla, un reintento
  con el error puesto delante y luego `no_hacer_nada`, contado como error. La tasa de
  error es una metrica, no un detalle de implementacion.
- **Se puede rehacer sin el LLM.** Cada turno registra la version del prompt, el modelo
  exacto, los tokens y si la respuesta salio de la cache.
- **La memoria entra por un solo sitio.** `bloque_memoria` es lo unico que cambia entre
  las condiciones A, B y C de la fase 3. Todo lo demas se queda fijo.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from ..env.actions import NO_HACER_NADA, AccionDefensa, TipoDefensa, catalogo_defensa
from ..env.observation import ObservacionDefensor
from .llm_client import RespuestaChat, chat, modelo_de_rol

RAIZ = Path(__file__).resolve().parents[3]
DIR_PROMPTS = RAIZ / "prompts"
TURNOS_DE_HISTORIAL = 6


class ErrorDeFormato(ValueError):
    """La respuesta del modelo no es una accion valida del catalogo."""


class Plantilla(BaseModel):
    version: str
    sistema: str
    usuario: str

    @classmethod
    def cargar(cls, version: str = "defensor_v1", directorio: Path | None = None) -> "Plantilla":
        ruta = (directorio or DIR_PROMPTS) / f"{version}.md"
        if not ruta.exists():
            raise FileNotFoundError(f"falta la plantilla {ruta}")
        texto = ruta.read_text(encoding="utf-8")
        partes = {
            m.group(1): m.group(2).strip()
            for m in re.finditer(r"^=== (\w+)\n(.*?)(?=^=== |\Z)", texto, re.S | re.M)
        }
        faltan = {"sistema", "usuario"} - set(partes)
        if faltan:
            raise ValueError(f"{ruta} no tiene las secciones {sorted(faltan)}")
        return cls(version=version, sistema=partes["sistema"], usuario=partes["usuario"])


class RespuestaDefensor(BaseModel):
    """Lo que el modelo tiene que devolver. Pydantic es la unica puerta de entrada."""

    accion: str
    objetivo: str | None = None
    destino: str | None = None
    vulnerabilidad: str | None = None
    razon: str = ""

    def a_accion(self) -> AccionDefensa:
        nombre = (self.accion or "").strip().lower()
        if nombre not in catalogo_defensa():
            raise ErrorDeFormato(f"'{self.accion}' no esta en el catalogo")
        limpio = lambda v: (v or "").strip() or None  # noqa: E731
        try:
            # AccionDefensa valida los campos obligatorios de cada tipo; que ese chequeo
            # viva en el motor y no aqui es lo que impide que el defensor LLM y los
            # guionizados jueguen con reglas distintas.
            return AccionDefensa(
                tipo=TipoDefensa(nombre),
                objetivo=limpio(self.objetivo),
                destino=limpio(self.destino),
                vulnerabilidad=limpio(self.vulnerabilidad),
                razon=(self.razon or "")[:200],
            )
        except ValidationError as e:
            raise ErrorDeFormato(str(e)) from e


def extraer_json(texto: str) -> dict[str, Any]:
    """Saca el objeto JSON de la respuesta aunque venga envuelto en prosa o en ```."""
    t = texto.strip()
    if t.startswith("```"):
        t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t, flags=re.S)
    try:
        datos = json.loads(t)
    except json.JSONDecodeError:
        i, j = t.find("{"), t.rfind("}")
        if i == -1 or j <= i:
            raise ErrorDeFormato(f"sin JSON en la respuesta: {t[:120]!r}") from None
        try:
            datos = json.loads(t[i : j + 1])
        except json.JSONDecodeError as e:
            raise ErrorDeFormato(f"JSON invalido: {e}") from e
    if not isinstance(datos, dict):
        raise ErrorDeFormato("el JSON de nivel superior tiene que ser un objeto")
    return datos


class TurnoLLM(BaseModel):
    """Una llamada, con todo lo necesario para rehacer la tabla sin el endpoint."""

    turno: int
    accion: dict
    razon: str = ""
    intentos: int = 1
    error: str | None = None
    # El identificador que **devolvio** el endpoint, que no siempre es el que se pidio:
    # un alias puede resolverse a una variante concreta. CLAUDE.md exige guardar el
    # modelo exacto, y el exacto es este. Vacio si la respuesta no lo trajo.
    modelo_devuelto: str = ""
    tokens_entrada: int = 0
    tokens_salida: int = 0
    desde_cache: bool = False
    latencia_s: float = 0.0


class DefensorLLM:
    """Implementa el protocolo `Agente`: nombre, actuar(observacion), reiniciar()."""

    def __init__(
        self,
        modelo: str | None = None,
        *,
        nombre: str = "defensor_llm",
        version_prompt: str = "defensor_v1",
        semilla: int | None = None,
        temperatura: float | None = None,
        pensar: bool = False,
        turnos_de_historial: int = TURNOS_DE_HISTORIAL,
    ) -> None:
        self.nombre = nombre
        self.modelo = modelo or modelo_de_rol("defensor")
        self.plantilla = Plantilla.cargar(version_prompt)
        self.semilla = semilla
        self.temperatura = temperatura
        self.pensar = pensar
        self.turnos_de_historial = turnos_de_historial
        self.bloque_memoria = ""  # lo llena la fase 3; en la condicion A se queda vacio
        self.turnos: list[TurnoLLM] = []
        self._historial: list[str] = []

    # --- contabilidad -----------------------------------------------------------

    @property
    def tokens_entrada(self) -> int:
        return sum(t.tokens_entrada for t in self.turnos)

    @property
    def tokens_salida(self) -> int:
        return sum(t.tokens_salida for t in self.turnos)

    @property
    def errores_de_formato(self) -> int:
        return sum(1 for t in self.turnos if t.error)

    def reiniciar(self) -> None:
        self.turnos.clear()
        self._historial.clear()

    # --- prompt -----------------------------------------------------------------

    def _historial_texto(self) -> str:
        if not self._historial:
            return ""
        recientes = self._historial[-self.turnos_de_historial :]
        omitidos = len(self._historial) - len(recientes)
        # El historial se recorta en vez de resumirse: resumir con el LLM costaria otra
        # llamada por turno y meteria una variable mas entre las condiciones.
        cabecera = f"\nTus ultimas acciones (de {len(self._historial)}" + (
            f", se omiten las {omitidos} primeras):\n" if omitidos else "):\n"
        )
        return cabecera + "\n".join(f"  {l}" for l in recientes) + "\n"

    def construir_mensajes(self, obs: ObservacionDefensor, aviso: str = "") -> list[dict[str, str]]:
        usuario = self.plantilla.usuario.format(
            memoria=self.bloque_memoria,
            observacion=obs.a_texto(),
            historial=self._historial_texto(),
        )
        if aviso:
            usuario = f"{aviso}\n\n{usuario}"
        return [
            {"role": "system", "content": self.plantilla.sistema},
            {"role": "user", "content": usuario},
        ]

    # --- decision ---------------------------------------------------------------

    def _llamar(self, mensajes: list[dict[str, str]]) -> RespuestaChat:
        return chat(
            self.modelo,
            mensajes,
            formato_json=True,
            pensar=self.pensar,
            semilla=self.semilla,
            temperatura=self.temperatura,
        )

    def actuar(self, obs: ObservacionDefensor) -> AccionDefensa:
        aviso, ultimo_error = "", None
        entrada = salida = 0
        latencia = 0.0
        cache = True
        devuelto = ""
        # Un reintento y despues no_hacer_nada, como decide PLAN.md. Que el fallback sea
        # pasar turno y no una accion util es deliberado: un defensor que no sabe
        # responder no deberia parecer mejor de lo que es.
        for intento in (1, 2):
            try:
                r = self._llamar(self.construir_mensajes(obs, aviso))
                entrada += r.tokens_entrada
                salida += r.tokens_salida
                latencia += r.latencia_s
                cache = cache and r.desde_cache
                devuelto = r.modelo or devuelto
                accion = RespuestaDefensor.model_validate(extraer_json(r.texto)).a_accion()
            except (ErrorDeFormato, ValidationError) as e:
                ultimo_error = str(e)[:300]
                aviso = (
                    "Tu respuesta anterior no se pudo usar: "
                    f"{ultimo_error}. Responde SOLO el objeto JSON pedido."
                )
                continue
            self._anotar(obs, accion, intento, None, entrada, salida, cache, latencia,
                         devuelto)
            return accion
        self._anotar(obs, NO_HACER_NADA, 2, ultimo_error, entrada, salida, cache, latencia,
                     devuelto)
        return NO_HACER_NADA

    def _anotar(
        self,
        obs: ObservacionDefensor,
        accion: AccionDefensa,
        intentos: int,
        error: str | None,
        entrada: int,
        salida: int,
        cache: bool,
        latencia: float,
        modelo_devuelto: str = "",
    ) -> None:
        self.turnos.append(
            TurnoLLM(
                turno=obs.turno,
                accion=accion.model_dump(mode="json"),
                razon=accion.razon or "",
                intentos=intentos,
                error=error,
                tokens_entrada=entrada,
                tokens_salida=salida,
                desde_cache=cache,
                latencia_s=round(latencia, 3),
                modelo_devuelto=modelo_devuelto,
            )
        )
        detalle = accion.objetivo or ""
        if accion.destino:
            detalle += f" -> {accion.destino}"
        if accion.vulnerabilidad:
            detalle += f" ({accion.vulnerabilidad})"
        self._historial.append(f"t{obs.turno}: {accion.tipo.value} {detalle}".rstrip())
