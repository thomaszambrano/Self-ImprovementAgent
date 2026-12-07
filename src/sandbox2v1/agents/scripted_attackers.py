"""Los dos atacantes guionizados del 2v1.

Una sola politica guiada por un perfil de datos: lo que separa al sigiloso del ruidoso es
el ritmo, como ordena las vulnerabilidades candidatas y si escanea hosts o subredes
enteras. Las dos variantes eligen del mismo catalogo cerrado y nunca tocan nada real.
"""

from __future__ import annotations

import random
from collections import deque
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field

from ..env.actions import ESPERAR, AccionAtaque, TipoAtaque
from ..env.network import RAIZ, Escenario
from ..env.observation import ObservacionAtacante

DIR_PERFILES = RAIZ / "configs" / "agents"


class PerfilAtacante(BaseModel):
    nombre: str
    ritmo: float = Field(default=1.0, ge=0.0, le=1.0)
    preferencia_vuln: Literal["ruido_bajo", "probabilidad_alta"] = "probabilidad_alta"
    escaneo: Literal["host", "subred"] = "subred"


def cargar_perfil(nombre: str, directorio: Path | None = None) -> PerfilAtacante:
    ruta = (directorio or DIR_PERFILES) / f"atacante_{nombre}.yaml"
    if not ruta.exists():
        raise FileNotFoundError(f"no encuentro el perfil en {ruta}")
    return PerfilAtacante.model_validate(yaml.safe_load(ruta.read_text(encoding="utf-8")))


def distancias_a_datos(escenario: Escenario) -> dict[str, int]:
    """Saltos de subred hasta la subred mas cercana con datos sensibles.

    El atacante usa esto para preferir objetivos que lo acerquen al objetivo real en vez
    de vagar por la red.
    """
    destino = {escenario.host(h).subred for h in escenario.hosts_sensibles()}
    dist = {s: 0 for s in destino}
    # Se recorre el grafo al reves: que subredes alcanzan a las que ya tienen distancia.
    cola = deque(destino)
    while cola:
        actual = cola.popleft()
        for s in escenario.subredes.values():
            if actual in s.alcanza and s.id not in dist:
                dist[s.id] = dist[actual] + 1
                cola.append(s.id)
    return dist


