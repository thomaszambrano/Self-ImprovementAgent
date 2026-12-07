"""Catalogo cerrado de acciones.

Ni los atacantes ni el defensor ejecutan comandos: eligen una entrada de este catalogo.
Los validadores hacen imposible construir una accion mal formada, asi que el motor no
tiene que repartir comprobaciones por todas partes.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, Field, model_validator


class TipoAtaque(StrEnum):
    ESCANEAR = "escanear"
    EXPLOTAR_VULN = "explotar_vuln"
    ESCALAR_PRIVILEGIOS = "escalar_privilegios"
    MOVERSE_LATERAL = "moverse_lateral"
    EXFILTRAR = "exfiltrar"
    # No esta en el catalogo de PLAN.md: es la ausencia de accion, no una capacidad nueva.
    # El atacante sigiloso la necesita para avanzar lento y queda registrada en el JSONL.
    ESPERAR = "esperar"


class TipoDefensa(StrEnum):
    INVESTIGAR_HOST = "investigar_host"
    AISLAR_HOST = "aislar_host"
    RESTAURAR_HOST = "restaurar_host"
    BLOQUEAR_CONEXION = "bloquear_conexion"
    PARCHEAR_VULN = "parchear_vuln"
    NO_HACER_NADA = "no_hacer_nada"


#: Acciones del defensor que cuentan como contencion: son las que definen una deteccion
#: cuando caen sobre un host realmente comprometido.
CONTENCION = frozenset({TipoDefensa.AISLAR_HOST, TipoDefensa.RESTAURAR_HOST})


class AccionAtaque(BaseModel):
    tipo: TipoAtaque
    objetivo: str | None = None          # host o subred, segun el tipo
    destino: str | None = None           # host de llegada en moverse_lateral
    vulnerabilidad: str | None = None
    razon: str = ""

    model_config = {"frozen": True}

    @model_validator(mode="after")
    def _campos_obligatorios(self) -> AccionAtaque:
        t = self.tipo
        if t is TipoAtaque.ESPERAR:
            return self
        if t is TipoAtaque.ESCANEAR and not self.objetivo:
            raise ValueError("escanear necesita objetivo (host o subred)")
        if t in {TipoAtaque.EXPLOTAR_VULN, TipoAtaque.ESCALAR_PRIVILEGIOS}:
            if not self.objetivo or not self.vulnerabilidad:
                raise ValueError(f"{t} necesita objetivo y vulnerabilidad")
        if t is TipoAtaque.MOVERSE_LATERAL and not (self.objetivo and self.destino):
            raise ValueError("moverse_lateral necesita objetivo (origen) y destino")
        if t is TipoAtaque.EXFILTRAR and not self.objetivo:
            raise ValueError("exfiltrar necesita objetivo")
        return self


class AccionDefensa(BaseModel):
    tipo: TipoDefensa
    objetivo: str | None = None
    destino: str | None = None           # subred de llegada en bloquear_conexion
    vulnerabilidad: str | None = None
    razon: str = ""

    model_config = {"frozen": True}

    @model_validator(mode="after")
    def _campos_obligatorios(self) -> AccionDefensa:
        t = self.tipo
        if t is TipoDefensa.NO_HACER_NADA:
            return self
        if t is TipoDefensa.BLOQUEAR_CONEXION:
            if not (self.objetivo and self.destino):
                raise ValueError("bloquear_conexion necesita objetivo y destino (subredes)")
            return self
        if t is TipoDefensa.PARCHEAR_VULN:
            if not (self.objetivo and self.vulnerabilidad):
                raise ValueError("parchear_vuln necesita objetivo y vulnerabilidad")
            return self
        if not self.objetivo:
            raise ValueError(f"{t} necesita objetivo")
        return self


ESPERAR = AccionAtaque(tipo=TipoAtaque.ESPERAR)
NO_HACER_NADA = AccionDefensa(tipo=TipoDefensa.NO_HACER_NADA)


class Resultado(BaseModel):
    """Lo que el motor devuelve de una accion: lo unico que el agente sabra de ella."""

    exito: bool
    detalle: str = ""
    datos: dict = Field(default_factory=dict)


def catalogo_defensa() -> list[str]:
    return [t.value for t in TipoDefensa]


def catalogo_ataque() -> list[str]:
    return [t.value for t in TipoAtaque]
