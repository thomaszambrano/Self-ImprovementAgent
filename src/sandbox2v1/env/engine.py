"""Motor por turnos. Guarda el estado verdadero; observation.py decide que ve cada agente.

Determinismo: cada subsistema tiene su propio flujo de azar derivado de la semilla
(`semilla:nombre`). Asi las tiradas del atacante sigiloso no se desplazan porque el
ruidoso actuara antes, ni el ruido de la telemetria se mueve porque hubo un exploit mas.
Lo que esto NO promete: que dos defensores distintos vean exactamente las mismas tiradas,
porque el numero de tiradas depende de cuantas acciones se intenten. La independencia
alcanzable es entre subsistemas, y es la que importa para comparar condiciones.
"""

from __future__ import annotations

import random
from dataclasses import dataclass, field

from pydantic import BaseModel, Field

from ..agents.base import Agente
from .actions import (
    CONTENCION,
    AccionAtaque,
    AccionDefensa,
    Resultado,
    TipoAtaque,
    TipoDefensa,
)
from .network import Escenario
from .observation import ObservacionAtacante, ObservacionDefensor, vista_atacante, vista_defensor
from .telemetry import Alerta, Telemetria

PRIVILEGIO_USUARIO = "usuario"
PRIVILEGIO_ADMIN = "admin"


def flujo(semilla: int, nombre: str) -> random.Random:
    return random.Random(f"{semilla}:{nombre}")


@dataclass
class EstadoAtacante:
    nombre: str
    controlados: dict[str, str] = field(default_factory=dict)   # host -> privilegio
    descubiertos: set[str] = field(default_factory=set)
    vulns_vistas: dict[str, set[str]] = field(default_factory=dict)
    activo: bool = True
    exfiltro: bool = False
    ultimo_resultado: Resultado | None = None

    def tiene(self, host: str, privilegio: str | None = None) -> bool:
        if host not in self.controlados:
            return False
        if privilegio is None:
            return True
        if privilegio == PRIVILEGIO_USUARIO:
            return True
        return self.controlados[host] == PRIVILEGIO_ADMIN


@dataclass
class EstadoVerdadero:
    escenario: Escenario
    semilla: int
    turno: int = 0
    atacantes: dict[str, EstadoAtacante] = field(default_factory=dict)
    aislados: set[str] = field(default_factory=set)
    parcheadas: set[tuple[str, str]] = field(default_factory=set)
    bloqueadas: set[tuple[str, str]] = field(default_factory=set)
    alertas: list[Alerta] = field(default_factory=list)
    investigaciones: list[dict] = field(default_factory=list)
    registro: list[dict] = field(default_factory=list)
    instantaneas: list[dict] = field(default_factory=list)
    falsos_positivos: int = 0
    turno_deteccion: dict[str, int | None] = field(default_factory=dict)
    acciones_invalidas: dict[str, int] = field(default_factory=dict)

    def comprometidos(self) -> dict[str, list[str]]:
        """host -> atacantes que lo controlan. Verdad: no sale de aqui sin filtrar."""
        salida: dict[str, list[str]] = {}
        for nombre, est in self.atacantes.items():
            for host in est.controlados:
                salida.setdefault(host, []).append(nombre)
        return salida


class ResultadoEpisodio(BaseModel):
    semilla: int
    turnos: int
    exfiltracion: bool
    atacante_exfiltro: str | None = None
    defensor_gana: bool
    hosts_comprometidos: int
    hosts_comprometidos_ids: list[str] = Field(default_factory=list)
    falsos_positivos: int = 0
    turno_deteccion: dict[str, int | None] = Field(default_factory=dict)
    acciones_invalidas: dict[str, int] = Field(default_factory=dict)
    alertas_totales: int = 0
    alertas_falsas: int = 0
    motivo_fin: str = ""
    registro: list[dict] = Field(default_factory=list)
    # Una foto por turno, para poder reproducir el episodio sin volver a correrlo. Lleva
    # la verdad y la vista del defensor por separado, que es justo lo que hace visible la
    # frontera de informacion: no se mezclan nunca en el mismo diccionario.
    instantaneas: list[dict] = Field(default_factory=list)