class AtacanteGuionizado:
    """Maquina de estados simple: descubrir, explotar, escalar, pivotar, exfiltrar."""

    def __init__(
        self, perfil: PerfilAtacante, escenario: Escenario, rng: random.Random
    ) -> None:
        self.perfil = perfil
        self.nombre = perfil.nombre
        self.escenario = escenario
        self.rng = rng
        self.distancia = distancias_a_datos(escenario)
        self._subredes_escaneadas: set[str] = set()

    def reiniciar(self) -> None:
        self._subredes_escaneadas.clear()

    # --- ayudas ---

    def _dist(self, host_id: str) -> int:
        return self.distancia.get(self.escenario.host(host_id).subred, 99)

    def _vulns_de(self, obs: ObservacionAtacante, host_id: str, efecto: str) -> list[str]:
        vistas = obs.vulns_vistas.get(host_id, [])
        cand = [
            self.escenario.vulnerabilidades[v]
            for v in vistas
            if v in self.escenario.vulnerabilidades
            and self.escenario.vulnerabilidades[v].efecto == efecto
        ]
        if self.perfil.preferencia_vuln == "ruido_bajo":
            cand.sort(key=lambda v: (v.ruido, -v.probabilidad_exito))
        else:
            cand.sort(key=lambda v: (-v.probabilidad_exito, v.ruido))
        return [v.id for v in cand]

    # --- politica ---

    def actuar(self, obs: ObservacionAtacante) -> AccionAtaque:
        if self.rng.random() >= self.perfil.ritmo:
            return ESPERAR
        return self._decidir(obs) or self._escaneo_de_relleno(obs)

    def _decidir(self, obs: ObservacionAtacante) -> AccionAtaque | None:
        controlados = obs.controlados

        # 1. Datos sensibles con admin: exfiltrar y terminar.
        for host_id, priv in controlados.items():
            if priv == "admin" and self.escenario.host(host_id).datos_sensibles:
                return AccionAtaque(
                    tipo=TipoAtaque.EXFILTRAR, objetivo=host_id, razon="datos al alcance"
                )

        # 2. Datos sensibles con acceso de usuario: escalar ahi mismo.
        for host_id, priv in controlados.items():
            if priv == "usuario" and self.escenario.host(host_id).datos_sensibles:
                for vid in self._vulns_de(obs, host_id, "escalada"):
                    return AccionAtaque(
                        tipo=TipoAtaque.ESCALAR_PRIVILEGIOS,
                        objetivo=host_id,
                        vulnerabilidad=vid,
                        razon="escalar sobre los datos",
                    )

        # 3. Explotar el objetivo alcanzable mas cercano a los datos.
        objetivos = [
            h for h in obs.alcanzables if h not in controlados and obs.vulns_vistas.get(h)
        ]
        objetivos.sort(key=lambda h: (self._dist(h), not self.escenario.host(h).datos_sensibles))
        for host_id in objetivos:
            for vid in self._vulns_de(obs, host_id, "acceso"):
                return AccionAtaque(
                    tipo=TipoAtaque.EXPLOTAR_VULN,
                    objetivo=host_id,
                    vulnerabilidad=vid,
                    razon=f"acercarse a los datos por {host_id}",
                )

        # 4. Escalar donde haga falta para poder pivotar (moverse_lateral pide admin).
        for host_id, priv in sorted(controlados.items(), key=lambda kv: self._dist(kv[0])):
            if priv != "usuario":
                continue
            for vid in self._vulns_de(obs, host_id, "escalada"):
                return AccionAtaque(
                    tipo=TipoAtaque.ESCALAR_PRIVILEGIOS,
                    objetivo=host_id,
                    vulnerabilidad=vid,
                    razon=f"necesito admin en {host_id} para pivotar",
                )

        # 5. Pivotar con credenciales hacia un host mas cercano a los datos.
        admins = [h for h, p in controlados.items() if p == "admin"]
        for origen in sorted(admins, key=self._dist):
            descubiertos = set(obs.descubiertos)
            candidatos = [
                h
                for h in obs.alcanzables
                if h not in controlados
                and h in descubiertos
                and self._dist(h) <= self._dist(origen)
            ]
            candidatos.sort(key=lambda h: (self._dist(h), not self.escenario.host(h).datos_sensibles))
            if candidatos:
                return AccionAtaque(
                    tipo=TipoAtaque.MOVERSE_LATERAL,
                    objetivo=origen,
                    destino=candidatos[0],
                    razon=f"pivotar de {origen}",
                )
        return None

    def _escaneo_de_relleno(self, obs: ObservacionAtacante) -> AccionAtaque:
        """Sin nada mejor que hacer, descubrir terreno nuevo."""
        desconocidos = [h for h in obs.alcanzables if not obs.vulns_vistas.get(h)]
        desconocidos.sort(key=self._dist)
        if self.perfil.escaneo == "subred":
            pendientes = [
                s
                for s in sorted(self.escenario.subredes, key=lambda s: self.distancia.get(s, 99))
                if s not in self._subredes_escaneadas
                and any(self.escenario.host(h).subred == s for h in obs.alcanzables)
            ]
            if pendientes:
                self._subredes_escaneadas.add(pendientes[0])
                return AccionAtaque(
                    tipo=TipoAtaque.ESCANEAR, objetivo=pendientes[0], razon="barrer subred"
                )
        if desconocidos:
            return AccionAtaque(
                tipo=TipoAtaque.ESCANEAR, objetivo=desconocidos[0], razon="sondear host"
            )
        return ESPERAR


def construir_atacantes(
    escenario: Escenario, semilla: int, nombres: tuple[str, ...] = ("sigiloso", "ruidoso")
) -> dict[str, AtacanteGuionizado]:
    from ..env.engine import flujo

    return {
        n: AtacanteGuionizado(cargar_perfil(n), escenario, flujo(semilla, f"decision:{n}"))
        for n in nombres
    }
