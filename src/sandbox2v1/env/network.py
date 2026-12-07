"""Modelo estatico de la red simulada: subredes, hosts y vulnerabilidades ficticias.

Las vulnerabilidades son entradas abstractas (identificador, probabilidad de exito,
nivel de ruido y efecto sobre el estado). No hay codigo de explotacion en ninguna parte
del paquete: el motor solo tira un dado contra `probabilidad_exito`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator

RAIZ = Path(__file__).resolve().parents[3]
ESCENARIO_POR_DEFECTO = RAIZ / "configs" / "scenarios" / "red_10_hosts.yaml"

Efecto = Literal["acceso", "escalada"]


class Vulnerabilidad(BaseModel):
    id: str
    servicio: str
    probabilidad_exito: float = Field(ge=0.0, le=1.0)
    ruido: float = Field(ge=0.0, le=1.0)
    efecto: Efecto
    descripcion: str = ""


class Subred(BaseModel):
    id: str
    descripcion: str = ""
    alcanza: list[str] = Field(default_factory=list)


class Host(BaseModel):
    id: str
    subred: str
    servicios: list[str] = Field(default_factory=list)
    vulnerabilidades: list[str] = Field(default_factory=list)
    datos_sensibles: bool = False
    # Los servidores estan mejor monitorizados que los puestos de usuario: eso le da
    # al atacante sigiloso una razon para demorarse en la subred de usuarios.
    factor_deteccion: float = Field(default=1.0, ge=0.0)


class ConfigTelemetria(BaseModel):
    alertas_falsas_por_turno: float = Field(default=0.8, ge=0.0)
    factor_deteccion_global: float = Field(default=1.0, ge=0.0)
    probabilidad_alerta_minima: float = Field(default=0.02, ge=0.0, le=1.0)
    turnos_visibles: int = Field(default=5, gt=0)


class ConfigAcciones(BaseModel):
    probabilidad_lateral: float = Field(default=0.5, ge=0.0, le=1.0)
    ruido_lateral: float = Field(default=0.45, ge=0.0, le=1.0)
    ruido_escaneo_subred: float = Field(default=0.8, ge=0.0, le=1.0)
    ruido_escaneo_host: float = Field(default=0.3, ge=0.0, le=1.0)
    probabilidad_exfiltracion: float = Field(default=0.9, ge=0.0, le=1.0)
    ruido_exfiltracion: float = Field(default=0.9, ge=0.0, le=1.0)


class ConfigEpisodio(BaseModel):
    turnos_maximos: int = Field(default=40, gt=0)


class AccesoInicial(BaseModel):
    host: str
    privilegio: Literal["usuario", "admin"] = "usuario"
    # Probabilidad de que una investigacion no lo vea aunque este presente. Es lo que
    # hace que el atacante sigiloso sea de verdad sigiloso: sin esto, investigar devuelve
    # la verdad con certeza y la defensa optima nunca comete un falso positivo.
    evasion: float = Field(default=0.0, ge=0.0, le=1.0)


class Escenario(BaseModel):
    nombre: str
    version: int = 1
    subredes: dict[str, Subred]
    vulnerabilidades: dict[str, Vulnerabilidad]
    hosts: list[Host]
    telemetria: ConfigTelemetria = Field(default_factory=ConfigTelemetria)
    acciones: ConfigAcciones = Field(default_factory=ConfigAcciones)
    episodio: ConfigEpisodio = Field(default_factory=ConfigEpisodio)
    atacantes: dict[str, AccesoInicial] = Field(default_factory=dict)

    @model_validator(mode="after")
    def _coherencia(self) -> Escenario:
        ids = [h.id for h in self.hosts]
        if len(ids) != len(set(ids)):
            raise ValueError("hay ids de host repetidos")
        for clave, sub in self.subredes.items():
            if sub.id != clave:
                raise ValueError(f"la subred {clave!r} declara id {sub.id!r}")
            for destino in sub.alcanza:
                if destino not in self.subredes:
                    raise ValueError(f"la subred {clave!r} alcanza {destino!r}, que no existe")
        for clave, vuln in self.vulnerabilidades.items():
            if vuln.id != clave:
                raise ValueError(f"la vulnerabilidad {clave!r} declara id {vuln.id!r}")
        for host in self.hosts:
            if host.subred not in self.subredes:
                raise ValueError(f"{host.id} esta en la subred {host.subred!r}, que no existe")
            for vid in host.vulnerabilidades:
                if vid not in self.vulnerabilidades:
                    raise ValueError(f"{host.id} declara {vid!r}, que no esta en el catalogo")
                servicio = self.vulnerabilidades[vid].servicio
                if servicio not in host.servicios:
                    raise ValueError(
                        f"{host.id} declara {vid!r} pero no expone el servicio {servicio!r}"
                    )
        for nombre, acceso in self.atacantes.items():
            if acceso.host not in ids:
                raise ValueError(f"el atacante {nombre!r} arranca en {acceso.host!r}, que no existe")
        if not any(h.datos_sensibles for h in self.hosts):
            raise ValueError("ningun host tiene datos_sensibles: no habria nada que exfiltrar")
        return self

    # --- consultas ---

    def host(self, host_id: str) -> Host:
        for h in self.hosts:
            if h.id == host_id:
                return h
        raise KeyError(f"no existe el host {host_id!r}")

    def hosts_de(self, subred: str) -> list[Host]:
        return [h for h in self.hosts if h.subred == subred]

    def alcanza(self, origen_host: str, destino_host: str) -> bool:
        """Si desde `origen_host` se puede tocar `destino_host` segun las subredes."""
        o, d = self.host(origen_host), self.host(destino_host)
        return d.subred in self.subredes[o.subred].alcanza

    def hosts_alcanzables(self, origen_host: str) -> list[str]:
        destino = self.subredes[self.host(origen_host).subred].alcanza
        return [h.id for h in self.hosts if h.subred in destino]

    def hosts_sensibles(self) -> list[str]:
        return [h.id for h in self.hosts if h.datos_sensibles]

    def inventario(self) -> dict:
        """Lo que el defensor conoce de su propia red por ser quien la administra."""
        return {
            "subredes": {
                s.id: {"descripcion": s.descripcion, "alcanza": list(s.alcanza)}
                for s in self.subredes.values()
            },
            "hosts": [
                {
                    "id": h.id,
                    "subred": h.subred,
                    "servicios": list(h.servicios),
                    "vulnerabilidades_conocidas": list(h.vulnerabilidades),
                    "datos_sensibles": h.datos_sensibles,
                }
                for h in self.hosts
            ],
        }


def cargar_escenario(ruta: Path | str | None = None) -> Escenario:
    ruta = Path(ruta) if ruta else ESCENARIO_POR_DEFECTO
    if not ruta.exists():
        raise FileNotFoundError(f"no encuentro el escenario en {ruta}")
    datos = yaml.safe_load(ruta.read_text(encoding="utf-8"))
    # El YAML indexa subredes y vulnerabilidades por clave; el id se rellena desde ella.
    for clave, cuerpo in (datos.get("subredes") or {}).items():
        cuerpo.setdefault("id", clave)
    for clave, cuerpo in (datos.get("vulnerabilidades") or {}).items():
        cuerpo.setdefault("id", clave)
    return Escenario.model_validate(datos)
