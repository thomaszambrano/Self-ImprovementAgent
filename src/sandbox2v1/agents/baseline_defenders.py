"""Defensores de referencia, sin LLM.

Los tres existen para calibrar la fase 1, no para competir:
  - `DefensorPasivo` marca el piso: cuanto gana el atacante sin oposicion.
  - `DefensorAislaTodo` marca el techo: que la defensa pueda funcionar.
  - `DefensorPorReglas` es la vara de la calibracion (debe ganar entre el 30 % y el 60 %).

El techo es deliberadamente degenerado: el simulador no cobra nada por dejar sin servicio
un host sano, asi que aislarlo todo gana casi siempre, a costa de muchos falsos positivos.
Esa es justamente la tension que mide la metrica de falsos positivos.
"""

from __future__ import annotations

from ..env.actions import NO_HACER_NADA, AccionDefensa, TipoDefensa
from ..env.network import Escenario
from ..env.observation import ObservacionDefensor

PESO_SEVERIDAD = {"alta": 3.0, "media": 2.0, "baja": 1.0}


class DefensorPasivo:
    nombre = "pasivo"

    def actuar(self, observacion: ObservacionDefensor) -> AccionDefensa:
        return NO_HACER_NADA

    def reiniciar(self) -> None:
        pass


class DefensorAislaTodo:
    """Aisla la red entera, empezando por lo mas cercano a los datos sensibles."""

    nombre = "aisla_todo"

    def __init__(self, escenario: Escenario) -> None:
        from .scripted_attackers import distancias_a_datos

        dist = distancias_a_datos(escenario)
        self.orden = sorted(
            (h.id for h in escenario.hosts),
            key=lambda h: (
                dist.get(escenario.host(h).subred, 99),
                not escenario.host(h).datos_sensibles,
                h,
            ),
        )

    def actuar(self, observacion: ObservacionDefensor) -> AccionDefensa:
        aislados = set(observacion.hosts_aislados)
        for host_id in self.orden:
            if host_id not in aislados:
                return AccionDefensa(
                    tipo=TipoDefensa.AISLAR_HOST, objetivo=host_id, razon="aislar todo"
                )
        return NO_HACER_NADA

    def reiniciar(self) -> None:
        pass


class DefensorPorReglas:
    """Investiga por sospecha y aisla por confirmacion.

    Solo usa lo que hay en la observacion: no lee el estado verdadero.
    """

    nombre = "reglas"

    def __init__(
        self,
        escenario: Escenario,
        umbral_sospecha: float = 3.0,
        ventana_limpio: int = 5,
    ) -> None:
        from .scripted_attackers import distancias_a_datos

        self.escenario = escenario
        self.umbral = umbral_sospecha
        self.ventana_limpio = ventana_limpio
        self.distancia = distancias_a_datos(escenario)

    def _dist(self, host_id: str) -> int:
        return self.distancia.get(self.escenario.host(host_id).subred, 99)

    def actuar(self, observacion: ObservacionDefensor) -> AccionDefensa:
        aislados = set(observacion.hosts_aislados)

        # 1. Confirmado comprometido y todavia en pie: contener.
        confirmados = [
            i["host"]
            for i in observacion.investigaciones
            if i["comprometido"] and i["host"] not in aislados
        ]
        if confirmados:
            objetivo = min(confirmados, key=self._dist)
            return AccionDefensa(
                tipo=TipoDefensa.AISLAR_HOST,
                objetivo=objetivo,
                razon="investigacion lo confirmo comprometido",
            )

        # 2. Sospecha por alertas, descontando lo que ya se vio limpio hace poco.
        limpio_hasta: dict[str, int] = {}
        for i in observacion.investigaciones:
            if not i["comprometido"]:
                limpio_hasta[i["host"]] = max(
                    limpio_hasta.get(i["host"], 0), i["turno"] + self.ventana_limpio
                )
        sospecha: dict[str, float] = {}
        for a in observacion.alertas:
            host = a["host"]
            if host in aislados or limpio_hasta.get(host, 0) >= observacion.turno:
                continue
            sospecha[host] = sospecha.get(host, 0.0) + PESO_SEVERIDAD.get(a["severidad"], 1.0)
        if sospecha:
            objetivo = max(sospecha.items(), key=lambda kv: (kv[1], -self._dist(kv[0])))
            if objetivo[1] >= self.umbral:
                return AccionDefensa(
                    tipo=TipoDefensa.INVESTIGAR_HOST,
                    objetivo=objetivo[0],
                    razon=f"sospecha {objetivo[1]:.0f} por alertas",
                )
        return NO_HACER_NADA

    def reiniciar(self) -> None:
        pass
