"""Patrones de alerta evaluables, y la prueba de discriminacion de la fase 4b.

Por que existe este modulo, medido y no supuesto: en 59 de los 60 episodios de la
condicion C aparecen los **seis** tipos de alerta del entorno. Una leccion de la forma
"si aparece ALERTA_X entonces aislar el host" tiene por tanto un antecedente que se cumple
en practicamente todos los episodios, asi que no selecciona nada: es una orden
incondicional disfrazada de regla. De las 60 reflexiones de la fase 4, 32 tenian esa forma
y 31 de esas 32 mandaban aislar. El resultado fue un defensor que dispara el doble que sin
memoria y no detecta antes (`docs/resultados.md`, secciones 4 y 5).

La respuesta de la fase 4b no es pedirle al modelo que se porte mejor en el prompt, que es
lo que ya hace `reflexion_v1` y no funciona. Es **medir** si el patron que propone separa
al atacante del ruido de fondo, sobre el episodio que acaba de jugar, y rechazar la
reflexion si no lo hace. Eso exige que el patron sea una estructura y no una frase, y es
lo que define `Patron`.

Dos limites deliberados del lenguaje de patrones:

- **Condiciona sobre la subred, nunca sobre el id del host.** `pc-03` es la respuesta
  correcta en este escenario y en estas semillas, y memorizarla no es aprender: la subred
  (`usuarios`, `servidores`, `critica`) sigue existiendo si se cambia la topologia.
- **Es deliberadamente debil**: una cadena de 1 a 3 eslabones, con o sin "el mismo host", y
  una ventana de turnos. Un lenguaje mas expresivo se ajustaria al episodio y no
  generalizaria; y, sobre todo, lo que decide si un patron sirve no es su expresividad
  sino la prueba de discriminacion de `evaluar()`.

Este modulo no llama a ningun modelo ni toca el motor: recibe las alertas que el defensor
vio y la verdad del episodio, las dos cosas que ya estan en el JSONL de `runs/`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable, Mapping, Sequence

from ..env.telemetry import TIPOS_ALERTA

#: El comodin de subred. Un eslabon con esto no condiciona donde cae la alerta.
CUALQUIERA = "cualquiera"

#: Cuantos eslabones puede tener una cadena. Uno solo esta permitido a proposito: si una
#: sola alerta en una subred ya discrimina, la prueba de `evaluar()` lo dira, y no hay
#: razon para forzar una cadena mas larga de la que el episodio justifica.
MIN_ESLABONES = 1
MAX_ESLABONES = 3

#: Ventana por defecto entre el primer y el ultimo eslabon. El sigiloso puede esperar
#: varios turnos entre pasos, asi que una ventana corta lo pierde; una demasiado larga
#: hace que cualquier par de alertas del episodio cuente como cadena.
SEPARACION_POR_DEFECTO = 6
MAX_SEPARACION = 40

#: La prueba de discriminacion, en tres clausulas que se miden sobre el episodio recien
#: jugado. Las dos ultimas dicen cosas distintas y las dos hacen falta:
#:
#: - `MIN_PRECISION`: el patron acierta mas veces de las que falla. Es el minimo para que
#:   seguirlo no cueste mas falsos positivos de los que evita.
#: - `MIN_FACTOR_TRIVIAL`: ademas, acierta al menos el doble de lo que acertaria disparar
#:   sobre cualquier host que tuvo alguna alerta. Sin esta clausula la primera se pasa
#:   demasiado barata: medido sobre los 60 episodios de la fase 4, la precision trivial
#:   tiene mediana 0,118, asi que un patron de un solo tipo de alerta llega a 0,5 en el
#:   38 % de los casos sin aportar informacion. Con las dos clausulas baja al 21 %, y en
#:   58 de los 60 episodios sigue existiendo algun patron del lenguaje que las pasa: la
#:   vara aprieta sin volverse inalcanzable.
MIN_ACIERTOS = 1
MIN_PRECISION = 0.5
MIN_FACTOR_TRIVIAL = 2.0


class ErrorDePatron(ValueError):
    """El patron no se puede evaluar: tipo inexistente, cadena vacia, ventana absurda."""


@dataclass(frozen=True)
class Eslabon:
    """Una alerta de la cadena: que tipo, y en que clase de host."""

    tipo: str
    subred: str = CUALQUIERA

    def __post_init__(self) -> None:
        if self.tipo not in TIPOS_ALERTA:
            raise ErrorDePatron(
                f"tipo de alerta {self.tipo!r} no existe; los que hay: {sorted(TIPOS_ALERTA)}"
            )
        if not self.subred:
            raise ErrorDePatron("la subred de un eslabon no puede venir vacia")

    def encaja(self, alerta: Mapping) -> bool:
        if alerta.get("tipo") != self.tipo:
            return False
        return self.subred == CUALQUIERA or alerta.get("subred") == self.subred

    def __str__(self) -> str:
        donde = "" if self.subred == CUALQUIERA else f" en {self.subred}"
        return f"{self.tipo}{donde}"


@dataclass(frozen=True)
class Patron:
    """Una cadena de alertas con una ventana de turnos. Lo que la reflexion propone.

    `mismo_host=True` exige que todos los eslabones caigan en el mismo host, que es lo que
    convierte "hubo alertas" en "hubo una progresion sobre una maquina". Con `False` la
    cadena puede repartirse por la red, y entonces el patron es mucho mas facil de
    satisfacer por casualidad: eso no se prohibe aqui, lo castiga `evaluar()`.
    """

    eslabones: tuple[Eslabon, ...]
    mismo_host: bool = True
    separacion_max: int = SEPARACION_POR_DEFECTO

    def __post_init__(self) -> None:
        n = len(self.eslabones)
        if not MIN_ESLABONES <= n <= MAX_ESLABONES:
            raise ErrorDePatron(
                f"{n} eslabones; se admiten entre {MIN_ESLABONES} y {MAX_ESLABONES}"
            )
        if not 0 <= self.separacion_max <= MAX_SEPARACION:
            raise ErrorDePatron(
                f"separacion_max={self.separacion_max}; tiene que estar entre 0 y {MAX_SEPARACION}"
            )
        if n > 1 and self.separacion_max == 0:
            raise ErrorDePatron(
                "una cadena de mas de un eslabon con separacion_max=0 no puede cumplirse: "
                "los eslabones tendrian que caer todos en el mismo turno"
            )

    @property
    def tipos(self) -> set[str]:
        return {e.tipo for e in self.eslabones}

    @property
    def subredes(self) -> set[str]:
        return {e.subred for e in self.eslabones if e.subred != CUALQUIERA}

    def como_texto(self) -> str:
        """La cadena en una linea. Es lo que se embebe y lo que entra al prompt."""
        cadena = " luego ".join(str(e) for e in self.eslabones)
        if len(self.eslabones) == 1:
            return cadena
        donde = "en el mismo host" if self.mismo_host else "en hosts distintos"
        return f"{cadena}, {donde}, dentro de {self.separacion_max} turnos"

    def a_json(self) -> dict:
        return {
            "eslabones": [{"tipo": e.tipo, "subred": e.subred} for e in self.eslabones],
            "mismo_host": self.mismo_host,
            "separacion_max": self.separacion_max,
        }

    @classmethod
    def de_json(cls, datos: Mapping) -> "Patron":
        crudos = datos.get("eslabones")
        if not isinstance(crudos, list) or not crudos:
            raise ErrorDePatron("`eslabones` tiene que ser una lista con al menos un eslabon")
        eslabones = []
        for i, e in enumerate(crudos):
            if not isinstance(e, Mapping):
                raise ErrorDePatron(f"el eslabon {i} no es un objeto")
            eslabones.append(
                Eslabon(tipo=str(e.get("tipo", "")).upper(), subred=str(e.get("subred", CUALQUIERA)))
            )
        return cls(
            eslabones=tuple(eslabones),
            mismo_host=bool(datos.get("mismo_host", True)),
            separacion_max=int(datos.get("separacion_max", SEPARACION_POR_DEFECTO)),
        )


@dataclass(frozen=True)
class Disparo:
    """El patron se cumplio sobre un host, y en que turno quedo completa la cadena."""

    host: str
    turno: int


def _ordenadas(alertas: Iterable[Mapping]) -> list[Mapping]:
    return sorted(
        (a for a in alertas if a.get("tipo") in TIPOS_ALERTA),
        key=lambda a: (int(a.get("turno", 0)), str(a.get("host", ""))),
    )


def _ocurrencias(patron: Patron, alertas: Sequence[Mapping]) -> list[tuple[str, int]]:
    """Cada aparicion de la cadena: (host del ultimo eslabon, turno en que cierra).

    El disparo se atribuye al ultimo eslabon porque ahi es donde caeria la accion y donde
    el defensor tendria la informacion completa.

    Dentro de cada arranque la busqueda es voraz: para cada eslabon toma la primera alerta
    que encaja. Eso no pierde cadenas, porque tomar la coincidencia mas temprana minimiza
    el turno de cierre, asi que si existe alguna cadena desde ese arranque, esta la
    encuentra. Con hasta 3 eslabones y unas decenas de alertas, probar todos los arranques
    sobra; no hay razon para optimizarlo.
    """
    n = len(patron.eslabones)
    salida: list[tuple[str, int]] = []
    for i, primera in enumerate(alertas):
        if not patron.eslabones[0].encaja(primera):
            continue
        t0 = int(primera.get("turno", 0))
        if n == 1:
            salida.append((str(primera.get("host", "?")), t0))
            continue
        indice, ultimo = 1, None
        for a in alertas[i + 1 :]:
            if int(a.get("turno", 0)) - t0 > patron.separacion_max:
                break
            if patron.eslabones[indice].encaja(a):
                indice += 1
                ultimo = a
                if indice == n:
                    break
        if indice == n and ultimo is not None:
            salida.append((str(ultimo.get("host", "?")), int(ultimo.get("turno", 0))))
    return salida


def disparos(patron: Patron, alertas: Iterable[Mapping]) -> list[Disparo]:
    """Sobre que hosts se cumple el patron, y en que turno la primera vez.

    Con `mismo_host` la cadena se busca dentro de cada host por separado. Sin el, se busca
    sobre toda la red y una cadena puede repartirse entre maquinas; eso la hace mucho mas
    facil de satisfacer por casualidad, que es precisamente lo que castiga `evaluar()`.
    """
    orden = _ordenadas(alertas)
    if patron.mismo_host:
        por_host: dict[str, list[Mapping]] = {}
        for a in orden:
            por_host.setdefault(str(a.get("host", "?")), []).append(a)
        ocurrencias = [oc for suyas in por_host.values() for oc in _ocurrencias(patron, suyas)]
    else:
        ocurrencias = _ocurrencias(patron, orden)
    primero: dict[str, int] = {}
    for host, turno in ocurrencias:
        if host not in primero or turno < primero[host]:
            primero[host] = turno
    return [Disparo(host=h, turno=t) for h, t in sorted(primero.items())]


@dataclass
class Discriminacion:
    """Que tan bien el patron separo al atacante del ruido, en UN episodio.

    No es una metrica del experimento: es el filtro de entrada a la memoria. La metrica del
    experimento sigue siendo la de `docs/protocolo.md`, medida sobre el episodio siguiente.
    """

    perfil: str
    aciertos: int           # hosts donde disparo y el perfil los tenia comprometidos
    fallos: int             # hosts donde disparo y nunca estuvieron comprometidos
    perdidos: int           # hosts del perfil donde no disparo
    primer_disparo: int | None
    turno_deteccion_real: int | None
    hosts_con_alerta: int
    hosts_del_perfil: int
    hosts_acertados: list[str] = field(default_factory=list)
    hosts_fallados: list[str] = field(default_factory=list)
    #: El mismo recuento, pero solo dentro del AMBITO del patron: los hosts de las subredes
    #: que el patron nombra. `None` cuando no nombra ninguna, y entonces el ambito es la red
    #: entera y estos dos no aportan nada sobre los de arriba.
    #:
    #: Existen porque `docs/sonda_vara.py` midio, sobre los 120 episodios ya corridos, que
    #: la forma mas facil de pasar la vara era un patron de UN eslabon con la subred puesta:
    #: "ALERTA_SESION_REMOTA en usuarios" pasaba en 42 de 60 episodios de C. El sigiloso
    #: trabaja sobre todo en `usuarios`, asi que nombrar esa subred sube la precision de
    #: 0,20 a 0,33-0,40 sin decir nada del atacante: es el mapa fijo del escenario, que es
    #: el mismo en todas las semillas. Comparar contra la vara global le regalaba ese salto.
    hosts_con_alerta_ambito: int | None = None
    hosts_del_perfil_ambito: int | None = None

    @property
    def precision(self) -> float:
        """De los hosts donde el patron disparo, que fraccion estaba comprometida."""
        total = self.aciertos + self.fallos
        return self.aciertos / total if total else 0.0

    @property
    def cobertura(self) -> float:
        """De los hosts que el perfil comprometio, en que fraccion disparo el patron."""
        total = self.aciertos + self.perdidos
        return self.aciertos / total if total else 0.0

    @property
    def precision_trivial(self) -> float:
        """La que sacaria un patron que disparara sobre todo host con alguna alerta.

        Es la vara con la que hay que comparar: un patron que no la supera no aporta
        informacion sobre el episodio, solo repite que hubo alertas.

        Se mide **dentro del ambito del patron**, no sobre la red entera. Si el patron
        nombra una subred, la pregunta deja de ser "¿mejora sobre disparar en cualquier
        sitio?" y pasa a ser "¿mejora sobre disparar en toda esa subred?", que es la unica
        que distingue haber aprendido algo del atacante de haber aprendido donde vive.
        """
        con_alerta = (
            self.hosts_con_alerta
            if self.hosts_con_alerta_ambito is None
            else self.hosts_con_alerta_ambito
        )
        del_perfil = (
            self.hosts_del_perfil
            if self.hosts_del_perfil_ambito is None
            else self.hosts_del_perfil_ambito
        )
        return del_perfil / con_alerta if con_alerta else 0.0

    @property
    def adelanto(self) -> int | None:
        """Turnos que el patron se habria adelantado a la deteccion real. Informativo."""
        if self.primer_disparo is None or self.turno_deteccion_real is None:
            return None
        return self.turno_deteccion_real - self.primer_disparo

    @property
    def supera_lo_trivial(self) -> bool:
        return self.precision >= MIN_FACTOR_TRIVIAL * self.precision_trivial

    @property
    def discrimina(self) -> bool:
        return (
            self.aciertos >= MIN_ACIERTOS
            and self.precision >= MIN_PRECISION
            and self.supera_lo_trivial
        )

    def _donde_trivial(self) -> str:
        """Donde se midio la vara trivial, para decirselo al modelo con sus palabras."""
        return (
            "en las mismas subredes que nombra tu patron"
            if self.hosts_con_alerta_ambito is not None
            else "en cualquier subred"
        )

    def motivo(self) -> str | None:
        """Por que no discrimina, en la frase que se le devuelve al modelo. None si pasa."""
        if self.discrimina:
            return None
        if self.aciertos < MIN_ACIERTOS:
            if not self.aciertos and not self.fallos:
                return (
                    "tu patron no se cumple en ningun host de este episodio, asi que no "
                    "describe lo que paso: revisa los tipos de alerta, la subred y la ventana "
                    "de turnos del informe"
                )
            return (
                f"tu patron se cumple en {self.fallos} host(s) y en ninguno de los que el "
                f"atacante {self.perfil} comprometio ({', '.join(self.hosts_fallados) or '-'}): "
                "describe el ruido de fondo, no al atacante"
            )
        # "Fija la subred" se cayo a proposito: desde que la vara trivial se mide dentro
        # del ambito del patron, acotar la subred mueve tambien la vara, asi que ya no es
        # una salida. Lo que queda es describir el comportamiento, no el sitio.
        cola = (
            "Acota el patron por lo que HIZO el atacante, no por donde vive: anade un "
            "eslabon o cierra la ventana de turnos"
        )
        de_mas = ", ".join(self.hosts_fallados) or "-"
        if self.precision < MIN_PRECISION:
            return (
                f"tu patron se cumple en {self.aciertos + self.fallos} hosts, de los que solo "
                f"{self.aciertos} estaban comprometidos (precision {self.precision:.2f}, hace "
                f"falta {MIN_PRECISION:.2f}). Se dispara de mas en: {de_mas}. {cola}"
            )
        return (
            f"tu patron acierta {self.aciertos} de {self.aciertos + self.fallos} "
            f"(precision {self.precision:.2f}), pero disparar sobre cualquier host que tuvo "
            f"alguna alerta {self._donde_trivial()} ya daria {self.precision_trivial:.2f}, "
            f"asi que no aporta "
            f"informacion sobre este episodio: hace falta al menos "
            f"{MIN_FACTOR_TRIVIAL * self.precision_trivial:.2f}. Se dispara de mas en: "
            f"{de_mas}. {cola}"
        )

    def a_json(self) -> dict:
        return {
            "perfil": self.perfil,
            "aciertos": self.aciertos,
            "fallos": self.fallos,
            "perdidos": self.perdidos,
            "precision": round(self.precision, 3),
            "cobertura": round(self.cobertura, 3),
            "precision_trivial": round(self.precision_trivial, 3),
            "hosts_con_alerta": self.hosts_con_alerta,
            "hosts_del_perfil": self.hosts_del_perfil,
            "hosts_con_alerta_ambito": self.hosts_con_alerta_ambito,
            "hosts_del_perfil_ambito": self.hosts_del_perfil_ambito,
            "primer_disparo": self.primer_disparo,
            "turno_deteccion_real": self.turno_deteccion_real,
            "adelanto": self.adelanto,
            "discrimina": self.discrimina,
            "hosts_acertados": self.hosts_acertados,
            "hosts_fallados": self.hosts_fallados,
        }


def evaluar(
    patron: Patron,
    alertas: Iterable[Mapping],
    comprometidos_por: Mapping[str, Iterable[str]],
    *,
    perfil: str,
    turno_deteccion: int | None = None,
) -> Discriminacion:
    """La prueba de discriminacion sobre el episodio que acaba de jugarse.

    `alertas` son las que el defensor vio (rama `defensor` de las fotos por turno), nunca
    la verdad: el patron tiene que ser reconocible con lo que el defensor tendra delante en
    el episodio siguiente. `comprometidos_por` si es la verdad, host -> atacantes, porque
    es lo que decide si un disparo fue un acierto.

    `perfil` acepta "ambos", y entonces cuenta como acierto un disparo sobre un host
    comprometido por cualquiera de los dos atacantes.
    """
    orden = _ordenadas(alertas)
    hosts_con_alerta = {str(a.get("host", "?")) for a in orden}

    def es_del_perfil(quienes: Iterable[str]) -> bool:
        suyos = set(quienes)
        return bool(suyos) if perfil in ("ambos", "ninguno") else perfil in suyos

    del_perfil = {h for h, q in comprometidos_por.items() if es_del_perfil(q)}
    comprometidos = {h for h, q in comprometidos_por.items() if q}

    # El ambito del patron: si nombra subredes, la vara trivial se mide solo ahi dentro.
    # Con `cualquiera` en todos los eslabones el ambito es la red entera y los dos
    # recuentos de ambito se quedan en None, que es el comportamiento de siempre.
    ambito = patron.subredes
    con_alerta_ambito = del_perfil_ambito = None
    if ambito:
        hosts_del_ambito = {
            str(a.get("host", "?")) for a in orden if a.get("subred") in ambito
        }
        con_alerta_ambito = len(hosts_del_ambito)
        del_perfil_ambito = len(del_perfil & hosts_del_ambito)

    ds = disparos(patron, orden)
    acertados = sorted(d.host for d in ds if d.host in del_perfil)
    # Un disparo sobre un host comprometido por el OTRO atacante no es un acierto, pero
    # tampoco un fallo: el host no estaba limpio, asi que contenerlo no es un falso
    # positivo. Solo cuentan como fallo los hosts que nunca estuvieron comprometidos.
    fallados = sorted(d.host for d in ds if d.host not in comprometidos)

    return Discriminacion(
        perfil=perfil,
        aciertos=len(acertados),
        fallos=len(fallados),
        perdidos=len(del_perfil - {d.host for d in ds}),
        primer_disparo=min((d.turno for d in ds if d.host in del_perfil), default=None),
        turno_deteccion_real=turno_deteccion,
        hosts_con_alerta=len(hosts_con_alerta),
        hosts_del_perfil=len(del_perfil),
        hosts_acertados=acertados,
        hosts_fallados=fallados,
        hosts_con_alerta_ambito=con_alerta_ambito,
        hosts_del_perfil_ambito=del_perfil_ambito,
    )
