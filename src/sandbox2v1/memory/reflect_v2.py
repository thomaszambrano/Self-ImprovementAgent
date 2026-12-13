"""La llamada de fin de episodio de la fase 4b: destilar un patron, y medirlo.

La diferencia con `reflect.py` no esta en la informacion que se revela —es exactamente el
mismo `informe_de_episodio()`, y eso es obligatorio: si C viera mas que B, la ventaja de C
podria ser informacion y no reflexion— sino en que **la leccion no entra por decirla bien**.

El flujo es:

1. Se le muestra la verdad del episodio y se le pide un patron estructurado.
2. El patron se evalua contra las alertas que el defensor vio y contra la verdad de quien
   estaba comprometido, con `patron.evaluar()`. La verdad la pone el motor, no el modelo.
3. Si el patron se dispara sobre los hosts limpios tanto como sobre los comprometidos, se
   rechaza y se le devuelve el motivo medido: cuantos aciertos, cuantos fallos, en que
   hosts. Un reintento, y se descarta.

Ese paso 2 es el unico cambio de mecanismo de la fase 4b. En la fase 4 la validacion
comprobaba la **forma** de la leccion (que citara un tipo de alerta visto, que no pasara de
120 palabras) y por eso dejaba pasar la regla de antecedente siempre verdadero: citar
ALERTA_ESCANEO_RED es trivial cuando aparece en 59 de 60 episodios. Aqui la validacion
comprueba que el patron **selecciona**, y eso no se puede cumplir escribiendo mejor.

Nota sobre el coste: un rechazo cuesta una llamada extra. En la fase 4, con la validacion
de forma, se cayo el 1,7 % de las reflexiones. Aqui se espera rechazar bastante mas, y es
el comportamiento buscado: `docs/resultados.md` deja medido que el 79 % de los patrones de
un solo tipo no pasan la vara, y que aun asi 58 de 60 episodios admiten algun patron del
lenguaje que si la pasa. Si en la practica el modelo no encuentra ninguno, eso tambien es
un resultado, y se lee en `motivo` sin tener que mirar el codigo.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, Iterable, Mapping

from ..agents.llm_client import RespuestaChat, chat, modelo_de_rol
from ..agents.llm_defender import Plantilla
from .patron import Discriminacion
from .reflect import alertas_vistas, informe_de_episodio, tipos_vistos
from .schema_v2 import VERSION_ESQUEMA, ErrorDeReflexion, Leccion, extraer, validar

VERSION_PROMPT = "reflexion_v2"


def comprometidos_por(resultado) -> dict[str, list[str]]:
    """Que atacante llego a comprometer cada host, en algun momento del episodio.

    Se unen todas las fotos por turno: `verdad.comprometidos` es el conjunto **vigente** en
    ese turno, asi que un host restaurado desaparece de las fotos siguientes. Para medir un
    patron lo que importa es si llego a estar comprometido, no si seguia estandolo al
    final; si no, restaurar un host borraria la evidencia de que el patron acerto.
    """
    salida: dict[str, set[str]] = {}
    for foto in getattr(resultado, "instantaneas", []) or []:
        for host, atacantes in (foto.get("verdad", {}).get("comprometidos", {}) or {}).items():
            salida.setdefault(host, set()).update(atacantes)
    return {h: sorted(v) for h, v in sorted(salida.items())}


def _turno_del_perfil(resultado, perfil: str) -> int | None:
    """Cuando contuvo por primera vez al atacante del que habla el patron.

    Solo sirve para `Discriminacion.adelanto`, que es diagnostico: cuantos turnos antes se
    habria disparado el patron de lo que el defensor tardo en reaccionar. No entra en la
    decision de aceptar o rechazar.
    """
    detecciones = dict(getattr(resultado, "turno_deteccion", {}) or {})
    if perfil in detecciones:
        return detecciones[perfil]
    reales = [t for t in detecciones.values() if t is not None]
    return min(reales) if reales else None


@dataclass
class ResultadoLeccion:
    """Lo que devuelve la llamada, pase lo que pase. Nunca levanta hacia el runner."""

    leccion: Leccion | None
    informe: str
    discriminacion: Discriminacion | None = None
    intentos: int = 0
    motivo: str | None = None          # por que no hay leccion, si no la hay
    tipos_del_episodio: list[str] = field(default_factory=list)
    tokens_entrada: int = 0
    tokens_salida: int = 0
    latencia_s: float = 0.0
    desde_cache: bool = False
    modelo: str = ""
    version_prompt: str = VERSION_PROMPT

    @property
    def valida(self) -> bool:
        return self.leccion is not None

    def a_jsonl(self) -> dict:
        """La linea que se escribe en el JSONL del episodio.

        `discriminacion` se guarda aunque la leccion se haya rechazado: con ella se puede
        contar despues por que se cayeron, que es la pregunta de la fase 4b, sin volver a
        gastar una sola llamada.
        """
        return {
            "tipo": "leccion",
            "version_esquema": VERSION_ESQUEMA,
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
            "leccion": self.leccion.a_json() if self.leccion else None,
            "discriminacion": self.discriminacion.a_json() if self.discriminacion else None,
        }


def destilar(
    resultado,
    metricas=None,
    *,
    indice: int | None = None,
    modelo: str | None = None,
    version_prompt: str = VERSION_PROMPT,
    temperatura: float | None = None,
    semilla: int | None = None,
    # Igual que en la v1: los Nemotron 3.5 razonan por defecto y eso cuesta ~14x tokens de
    # salida. Es un parametro y no una constante para poder medirlo, no para activarlo sin
    # medirlo.
    pensar: bool = False,
    llamar: Callable[..., RespuestaChat] = chat,
    alertas: Iterable[Mapping] | None = None,
    verdad: Mapping[str, Iterable[str]] | None = None,
) -> ResultadoLeccion:
    """Pide el patron del episodio y lo mide. Un reintento con el motivo, y se descarta.

    `alertas` y `verdad` existen para las pruebas; en produccion salen del propio
    `resultado`, que es lo que garantiza que la medicion use la verdad del motor y no algo
    que el modelo haya podido influir.
    """
    plantilla = Plantilla.cargar(version_prompt)
    informe = informe_de_episodio(resultado, metricas, indice=indice)
    tipos = sorted(tipos_vistos(resultado))
    modelo = modelo or modelo_de_rol("defensor")
    vistas = list(alertas) if alertas is not None else alertas_vistas(resultado)
    cierto = dict(verdad) if verdad is not None else comprometidos_por(resultado)

    salida = ResultadoLeccion(
        leccion=None, informe=informe, tipos_del_episodio=tipos,
        modelo=modelo, version_prompt=version_prompt,
    )
    if not tipos:
        salida.motivo = "el episodio no genero ninguna alerta: no hay patron que medir"
        return salida
    if not any(cierto.values()):
        # Ningun host comprometido significa que ningun patron puede acertar, asi que
        # cualquiera que escribiera se rechazaria. Se ahorra la llamada.
        salida.motivo = "ningun host llego a estar comprometido: no hay nada que distinguir"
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
        salida.desde_cache = (
            r.desde_cache if intento == 1 else (salida.desde_cache and r.desde_cache)
        )
        try:
            cruda = extraer(r.texto)
            leccion, d = validar(
                cruda,
                vistas,
                cierto,
                turno_deteccion=_turno_del_perfil(resultado, cruda.perfil_atacante_estimado),
            )
        except ErrorDeReflexion as e:
            salida.motivo = str(e)[:400]
            salida.discriminacion = getattr(e, "discriminacion", None)
            aviso = (
                "Tu patron anterior se descarto al medirlo: "
                f"{salida.motivo}. Corrigelo y responde SOLO el objeto JSON pedido."
            )
            continue
        salida.leccion, salida.discriminacion, salida.motivo = leccion, d, None
        return salida
    return salida