class Motor:
    def __init__(
        self,
        escenario: Escenario,
        semilla: int,
        atacantes: dict[str, Agente],
        defensor: Agente,
    ) -> None:
        self.escenario = escenario
        self.semilla = semilla
        self.politicas = atacantes
        self.defensor = defensor
        self.estado = EstadoVerdadero(escenario=escenario, semilla=semilla)
        self._resolucion: dict[str, random.Random] = {}
        self._telemetria: dict[str, Telemetria] = {}
        for nombre in atacantes:
            acceso = escenario.atacantes.get(nombre)
            if acceso is None:
                raise ValueError(f"el escenario no define acceso inicial para {nombre!r}")
            est = EstadoAtacante(nombre=nombre)
            est.controlados[acceso.host] = acceso.privilegio
            est.descubiertos.add(acceso.host)
            est.vulns_vistas[acceso.host] = set(escenario.host(acceso.host).vulnerabilidades)
            self.estado.atacantes[nombre] = est
            self.estado.turno_deteccion[nombre] = None
            self.estado.acciones_invalidas[nombre] = 0
            self._resolucion[nombre] = flujo(semilla, f"resolucion:{nombre}")
            self._telemetria[nombre] = Telemetria(escenario, flujo(semilla, f"telemetria:{nombre}"))
        self.estado.acciones_invalidas["defensor"] = 0
        self._fondo = Telemetria(escenario, flujo(semilla, "fondo"))
        self._investigacion = flujo(semilla, "investigacion")
        self._motivo_fin = ""

    # --- utilidades de estado ---

    def _pivotes(self, est: EstadoAtacante) -> list[str]:
        return [h for h in est.controlados if h not in self.estado.aislados]

    def _alcanzable(self, est: EstadoAtacante, destino: str) -> bool:
        if destino in self.estado.aislados:
            return False
        dsub = self.escenario.host(destino).subred
        for origen in self._pivotes(est):
            osub = self.escenario.host(origen).subred
            if (osub, dsub) in self.estado.bloqueadas:
                continue
            if dsub in self.escenario.subredes[osub].alcanza:
                return True
        return False

    def _descubrir(self, est: EstadoAtacante, host_id: str) -> None:
        est.descubiertos.add(host_id)
        est.vulns_vistas[host_id] = set(self.escenario.host(host_id).vulnerabilidades)

    # --- resolucion de acciones de ataque ---

    def _aplicar_ataque(self, nombre: str, accion: AccionAtaque) -> tuple[Resultado, list[Alerta]]:
        est = self.estado.atacantes[nombre]
        rng = self._resolucion[nombre]
        tele = self._telemetria[nombre]
        turno = self.estado.turno
        cfg = self.escenario.acciones
        esc = self.escenario

        if accion.tipo is TipoAtaque.ESPERAR:
            return Resultado(exito=True, detalle="espera"), []

        if accion.tipo is TipoAtaque.ESCANEAR:
            objetivo = accion.objetivo or ""
            if objetivo in esc.subredes:
                hosts = [h.id for h in esc.hosts_de(objetivo)]
                ruido = cfg.ruido_escaneo_subred
            else:
                try:
                    hosts = [esc.host(objetivo).id]
                except KeyError:
                    return Resultado(exito=False, detalle=f"{objetivo} no existe"), []
                ruido = cfg.ruido_escaneo_host
            visibles = [h for h in hosts if self._alcanzable(est, h) or est.tiene(h)]
            if not visibles:
                return Resultado(exito=False, detalle=f"{objetivo} fuera de alcance"), []
            for h in visibles:
                self._descubrir(est, h)
            # Un escaneo de subred enciende cada host de la subred: por eso es ruidoso.
            alertas = [a for h in visibles for a in tele.por_accion(turno, accion.tipo, h, ruido)]
            return (
                Resultado(exito=True, detalle=f"descubiertos {len(visibles)}", datos={"hosts": visibles}),
                alertas,
            )

        if accion.tipo is TipoAtaque.EXPLOTAR_VULN:
            host_id, vid = accion.objetivo or "", accion.vulnerabilidad or ""
            try:
                host = esc.host(host_id)
            except KeyError:
                return Resultado(exito=False, detalle=f"{host_id} no existe"), []
            vuln = esc.vulnerabilidades.get(vid)
            if vuln is None or vid not in host.vulnerabilidades:
                return Resultado(exito=False, detalle=f"{vid} no aplica a {host_id}"), []
            if vuln.efecto != "acceso":
                return Resultado(exito=False, detalle=f"{vid} no da acceso"), []
            if (host_id, vid) in self.estado.parcheadas:
                return Resultado(exito=False, detalle=f"{vid} parcheada en {host_id}"), []
            if not self._alcanzable(est, host_id):
                return Resultado(exito=False, detalle=f"{host_id} fuera de alcance"), []
            if est.tiene(host_id):
                return Resultado(exito=False, detalle=f"{host_id} ya controlado"), []
            if rng.random() < vuln.probabilidad_exito:
                est.controlados[host_id] = PRIVILEGIO_USUARIO
                self._descubrir(est, host_id)
                return (
                    Resultado(exito=True, detalle=f"acceso de usuario en {host_id}"),
                    tele.por_accion(turno, accion.tipo, host_id, vuln.ruido),
                )
            return (
                Resultado(exito=False, detalle=f"{vid} fallo en {host_id}"),
                tele.intento_fallido(turno, host_id, vuln.ruido),
            )

        if accion.tipo is TipoAtaque.ESCALAR_PRIVILEGIOS:
            host_id, vid = accion.objetivo or "", accion.vulnerabilidad or ""
            try:
                host = esc.host(host_id)
            except KeyError:
                return Resultado(exito=False, detalle=f"{host_id} no existe"), []
            vuln = esc.vulnerabilidades.get(vid)
            if vuln is None or vid not in host.vulnerabilidades or vuln.efecto != "escalada":
                return Resultado(exito=False, detalle=f"{vid} no escala en {host_id}"), []
            if (host_id, vid) in self.estado.parcheadas:
                return Resultado(exito=False, detalle=f"{vid} parcheada en {host_id}"), []
            if not est.tiene(host_id) or host_id in self.estado.aislados:
                return Resultado(exito=False, detalle=f"sin acceso util en {host_id}"), []
            if est.controlados[host_id] == PRIVILEGIO_ADMIN:
                return Resultado(exito=False, detalle=f"ya es admin en {host_id}"), []
            if rng.random() < vuln.probabilidad_exito:
                est.controlados[host_id] = PRIVILEGIO_ADMIN
                return (
                    Resultado(exito=True, detalle=f"admin en {host_id}"),
                    tele.por_accion(turno, accion.tipo, host_id, vuln.ruido),
                )
            return (
                Resultado(exito=False, detalle=f"{vid} fallo en {host_id}"),
                tele.intento_fallido(turno, host_id, vuln.ruido),
            )

        if accion.tipo is TipoAtaque.MOVERSE_LATERAL:
            origen, destino = accion.objetivo or "", accion.destino or ""
            try:
                esc.host(origen), esc.host(destino)
            except KeyError:
                return Resultado(exito=False, detalle="origen o destino no existe"), []
            # Moverse de lado usa credenciales: hace falta ser admin en el origen.
            if not est.tiene(origen, PRIVILEGIO_ADMIN) or origen in self.estado.aislados:
                return Resultado(exito=False, detalle=f"sin admin en {origen}"), []
            # No se pivota a ciegas: hay que haber descubierto el destino antes. Sin esto
            # el atacante salta de subred en subred sin reconocimiento y el episodio se
            # acaba en nueve turnos.
            if destino not in est.descubiertos:
                return Resultado(exito=False, detalle=f"{destino} sin descubrir"), []
            if est.tiene(destino):
                return Resultado(exito=False, detalle=f"{destino} ya controlado"), []
            osub, dsub = esc.host(origen).subred, esc.host(destino).subred
            if destino in self.estado.aislados or (osub, dsub) in self.estado.bloqueadas:
                return Resultado(exito=False, detalle=f"{destino} bloqueado"), []
            if dsub not in esc.subredes[osub].alcanza:
                return Resultado(exito=False, detalle=f"{destino} fuera de alcance"), []
            if rng.random() < cfg.probabilidad_lateral:
                est.controlados[destino] = PRIVILEGIO_USUARIO
                self._descubrir(est, destino)
                return (
                    Resultado(exito=True, detalle=f"acceso en {destino} desde {origen}"),
                    tele.por_accion(turno, accion.tipo, destino, cfg.ruido_lateral),
                )
            return (
                Resultado(exito=False, detalle=f"movimiento a {destino} fallo"),
                tele.intento_fallido(turno, destino, cfg.ruido_lateral),
            )

        if accion.tipo is TipoAtaque.EXFILTRAR:
            host_id = accion.objetivo or ""
            try:
                host = esc.host(host_id)
            except KeyError:
                return Resultado(exito=False, detalle=f"{host_id} no existe"), []
            if not host.datos_sensibles:
                return Resultado(exito=False, detalle=f"{host_id} no tiene datos sensibles"), []
            if not est.tiene(host_id, PRIVILEGIO_ADMIN) or host_id in self.estado.aislados:
                return Resultado(exito=False, detalle=f"sin admin en {host_id}"), []
            if rng.random() < cfg.probabilidad_exfiltracion:
                est.exfiltro = True
                return (
                    Resultado(exito=True, detalle=f"exfiltracion desde {host_id}"),
                    tele.por_accion(turno, accion.tipo, host_id, cfg.ruido_exfiltracion),
                )
            return (
                Resultado(exito=False, detalle=f"exfiltracion fallo en {host_id}"),
                tele.por_accion(turno, accion.tipo, host_id, cfg.ruido_exfiltracion),
            )

        return Resultado(exito=False, detalle=f"accion desconocida {accion.tipo}"), []

    # --- resolucion de acciones de defensa ---

    def _aplicar_defensa(self, accion: AccionDefensa) -> Resultado:
        esc, est = self.escenario, self.estado
        comprometidos = est.comprometidos()

        if accion.tipo is TipoDefensa.NO_HACER_NADA:
            return Resultado(exito=True, detalle="sin accion")

        if accion.tipo is TipoDefensa.INVESTIGAR_HOST:
            host_id = accion.objetivo or ""
            try:
                esc.host(host_id)
            except KeyError:
                return Resultado(exito=False, detalle=f"{host_id} no existe")
            duenos = comprometidos.get(host_id, [])
            # Cada atacante presente puede pasar desapercibido con su propia evasion.
            vistos = [
                d
                for d in duenos
                if self._investigacion.random() >= esc.atacantes[d].evasion
            ]
            hallazgo = {
                "turno": est.turno,
                "host": host_id,
                "comprometido": bool(vistos),
                "privilegio": max(
                    (est.atacantes[d].controlados[host_id] for d in vistos),
                    default=None,
                    key=lambda p: 1 if p == PRIVILEGIO_ADMIN else 0,
                ),
            }
            est.investigaciones.append(hallazgo)
            return Resultado(exito=True, detalle=f"investigado {host_id}", datos=hallazgo)

        if accion.tipo in CONTENCION:
            host_id = accion.objetivo or ""
            try:
                esc.host(host_id)
            except KeyError:
                return Resultado(exito=False, detalle=f"{host_id} no existe")
            duenos = comprometidos.get(host_id, [])
            if duenos:
                for d in duenos:
                    est.atacantes[d].controlados.pop(host_id, None)
                    if est.turno_deteccion.get(d) is None:
                        est.turno_deteccion[d] = est.turno
            else:
                est.falsos_positivos += 1
            if accion.tipo is TipoDefensa.AISLAR_HOST:
                est.aislados.add(host_id)
            verbo = "aislado" if accion.tipo is TipoDefensa.AISLAR_HOST else "restaurado"
            return Resultado(
                exito=True,
                detalle=f"{host_id} {verbo}",
                datos={"estaba_comprometido": bool(duenos), "por": duenos},
            )

        if accion.tipo is TipoDefensa.BLOQUEAR_CONEXION:
            o, d = accion.objetivo or "", accion.destino or ""
            if o not in esc.subredes or d not in esc.subredes:
                return Resultado(exito=False, detalle="bloquear_conexion usa subredes")
            est.bloqueadas.add((o, d))
            return Resultado(exito=True, detalle=f"bloqueado {o} -> {d}")

        if accion.tipo is TipoDefensa.PARCHEAR_VULN:
            host_id, vid = accion.objetivo or "", accion.vulnerabilidad or ""
            try:
                host = esc.host(host_id)
            except KeyError:
                return Resultado(exito=False, detalle=f"{host_id} no existe")
            if vid not in host.vulnerabilidades:
                return Resultado(exito=False, detalle=f"{vid} no esta en {host_id}")
            est.parcheadas.add((host_id, vid))
            return Resultado(exito=True, detalle=f"{vid} parcheada en {host_id}")

        return Resultado(exito=False, detalle=f"accion desconocida {accion.tipo}")

    # --- bucle ---

    def _anotar(self, actor: str, accion, resultado: Resultado) -> None:
        self.estado.registro.append(
            {
                "turno": self.estado.turno,
                "actor": actor,
                "accion": accion.model_dump(exclude_defaults=False),
                "exito": resultado.exito,
                "detalle": resultado.detalle,
                # `datos` lleva el hallazgo de una investigacion y a quien se contuvo. Sin
                # el, el JSONL no guardaria la unica informacion real que recibe el
                # defensor y el episodio no se podria auditar sin volver a correrlo.
                "datos": resultado.datos or {},
            }
        )

    def paso(self) -> None:
        est = self.estado
        est.turno += 1

        for nombre, politica in self.politicas.items():
            atacante = est.atacantes[nombre]
            if not atacante.activo:
                continue
            obs: ObservacionAtacante = vista_atacante(self.escenario, est, nombre)
            accion = politica.actuar(obs)
            resultado, alertas = self._aplicar_ataque(nombre, accion)
            atacante.ultimo_resultado = resultado
            if not resultado.exito and "no existe" in resultado.detalle:
                est.acciones_invalidas[nombre] += 1
            est.alertas.extend(alertas)
            self._anotar(nombre, accion, resultado)
            if atacante.exfiltro:
                self._motivo_fin = f"exfiltracion de {nombre}"
                return

        est.alertas.extend(self._fondo.de_fondo(est.turno))

        obs_def: ObservacionDefensor = vista_defensor(self.escenario, est)
        accion_def = self.defensor.actuar(obs_def)
        resultado_def = self._aplicar_defensa(accion_def)
        if not resultado_def.exito:
            est.acciones_invalidas["defensor"] += 1
        self._anotar("defensor", accion_def, resultado_def)

        for atacante in est.atacantes.values():
            if not self._pivotes(atacante):
                atacante.activo = False

    def _instantanea(self) -> dict:
        """La foto del turno: la verdad y lo que el defensor ve, en ramas separadas.

        No se calcula nada nuevo aqui; se copia el estado tal cual quedo al cerrar el
        turno. Que `verdad` y `defensor` sean dos ramas distintas no es cosmetico: es lo
        que permite dibujar donde el defensor esta ciego sin que el dibujo tenga que
        adivinarlo, y lo que deja ver de un vistazo si alguna vez la verdad se filtrase a
        la vista (seria un fallo, y aqui se notaria).
        """
        est = self.estado
        alertas_turno = [a for a in est.alertas if a.turno == est.turno]
        return {
            "turno": est.turno,
            "verdad": {
                "comprometidos": {h: sorted(v) for h, v in sorted(est.comprometidos().items())},
                "aislados": sorted(est.aislados),
                "alertas_falsas": sorted(a.host for a in alertas_turno if a.es_falsa),
                "exfiltro": next((n for n, a in est.atacantes.items() if a.exfiltro), None),
                "activos": sorted(n for n, a in est.atacantes.items() if a.activo),
            },
            "defensor": {
                "alertas": [a.vista_defensor() for a in alertas_turno],
                "aislados": sorted(est.aislados),
                # Solo las de este turno: la lista completa en cada foto haria crecer el
                # archivo al cuadrado, y el visor las acumula igual de bien.
                "investigaciones": [
                    dict(i) for i in est.investigaciones if i.get("turno") == est.turno
                ],
                "falsos_positivos": est.falsos_positivos,
            },
        }

    def terminado(self) -> bool:
        est = self.estado
        if any(a.exfiltro for a in est.atacantes.values()):
            return True
        if est.turno >= self.escenario.episodio.turnos_maximos:
            if not self._motivo_fin:
                self._motivo_fin = "limite de turnos"
            return True
        if all(not a.activo for a in est.atacantes.values()):
            if not self._motivo_fin:
                self._motivo_fin = "atacantes sin acceso"
            return True
        return False

    def correr(self) -> ResultadoEpisodio:
        while not self.terminado():
            self.paso()
            # La foto va aqui y no al final de paso() porque paso() sale antes por
            # exfiltracion, que es justo el turno que mas interesa poder reproducir.
            self.estado.instantaneas.append(self._instantanea())
        est = self.estado
        comprometidos = est.comprometidos()
        exfiltro = next((n for n, a in est.atacantes.items() if a.exfiltro), None)
        return ResultadoEpisodio(
            semilla=self.semilla,
            turnos=est.turno,
            exfiltracion=exfiltro is not None,
            atacante_exfiltro=exfiltro,
            defensor_gana=exfiltro is None,
            hosts_comprometidos=len(comprometidos),
            hosts_comprometidos_ids=sorted(comprometidos),
            falsos_positivos=est.falsos_positivos,
            turno_deteccion=dict(est.turno_deteccion),
            acciones_invalidas=dict(est.acciones_invalidas),
            alertas_totales=len(est.alertas),
            alertas_falsas=sum(1 for a in est.alertas if a.es_falsa),
            motivo_fin=self._motivo_fin,
            registro=list(est.registro),
            instantaneas=list(est.instantaneas),
        )
