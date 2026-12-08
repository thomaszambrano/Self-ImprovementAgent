"""Los dos atacantes guionizados del 2v1.

Una sola politica guiada por un perfil de datos: lo que separa al sigiloso del ruidoso es
el ritmo, como ordena las vulnerabilidades candidatas y si escanea hosts o subredes
enteras. Las dos variantes eligen del mismo catalogo cerrado y nunca tocan nada real.

Encima de eso va un eje de agresividad (`agresividad: 0..3`), que es la dificultad del
episodio. No es un cambio de una via: al subirlo hay que volver a calibrar, y dentro de
una comparacion A/B/C se queda fijo. Lo que mueve cada nivel esta en `NIVELES`.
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


class Agresividad(BaseModel):
    """Lo que cambia al subir un nivel de dificultad.

    Los tres campos sobrevivieron a un barrido de 200 semillas; otros tres no:

    - `factor_evasion` multiplica la evasion de cada cabeza de playa del escenario, o
      sea cuanto se escapa el atacante de una investigacion. Es la palanca que de
      verdad lo hace peligroso: x1.4 baja al defensor por reglas de 53 % a 42 %, x2.4
      a 32 %, y la primera deteccion se corre del turno 9,8 al 11,1.
    - `factor_ritmo` multiplica el ritmo del perfil: actua en mas turnos.
    - `reintentos` es cuantos fallos aguanta sobre la misma vulnerabilidad antes de
      pasar a la siguiente. Efecto chico (52-54 %, dentro del ruido), pero arregla un
      defecto real: sin esto insistia con la misma candidata para siempre.

    Lo que se probo y se descarto por medicion, no por gusto (ver docs/diseno.md):
    escalar a admin en cuanto hay acceso (el defensor gana 7 puntos MAS, porque gasta
    turnos y enciende alertas), ignorar el ruido al elegir vulnerabilidad (+2 puntos
    para el defensor) y filtrar objetivos por cercania a los datos (cero efecto: la
    politica ya ordenaba por distancia, el filtro nunca quitaba al elegido).
    """

    nombre: str
    factor_ritmo: float = Field(ge=0.0, le=2.0)
    reintentos: int = Field(ge=1)
    factor_evasion: float = Field(default=1.0, ge=0.0, le=5.0)


# Nivel 1 es la calibracion de la fase 1. Los demas estan medidos en
# runs/agresividad_<n>.json con docs/sonda_agresividad.py.
NIVELES: tuple[Agresividad, ...] = (
    Agresividad(nombre="contenida", factor_ritmo=0.70, reintentos=4, factor_evasion=0.7),
    Agresividad(nombre="normal", factor_ritmo=1.00, reintentos=3, factor_evasion=1.0),
    Agresividad(nombre="alta", factor_ritmo=1.00, reintentos=2, factor_evasion=1.5),
    Agresividad(nombre="maxima", factor_ritmo=1.00, reintentos=1, factor_evasion=2.2),
)
MAX_NIVEL = len(NIVELES) - 1


class PerfilAtacante(BaseModel):
    nombre: str
    ritmo: float = Field(default=1.0, ge=0.0, le=1.0)
    preferencia_vuln: Literal["ruido_bajo", "probabilidad_alta"] = "probabilidad_alta"
    escaneo: Literal["host", "subred"] = "subred"
    # Nivel 1 es el que quedo calibrado en la fase 1 (reglas gana 54 %). Es el default
    # explicito: subir la dificultad nunca pasa por accidente.
    agresividad: int = Field(default=1, ge=0, le=MAX_NIVEL)


def cargar_perfil(
    nombre: str, directorio: Path | None = None, agresividad: int | None = None
) -> PerfilAtacante:
    ruta = (directorio or DIR_PERFILES) / f"atacante_{nombre}.yaml"
    if not ruta.exists():
        raise FileNotFoundError(f"no encuentro el perfil en {ruta}")
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    if agresividad is not None:
        datos["agresividad"] = agresividad
    return PerfilAtacante.model_validate(datos)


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
        self.nivel = NIVELES[perfil.agresividad]
        self.ritmo = min(1.0, perfil.ritmo * self.nivel.factor_ritmo)
        self.preferencia = perfil.preferencia_vuln
        self.distancia = distancias_a_datos(escenario)
        self._subredes_escaneadas: set[str] = set()
        # (host, vuln) -> fallos acumulados. Es la memoria minima que necesita para no
        # insistir siempre con la misma vulnerabilidad; cuanto mas agresivo, antes cambia.
        self._fallos: dict[tuple[str, str], int] = {}
        self._ultima: AccionAtaque | None = None

    def reiniciar(self) -> None:
        self._subredes_escaneadas.clear()
        self._fallos.clear()
        self._ultima = None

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
        if self.preferencia == "ruido_bajo":
            cand.sort(key=lambda v: (v.ruido, -v.probabilidad_exito))
        else:
            cand.sort(key=lambda v: (-v.probabilidad_exito, v.ruido))
        ids = [v.id for v in cand]
        vivas = [v for v in ids if self._fallos.get((host_id, v), 0) < self.nivel.reintentos]
        # Si ya agoto todas, vuelve a la lista completa: insistir es mejor que quedarse
        # quieto, y el motor cobra el ruido de cada intento igual.
        return vivas or ids

    # --- politica ---

    def _anotar_fallo(self, obs: ObservacionAtacante) -> None:
        prev, res = self._ultima, obs.ultimo_resultado
        if prev is None or res is None or res.get("exito"):
            return
        if prev.objetivo and prev.vulnerabilidad:
            clave = (prev.objetivo, prev.vulnerabilidad)
            self._fallos[clave] = self._fallos.get(clave, 0) + 1

    def actuar(self, obs: ObservacionAtacante) -> AccionAtaque:
        self._anotar_fallo(obs)
        if self.rng.random() >= self.ritmo:
            self._ultima = ESPERAR
            return ESPERAR
        accion = self._decidir(obs) or self._escaneo_de_relleno(obs)
        self._ultima = accion
        return accion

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


def aplicar_agresividad(escenario: Escenario, nivel: int) -> Escenario:
    """Devuelve el escenario con la evasion de cada cabeza de playa reescalada.

    La agresividad no cabe entera en la politica del atacante: su parte efectiva es un
    parametro del escenario. Se devuelve una copia; el escenario original no se toca,
    porque las pruebas y las condiciones comparten la instancia cargada del YAML.
    """
    factor = NIVELES[nivel].factor_evasion
    if factor == 1.0:
        return escenario
    atacantes = {
        n: a.model_copy(update={"evasion": min(0.95, a.evasion * factor)})
        for n, a in escenario.atacantes.items()
    }
    return escenario.model_copy(update={"atacantes": atacantes})


def preparar(
    escenario: Escenario,
    semilla: int,
    agresividad: int | None = None,
    nombres: tuple[str, ...] = ("sigiloso", "ruidoso"),
) -> tuple[Escenario, dict[str, AtacanteGuionizado]]:
    """Punto de entrada unico de un episodio: escenario ajustado + atacantes.

    Usar esto en vez de llamar a `aplicar_agresividad` y `construir_atacantes` por
    separado, que es la via facil para que el nivel del escenario y el de la politica
    terminen distintos sin que nadie lo note.
    """
    if agresividad is None:
        return escenario, construir_atacantes(escenario, semilla, nombres)
    esc = aplicar_agresividad(escenario, agresividad)
    return esc, construir_atacantes(esc, semilla, nombres, agresividad)


def construir_atacantes(
    escenario: Escenario,
    semilla: int,
    nombres: tuple[str, ...] = ("sigiloso", "ruidoso"),
    agresividad: int | None = None,
) -> dict[str, AtacanteGuionizado]:
    """Arma los atacantes del episodio.

    `agresividad` sobreescribe el nivel de los dos perfiles a la vez. Se deja en None
    (el del YAML) salvo que un experimento de dificultad lo fije a proposito, y dentro
    de una comparacion A/B/C tiene que ser el mismo en las tres condiciones.
    """
    from ..env.engine import flujo

    return {
        n: AtacanteGuionizado(
            cargar_perfil(n, agresividad=agresividad),
            escenario,
            flujo(semilla, f"decision:{n}"),
        )
        for n in nombres
    }
