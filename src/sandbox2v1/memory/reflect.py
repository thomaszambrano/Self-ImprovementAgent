"""La llamada de fin de episodio: revelar la verdad y pedir una leccion.

Aqui es donde la frontera de informacion se cruza a proposito, y conviene ser explicito
sobre cuando y con que limite:

- **Durante el episodio** el defensor solo ve `ObservacionDefensor`. Eso no cambia.
- **Al terminar**, `informe_de_episodio()` le muestra la verdad: que hosts estaban
  comprometidos, por quien, cuales nunca contuvo y cuales de sus alertas eran falsas. Sin
  eso no hay nada que reflexionar; una reflexion sobre lo que ya veia no aporta.
- **Lo unico que sobrevive** al episodio siguiente es una leccion validada de como maximo
  120 palabras, que tiene que citar un tipo de alerta que el defensor **si vio**. Ese es
  el cuello de botella que impide que la verdad se filtre entera de un episodio al otro.

El mismo informe es lo que guarda la condicion B como resumen crudo. Que B y C vean
exactamente la misma informacion del episodio es deliberado: si B recibiera menos, la
ventaja de C podria ser solo informacion y no reflexion, y la comparacion no diria nada.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterable, Sequence

from ..agents.llm_client import RespuestaChat, chat, modelo_de_rol
from ..agents.llm_defender import Plantilla
from ..env.actions import CONTENCION, TipoDefensa
from ..env.telemetry import TIPOS_ALERTA
from .schema import ErrorDeReflexion, Reflexion, extraer, validar

VERSION_PROMPT = "reflexion_v1"

#: Topes del informe. El episodio dura hasta 40 turnos y puede traer cien alertas; sin
#: recortar, el informe pesaria mas que el prompt del propio episodio. Las alertas se
#: agrupan en vez de truncarse, que es lo que conserva la informacion util: lo que importa
#: es "este tipo en este host, muchas veces", no el orden exacto.
MAX_GRUPOS_ALERTA = 12
MAX_LINEAS_ACCION = 30

_CONTENCION = {t.value for t in CONTENCION}
_INVESTIGAR = TipoDefensa.INVESTIGAR_HOST.value


# --- lectura del episodio ------------------------------------------------------------


def alertas_vistas(resultado) -> list[dict]:
    """Las alertas tal como las vio el defensor, en orden de turno.

    Salen de la rama `defensor` de las fotos por turno, nunca de `verdad`: asi la lista
    de señales de la que puede hablar la reflexion es exactamente la que tuvo delante.
    """
    salida: list[dict] = []
    for foto in getattr(resultado, "instantaneas", []) or []:
        salida.extend(foto.get("defensor", {}).get("alertas", []))
    return salida


def tipos_vistos(resultado) -> set[str]:
    """Los tipos de alerta que de verdad aparecieron. Es lo que `validar()` exige citar."""
    return {a["tipo"] for a in alertas_vistas(resultado) if a.get("tipo") in TIPOS_ALERTA}


def _hosts_con_alerta_falsa(resultado) -> list[str]:
    falsas: set[str] = set()
    for foto in getattr(resultado, "instantaneas", []) or []:
        falsas.update(foto.get("verdad", {}).get("alertas_falsas", []))
    return sorted(falsas)


def _grupos_de_alerta(alertas: Sequence[dict]) -> list[str]:
    grupos: dict[tuple[str, str], dict[str, Any]] = {}
    for a in alertas:
        clave = (a.get("tipo", "?"), a.get("host", "?"))
        g = grupos.setdefault(
            clave,
            {"n": 0, "primero": a.get("turno", 0), "ultimo": a.get("turno", 0),
             "subred": a.get("subred", ""), "sev": set()},
        )
        g["n"] += 1
        g["primero"] = min(g["primero"], a.get("turno", 0))
        g["ultimo"] = max(g["ultimo"], a.get("turno", 0))
        g["sev"].add(str(a.get("severidad", "")))
    # Se ordena por cuantas veces aparecio y luego por turno, para que el recorte se coma
    # el ruido de una sola alerta y no un patron repetido.
    orden = sorted(grupos.items(), key=lambda kv: (-kv[1]["n"], kv[1]["primero"]))
    lineas = []
    for (tipo, host), g in orden[:MAX_GRUPOS_ALERTA]:
        cuando = f"t{g['primero']}" if g["primero"] == g["ultimo"] else f"t{g['primero']}-t{g['ultimo']}"
        veces = "" if g["n"] == 1 else f" x{g['n']}"
        sub = f" ({g['subred']})" if g["subred"] else ""
        lineas.append(
            f"  {tipo} en {host}{sub}{veces}, {cuando}, sev {'/'.join(sorted(g['sev']))}"
        )
    if len(orden) > MAX_GRUPOS_ALERTA:
        lineas.append(f"  (y {len(orden) - MAX_GRUPOS_ALERTA} combinaciones mas, menos repetidas)")
    return lineas


def _lineas_de_accion(registro: Iterable[dict]) -> list[str]:
    lineas = []
    for e in registro:
        if e.get("actor") != "defensor":
            continue
        accion = e.get("accion", {})
        tipo = accion.get("tipo", "?")
        objetivo = accion.get("objetivo") or ""
        if accion.get("destino"):
            objetivo += f" -> {accion['destino']}"
        if accion.get("vulnerabilidad"):
            objetivo += f" ({accion['vulnerabilidad']})"
        datos = e.get("datos", {}) or {}
        # El fallo va primero: una accion que el motor rechazo no llego a pasar, asi que
        # no es un acierto ni un falso positivo. Al reves, aislar un host inexistente se
        # leeria como "contuviste un host limpio", que es un error que no cometio.
        if not e.get("exito", True):
            veredicto = f"invalida, no se aplico: {e.get('detalle', '')}"
        elif tipo == _INVESTIGAR:
            veredicto = "COMPROMETIDO" if datos.get("comprometido") else "limpio"
        elif tipo in _CONTENCION:
            if datos.get("estaba_comprometido"):
                veredicto = "CORRECTO, estaba comprometido por " + ", ".join(datos.get("por", []))
            else:
                veredicto = "FALSO POSITIVO, el host estaba limpio"
        else:
            veredicto = e.get("detalle", "")
        lineas.append(f"  t{e.get('turno', 0)} {tipo} {objetivo}".rstrip() + f" -> {veredicto}")
    if len(lineas) > MAX_LINEAS_ACCION:
        sobran = len(lineas) - MAX_LINEAS_ACCION
        # Se recorta por el principio: los ultimos turnos son los que explican el final.
        lineas = [f"  (se omiten tus {sobran} primeras acciones)"] + lineas[-MAX_LINEAS_ACCION:]
    return lineas


def informe_de_episodio(resultado, metricas=None, *, indice: int | None = None) -> str:
    """El episodio contado con la verdad puesta. Entrada de la reflexion y resumen de B.

    No llama a ningun modelo y no consulta el motor: todo sale de un `ResultadoEpisodio`
    ya cerrado, de modo que el informe se puede rehacer desde el JSONL de `runs/`.
    """
    alertas = alertas_vistas(resultado)
    falsas = _hosts_con_alerta_falsa(resultado)
    nunca = list(getattr(resultado, "hosts_comprometidos_ids", []) or [])
    detecciones = dict(getattr(resultado, "turno_deteccion", {}) or {})

    cabeza = f"Episodio de la semilla {resultado.semilla}"
    if indice is not None:
        cabeza += f", el numero {indice + 1} de esta secuencia"
    cabeza += f". Duro {resultado.turnos} turnos."
    veredicto = (
        f"RESULTADO: perdiste, el atacante {resultado.atacante_exfiltro} exfiltro los datos."
        if resultado.exfiltracion
        else f"RESULTADO: ganaste ({resultado.motivo_fin or 'sin exfiltracion'})."
    )

    bloques = [cabeza, veredicto, ""]

    bloques.append(f"Lo que viste (alertas que recibiste, {len(alertas)} en total):")
    bloques += _grupos_de_alerta(alertas) or ["  ninguna"]
    if not getattr(resultado, "instantaneas", None):
        bloques.append("  (este episodio se grabo sin las fotos por turno; no hay detalle)")

    bloques += ["", "Lo que hiciste:"]
    bloques += _lineas_de_accion(getattr(resultado, "registro", []) or []) or ["  nada"]

    bloques += ["", "La verdad que no veias durante el episodio:"]
    if nunca:
        bloques.append(
            "  Seguian comprometidos al terminar, y nunca los contuviste: " + ", ".join(nunca)
        )
    else:
        bloques.append("  No quedo ningun host comprometido al terminar.")
    for nombre in sorted(detecciones):
        turno = detecciones[nombre]
        bloques.append(
            f"  Al atacante {nombre} lo contuviste por primera vez en el turno {turno}."
            if turno is not None
            else f"  Al atacante {nombre} no lo contuviste nunca."
        )
    totales = getattr(resultado, "alertas_totales", 0)
    falsas_n = getattr(resultado, "alertas_falsas", 0)
    if totales:
        bloques.append(f"  De las {totales} alertas, {falsas_n} eran falsas.")
    if falsas:
        bloques.append("  Hosts donde alguna alerta era ruido: " + ", ".join(falsas))

    fp = getattr(metricas, "falsos_positivos", getattr(resultado, "falsos_positivos", 0))
    confirmacion = getattr(metricas, "turno_primera_confirmacion", None)
    bloques += [
        "",
        "Tus numeros:",
        f"  hosts comprometidos al final: {getattr(resultado, 'hosts_comprometidos', 0)}",
        f"  falsos positivos (contuviste un host limpio): {fp}",
    ]
    if confirmacion is not None:
        bloques.append(f"  primera investigacion que dio positivo: turno {confirmacion}")

    return "\n".join(bloques)


def resumen_crudo(resultado, metricas=None, *, indice: int | None = None) -> str:
    """Lo que guarda la condicion B: el mismo informe, sin pedirle ninguna leccion.

    Es la misma funcion a proposito. B no es "menos informacion que C", es "la misma
    informacion sin destilar": esa es la unica diferencia que la comparacion debe medir.
    """
    return informe_de_episodio(resultado, metricas, indice=indice)


# --- la llamada ----------------------------------------------------------------------


@dataclass
class ResultadoReflexion:
    """Lo que devuelve la llamada, pase lo que pase. Nunca levanta hacia el runner."""

    reflexion: Reflexion | None
    informe: str
    intentos: int = 0
    motivo: str | None = None          # por que no hay reflexion, si no la hay
    tipos_del_episodio: list[str] = field(default_factory=list)
    tokens_entrada: int = 0
    tokens_salida: int = 0
    latencia_s: float = 0.0
    desde_cache: bool = False
    modelo: str = ""
    version_prompt: str = VERSION_PROMPT

    @property
    def valida(self) -> bool:
        return self.reflexion is not None

    def a_jsonl(self) -> dict:
        """La linea que se escribe en el JSONL del episodio."""
        return {
            "tipo": "reflexion",
            "valida": self.valida,
            "motivo": self.motivo,
            "intentos": self.intentos,
            "modelo": self.modelo,
            "version_prompt": self.version_prompt,
            "tipos_del_episodio": sorted(self.tipos_del_episodio),
            "tokens_entrada": self.tokens_entrada,
            "tokens_salida": self.tokens_salida,
            "latencia_s": round(self.latencia_s, 3),
            "desde_cache": self.desde_cache,
            "reflexion": self.reflexion.model_dump(mode="json") if self.reflexion else None,
        }


def reflexionar(
    resultado,
    metricas=None,
    *,
    indice: int | None = None,
    modelo: str | None = None,
    version_prompt: str = VERSION_PROMPT,
    temperatura: float | None = None,
    semilla: int | None = None,
    # Los Nemotron 3.5 razonan por defecto y eso cuesta ~14x tokens de salida. La
    # reflexion es una sola llamada por episodio, asi que activarlo seria barato en
    # terminos relativos; se deja en False porque CLAUDE.md pide una razon medida para lo
    # contrario, y todavia no la hay. Es un parametro, no una constante, justo para poder
    # medirla en la fase 4.
    pensar: bool = False,
    llamar: Callable[..., RespuestaChat] = chat,
) -> ResultadoReflexion:
    """Pide la leccion del episodio. Un reintento con el motivo del rechazo, y se descarta.

    No levanta: un fallo de la reflexion no debe tumbar un episodio que ya esta grabado en
    disco. Devuelve `ResultadoReflexion` con `valida=False` y el motivo, que es lo que se
    escribe en el JSONL y lo que permite contar cuantas reflexiones se cayeron y por que.
    """
    plantilla = Plantilla.cargar(version_prompt)
    informe = informe_de_episodio(resultado, metricas, indice=indice)
    tipos = sorted(tipos_vistos(resultado))
    modelo = modelo or modelo_de_rol("defensor")

    salida = ResultadoReflexion(
        reflexion=None, informe=informe, tipos_del_episodio=tipos,
        modelo=modelo, version_prompt=version_prompt,
    )
    if not tipos:
        # Sin ninguna alerta no hay señal que citar, asi que ninguna reflexion podria
        # pasar `validar()`. Se ahorra la llamada en vez de gastarla para rechazarla.
        salida.motivo = "el episodio no genero ninguna alerta: no hay señal que citar"
        return salida

    aviso = ""
    for intento in (1, 2):
        usuario = plantilla.usuario.format(informe=informe)
        if aviso:
            usuario = f"{aviso}\n\n{usuario}"
        r = llamar(
            modelo,
            [
                {"role": "system", "content": plantilla.sistema},
                {"role": "user", "content": usuario},
            ],
            formato_json=True,
            pensar=pensar,
            semilla=semilla,
            temperatura=temperatura,
        )
        salida.intentos = intento
        salida.tokens_entrada += r.tokens_entrada
        salida.tokens_salida += r.tokens_salida
        salida.latencia_s += r.latencia_s
        salida.desde_cache = r.desde_cache if intento == 1 else (salida.desde_cache and r.desde_cache)
        try:
            salida.reflexion = validar(extraer(r.texto), tipos)
        except ErrorDeReflexion as e:
            salida.motivo = str(e)[:400]
            aviso = (
                "Tu reflexion anterior se descarto: "
                f"{salida.motivo}. Corrigelo y responde SOLO el objeto JSON pedido."
            )
            continue
        salida.motivo = None
        return salida
    return salida
