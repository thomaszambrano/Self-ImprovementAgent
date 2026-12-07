"""Generacion de alertas con ruido y falsos positivos.

Regla de diseno: una alerta falsa es indistinguible de una verdadera para el defensor.
Mismos tipos, mismas severidades y pueden caer sobre cualquier host, comprometido o no.
Si las falsas solo cayeran sobre hosts limpios, cualquier alerta probaria compromiso y la
deteccion seria trivial. El campo `es_falsa` es estado verdadero y lo filtra observation.py.
"""

from __future__ import annotations

import random
from typing import Literal

from pydantic import BaseModel

from .actions import TipoAtaque
from .network import Escenario

Severidad = Literal["baja", "media", "alta"]

#: Tipo de alerta y severidad que produce cada accion de ataque.
ALERTA_DE_ACCION: dict[TipoAtaque, tuple[str, Severidad]] = {
    TipoAtaque.ESCANEAR: ("ALERTA_ESCANEO_RED", "baja"),
    TipoAtaque.EXPLOTAR_VULN: ("ALERTA_EXPLOTACION_SERVICIO", "alta"),
    TipoAtaque.ESCALAR_PRIVILEGIOS: ("ALERTA_PRIVILEGIO_INUSUAL", "media"),
    TipoAtaque.MOVERSE_LATERAL: ("ALERTA_SESION_REMOTA", "media"),
    TipoAtaque.EXFILTRAR: ("ALERTA_TRANSFERENCIA_GRANDE", "alta"),
}

#: Catalogo del que salen las alertas de fondo. Es el mismo universo de tipos que las
#: verdaderas, a proposito.
TIPOS_DE_FONDO: tuple[tuple[str, Severidad], ...] = (
    ("ALERTA_ESCANEO_RED", "baja"),
    ("ALERTA_LOGIN_FALLIDO", "baja"),
    ("ALERTA_SESION_REMOTA", "media"),
    ("ALERTA_PRIVILEGIO_INUSUAL", "media"),
    ("ALERTA_EXPLOTACION_SERVICIO", "alta"),
    ("ALERTA_TRANSFERENCIA_GRANDE", "alta"),
)

TIPOS_ALERTA: tuple[str, ...] = tuple(
    sorted({t for t, _ in ALERTA_DE_ACCION.values()} | {t for t, _ in TIPOS_DE_FONDO})
)


class Alerta(BaseModel):
    turno: int
    tipo: str
    host: str
    subred: str
    severidad: Severidad
    es_falsa: bool = False  # VERDAD: nunca se entrega al defensor

    model_config = {"frozen": True}

    def vista_defensor(self) -> dict:
        """La alerta sin el campo de verdad."""
        return {
            "turno": self.turno,
            "tipo": self.tipo,
            "host": self.host,
            "subred": self.subred,
            "severidad": self.severidad,
        }


class Telemetria:
    """Traduce acciones de ataque en alertas y agrega ruido de fondo."""

    def __init__(self, escenario: Escenario, rng: random.Random) -> None:
        self.escenario = escenario
        self.rng = rng
        self.cfg = escenario.telemetria

    def _probabilidad(self, ruido: float, host_id: str) -> float:
        host = self.escenario.host(host_id)
        p = ruido * host.factor_deteccion * self.cfg.factor_deteccion_global
        return min(1.0, max(self.cfg.probabilidad_alerta_minima, p))

    def por_accion(
        self, turno: int, tipo: TipoAtaque, host_id: str, ruido: float
    ) -> list[Alerta]:
        """Alerta verdadera, si el dado la dispara. El host es donde se nota la accion."""
        if tipo not in ALERTA_DE_ACCION:
            return []
        if self.rng.random() >= self._probabilidad(ruido, host_id):
            return []
        nombre, severidad = ALERTA_DE_ACCION[tipo]
        return [
            Alerta(
                turno=turno,
                tipo=nombre,
                host=host_id,
                subred=self.escenario.host(host_id).subred,
                severidad=severidad,
                es_falsa=False,
            )
        ]

    def intento_fallido(self, turno: int, host_id: str, ruido: float) -> list[Alerta]:
        """Un intento que no funciona deja rastro de login fallido con mas facilidad."""
        if self.rng.random() >= self._probabilidad(ruido, host_id):
            return []
        return [
            Alerta(
                turno=turno,
                tipo="ALERTA_LOGIN_FALLIDO",
                host=host_id,
                subred=self.escenario.host(host_id).subred,
                severidad="baja",
                es_falsa=False,
            )
        ]

    def de_fondo(self, turno: int) -> list[Alerta]:
        """Alertas falsas: la fuente de falsos positivos del defensor."""
        cuantas = self._poisson(self.cfg.alertas_falsas_por_turno)
        hosts = self.escenario.hosts
        pesos = [h.factor_deteccion for h in hosts]
        salida: list[Alerta] = []
        for _ in range(cuantas):
            host = self.rng.choices(hosts, weights=pesos, k=1)[0]
            tipo, severidad = self.rng.choice(TIPOS_DE_FONDO)
            salida.append(
                Alerta(
                    turno=turno,
                    tipo=tipo,
                    host=host.id,
                    subred=host.subred,
                    severidad=severidad,
                    es_falsa=True,
                )
            )
        return salida

    def _poisson(self, media: float) -> int:
        """Knuth, para no arrastrar numpy solo por esto."""
        if media <= 0:
            return 0
        import math

        limite, k, p = math.exp(-media), 0, 1.0
        while True:
            p *= self.rng.random()
            if p <= limite:
                return k
            k += 1
