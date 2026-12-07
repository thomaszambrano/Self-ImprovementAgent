"""Vista parcial de cada agente, en JSON y en texto.

Esta es la frontera de informacion del proyecto. El defensor recibe:
  - el inventario de su propia red (la administra: conocerla no es una fuga),
  - las alertas de la ventana reciente, sin el campo `es_falsa`,
  - el resultado de las investigaciones que el mismo pidio,
  - y el rastro de sus propias acciones.
No recibe: que hosts estan comprometidos, por quien, ni el estado de los atacantes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from pydantic import BaseModel, Field

from .actions import catalogo_ataque, catalogo_defensa
from .network import Escenario

if TYPE_CHECKING:
    from .engine import EstadoVerdadero


class ObservacionDefensor(BaseModel):
    turno: int
    turnos_maximos: int
    inventario: dict
    alertas: list[dict] = Field(default_factory=list)
    investigaciones: list[dict] = Field(default_factory=list)
    hosts_aislados: list[str] = Field(default_factory=list)
    vulns_parcheadas: list[list[str]] = Field(default_factory=list)
    conexiones_bloqueadas: list[list[str]] = Field(default_factory=list)
    catalogo: list[str] = Field(default_factory=catalogo_defensa)

    def a_texto(self) -> str:
        lineas = [
            f"Turno {self.turno} de {self.turnos_maximos}.",
            "",
            "Red que administras:",
        ]
        for h in self.inventario["hosts"]:
            marca = " [DATOS SENSIBLES]" if h["datos_sensibles"] else ""
            estado = " [AISLADO]" if h["id"] in self.hosts_aislados else ""
            lineas.append(
                f"  {h['id']} ({h['subred']}){marca}{estado} "
                f"servicios: {', '.join(h['servicios'])} "
                f"vulns conocidas: {', '.join(h['vulnerabilidades_conocidas']) or 'ninguna'}"
            )
        lineas += ["", "Alcance entre subredes:"]
        for nombre, sub in self.inventario["subredes"].items():
            lineas.append(f"  {nombre} alcanza: {', '.join(sub['alcanza'])}")

        lineas += ["", f"Alertas recientes ({len(self.alertas)}):"]
        if not self.alertas:
            lineas.append("  ninguna")
        for a in self.alertas:
            lineas.append(
                f"  t{a['turno']} {a['tipo']} en {a['host']} ({a['subred']}) sev={a['severidad']}"
            )

        if self.investigaciones:
            lineas += ["", "Resultados de tus investigaciones:"]
            for i in self.investigaciones:
                veredicto = "COMPROMETIDO" if i["comprometido"] else "limpio"
                priv = f" privilegio={i['privilegio']}" if i.get("privilegio") else ""
                lineas.append(f"  t{i['turno']} {i['host']}: {veredicto}{priv}")

        if self.vulns_parcheadas:
            lineas.append("")
            lineas.append(
                "Parcheado: " + ", ".join(f"{h}:{v}" for h, v in self.vulns_parcheadas)
            )
        if self.conexiones_bloqueadas:
            lineas.append(
                "Conexiones bloqueadas: " + ", ".join(f"{o}->{d}" for o, d in self.conexiones_bloqueadas)
            )
        lineas += ["", f"Acciones disponibles: {', '.join(self.catalogo)}"]
        return "\n".join(lineas)


class ObservacionAtacante(BaseModel):
    turno: int
    turnos_maximos: int
    nombre: str
    controlados: dict[str, str] = Field(default_factory=dict)
    descubiertos: list[str] = Field(default_factory=list)
    vulns_vistas: dict[str, list[str]] = Field(default_factory=dict)
    alcanzables: list[str] = Field(default_factory=list)
    subredes: dict[str, list[str]] = Field(default_factory=dict)
    hosts_sensibles_conocidos: list[str] = Field(default_factory=list)
    ultimo_resultado: dict[str, Any] | None = None
    catalogo: list[str] = Field(default_factory=catalogo_ataque)


def vista_defensor(escenario: Escenario, estado: "EstadoVerdadero") -> ObservacionDefensor:
    ventana = escenario.telemetria.turnos_visibles
    desde = max(1, estado.turno - ventana + 1)
    return ObservacionDefensor(
        turno=estado.turno,
        turnos_maximos=escenario.episodio.turnos_maximos,
        inventario=escenario.inventario(),
        alertas=[a.vista_defensor() for a in estado.alertas if a.turno >= desde],
        investigaciones=list(estado.investigaciones),
        hosts_aislados=sorted(estado.aislados),
        vulns_parcheadas=[[h, v] for h, v in sorted(estado.parcheadas)],
        conexiones_bloqueadas=[[o, d] for o, d in sorted(estado.bloqueadas)],
    )


def vista_atacante(
    escenario: Escenario, estado: "EstadoVerdadero", nombre: str
) -> ObservacionAtacante:
    est = estado.atacantes[nombre]
    # El atacante solo retiene los hosts que sigue controlando: si el defensor aislo uno,
    # pierde la sesion y lo nota.
    controlados = {h: p for h, p in est.controlados.items() if h not in estado.aislados}
    pivotes = list(controlados)
    alcanzables: set[str] = set()
    for origen in pivotes:
        osub = escenario.host(origen).subred
        for destino in escenario.hosts_alcanzables(origen):
            if destino in estado.aislados:
                continue
            if (osub, escenario.host(destino).subred) in estado.bloqueadas:
                continue
            alcanzables.add(destino)
    sensibles = [h for h in est.descubiertos if escenario.host(h).datos_sensibles]
    return ObservacionAtacante(
        turno=estado.turno,
        turnos_maximos=escenario.episodio.turnos_maximos,
        nombre=nombre,
        controlados=controlados,
        descubiertos=sorted(est.descubiertos),
        vulns_vistas={h: sorted(v) for h, v in est.vulns_vistas.items()},
        alcanzables=sorted(alcanzables),
        subredes={s.id: list(s.alcanza) for s in escenario.subredes.values()},
        hosts_sensibles_conocidos=sorted(sensibles),
        ultimo_resultado=est.ultimo_resultado.model_dump() if est.ultimo_resultado else None,
    )
