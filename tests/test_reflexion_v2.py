"""Pruebas del bucle de destilacion de la fase 4b. Ninguna llama al endpoint.

Lo que fijan es el comportamiento del bucle, no la calidad de un patron: cuando se ahorra
la llamada, que rechaza, que le devuelve al modelo en el reintento, y que guarda en el
JSONL cuando la leccion se cae. El cliente se sustituye por un doble que contesta lo que la
prueba quiera, porque un modelo real contesta distinto cada vez y entonces la prueba no
mide el bucle.
"""

from __future__ import annotations

import json

import pytest

from sandbox2v1.agents.llm_client import RespuestaChat
from sandbox2v1.memory.patron import Eslabon, Patron
from sandbox2v1.memory.reflect_v2 import (
    VERSION_PROMPT,
    ResultadoLeccion,
    comprometidos_por,
    destilar,
)
from sandbox2v1.memory.schema_v2 import VERSION_ESQUEMA

ESCANEO = "ALERTA_ESCANEO_RED"
PRIVILEGIO = "ALERTA_PRIVILEGIO_INUSUAL"
LOGIN = "ALERTA_LOGIN_FALLIDO"

CADENA = Patron(
    eslabones=(Eslabon(tipo=PRIVILEGIO, subred="usuarios"), Eslabon(tipo=ESCANEO)),
    mismo_host=True,
    separacion_max=4,
)
TRIVIAL = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred="cualquiera"),))


# --- dobles ----------------------------------------------------------------------------


def _a(t: int, tipo: str, host: str, subred: str = "usuarios") -> dict:
    return {"turno": t, "tipo": tipo, "host": host, "subred": subred, "severidad": "alta"}


def _foto(turno, alertas, comprometidos=None):
    return {
        "turno": turno,
        "verdad": {
            "comprometidos": comprometidos or {},
            "aislados": [], "alertas_falsas": [], "exfiltro": None,
            "activos": ["sigiloso", "ruidoso"],
        },
        "defensor": {"alertas": alertas, "aislados": [], "investigaciones": [],
                     "falsos_positivos": 0},
    }


class ResultadoFalso:
    """Un episodio con la cadena del sigiloso en pc-03 y ruido en el resto de la red."""

    def __init__(self, *, instantaneas=None):
        self.semilla = 3
        self.turnos = 12
        self.exfiltracion = False
        self.atacante_exfiltro = None
        self.defensor_gana = True
        self.hosts_comprometidos = 2
        self.hosts_comprometidos_ids = ["pc-03", "srv-db-01"]
        self.falsos_positivos = 3
        self.turno_deteccion = {"sigiloso": 11, "ruidoso": 4}
        self.alertas_totales = 10
        self.alertas_falsas = 6
        self.motivo_fin = "limite de turnos"
        self.registro = []
        self.instantaneas = instantaneas if instantaneas is not None else self._fotos()

    @staticmethod
    def _fotos():
        sig = {"pc-03": ["sigiloso"], "srv-db-01": ["sigiloso"]}
        return [
            _foto(1, [_a(1, LOGIN, "pc-01")], {"pc-01": ["ruidoso"]}),
            _foto(2, [_a(2, PRIVILEGIO, "pc-03")], {"pc-01": ["ruidoso"], "pc-03": ["sigiloso"]}),
            _foto(3, [_a(3, ESCANEO, "pc-02")], {"pc-03": ["sigiloso"]}),
            _foto(4, [_a(4, ESCANEO, "pc-03")], {"pc-03": ["sigiloso"]}),
            _foto(5, [_a(5, LOGIN, "pc-04")], sig),
            _foto(7, [_a(7, ESCANEO, "srv-web-01", "servidores")], sig),
            _foto(8, [_a(8, PRIVILEGIO, "srv-mail-01", "servidores")], sig),
            _foto(9, [_a(9, LOGIN, "dc-01", "critica")], sig),
            _foto(10, [_a(10, ESCANEO, "srv-file-01", "servidores")], sig),
        ]


def _cuerpo(patron: Patron = CADENA, **cambios) -> str:
    datos = {
        "perfil_atacante_estimado": "sigiloso",
        "patron": patron.a_json(),
        "por_que_distingue": "El escalado seguido de escaneo en la misma maquina de usuarios "
        "no sale del ruido.",
        "no_deja_de_vigilar": "Las transferencias grandes en la subred critica.",
        "accion_sugerida": "investigar_host",
        "confianza": 0.6,
    }
    datos.update(cambios)
    return json.dumps(datos)


class Doble:
    """Contesta la lista de textos en orden y cuenta cuantas veces la llamaron."""

    def __init__(self, *textos: str):
        self.textos = list(textos)
        self.usuarios: list[str] = []

    def __call__(self, modelo, mensajes, **kw):
        self.usuarios.append(mensajes[-1]["content"])
        texto = self.textos[min(len(self.usuarios) - 1, len(self.textos) - 1)]
        return RespuestaChat(
            texto=texto, modelo=modelo, tokens_entrada=100, tokens_salida=50,
            latencia_s=0.1, desde_cache=False,
        )


# --- la verdad con la que se mide ------------------------------------------------------


def test_la_verdad_se_une_sobre_todos_los_turnos():
    """Un host restaurado desaparece de las fotos siguientes; si se mirase solo la ultima,
    restaurarlo borraria la evidencia de que el patron acerto."""
    verdad = comprometidos_por(ResultadoFalso())
    assert verdad["pc-01"] == ["ruidoso"]          # solo aparece en el turno 1
    assert verdad["pc-03"] == ["sigiloso"]
    assert verdad["srv-db-01"] == ["sigiloso"]


# --- cuando no se gasta la llamada ------------------------------------------------------


def test_sin_alertas_no_se_llama_al_modelo():
    doble = Doble(_cuerpo())
    r = destilar(ResultadoFalso(instantaneas=[_foto(1, [])]), llamar=doble, modelo="m")
    assert not r.valida and not doble.usuarios
    assert "ninguna alerta" in (r.motivo or "")
    assert r.tokens_salida == 0


def test_sin_ningun_host_comprometido_no_se_llama_al_modelo():
    """Ningun patron podria acertar, asi que cualquiera se rechazaria al medirlo."""
    fotos = [_foto(1, [_a(1, ESCANEO, "pc-01")]), _foto(2, [_a(2, PRIVILEGIO, "pc-01")])]
    doble = Doble(_cuerpo())
    r = destilar(ResultadoFalso(instantaneas=fotos), llamar=doble, modelo="m")
    assert not r.valida and not doble.usuarios
    assert "nada que distinguir" in (r.motivo or "")


# --- el filtro ---------------------------------------------------------------------------


def test_un_patron_que_discrimina_entra_a_la_primera():
    doble = Doble(_cuerpo())
    r = destilar(ResultadoFalso(), llamar=doble, modelo="m")
    assert r.valida and r.intentos == 1 and r.motivo is None
    assert r.leccion.patron == CADENA
    assert r.discriminacion is not None and r.discriminacion.discrimina
    assert r.discriminacion.aciertos == 1 and r.discriminacion.fallos == 0
    assert r.tokens_entrada == 100 and r.tokens_salida == 50


def test_un_patron_trivial_se_rechaza_y_el_motivo_medido_vuelve_al_modelo():
    """El fallo de la fase 4, cerrado: el antecedente siempre verdadero no entra, y lo que
    se le devuelve al modelo son los numeros, no un regano generico."""
    doble = Doble(_cuerpo(patron=TRIVIAL), _cuerpo(patron=CADENA))
    r = destilar(ResultadoFalso(), llamar=doble, modelo="m")
    assert r.valida and r.intentos == 2
    segundo = doble.usuarios[1]
    assert "se descarto al medirlo" in segundo
    assert "precision" in segundo
    assert "pc-02" in segundo          # nombra donde se disparo de mas
    assert r.tokens_entrada == 200     # las dos llamadas se suman


def test_dos_patrones_malos_se_descartan_sin_tercera_llamada():
    doble = Doble(_cuerpo(patron=TRIVIAL))
    r = destilar(ResultadoFalso(), llamar=doble, modelo="m")
    assert not r.valida and r.intentos == 2 and len(doble.usuarios) == 2
    assert "precision" in (r.motivo or "")


def test_una_respuesta_rota_se_reintenta_con_el_motivo():
    doble = Doble("lo pense pero no se", _cuerpo())
    r = destilar(ResultadoFalso(), llamar=doble, modelo="m")
    assert r.valida and r.intentos == 2
    assert "JSON" in doble.usuarios[1]


def test_una_leccion_sin_alcance_no_entra():
    doble = Doble(_cuerpo(no_deja_de_vigilar="nada"))
    r = destilar(ResultadoFalso(), llamar=doble, modelo="m")
    assert not r.valida
    assert "no_deja_de_vigilar" in (r.motivo or "")


# --- lo que queda grabado ---------------------------------------------------------------


def test_el_jsonl_de_una_leccion_valida():
    r = destilar(ResultadoFalso(), llamar=Doble(_cuerpo()), modelo="m")
    linea = r.a_jsonl()
    assert linea["tipo"] == "leccion"
    assert linea["valida"] is True
    assert linea["version_prompt"] == VERSION_PROMPT
    assert linea["version_esquema"] == VERSION_ESQUEMA
    assert linea["leccion"]["patron_texto"] == CADENA.como_texto()
    assert linea["discriminacion"]["precision"] == pytest.approx(1.0)
    json.dumps(linea)  # tiene que poder escribirse tal cual


def test_el_jsonl_de_una_leccion_rechazada_guarda_la_medicion():
    """Sin esto, contar por que se caen las lecciones costaria volver a correr la rejilla."""
    r = destilar(ResultadoFalso(), llamar=Doble(_cuerpo(patron=TRIVIAL)), modelo="m")
    linea = r.a_jsonl()
    assert linea["valida"] is False and linea["leccion"] is None
    assert linea["discriminacion"] is not None
    assert linea["discriminacion"]["fallos"] >= 1
    assert linea["discriminacion"]["aciertos"] >= 0
    json.dumps(linea)


def test_el_informe_es_exactamente_el_de_la_v1():
    """B y C tienen que ver la misma informacion del episodio; si C viera mas, la ventaja
    de C podria ser informacion y no reflexion."""
    from sandbox2v1.memory.reflect import informe_de_episodio, resumen_crudo

    res = ResultadoFalso()
    r = destilar(res, llamar=Doble(_cuerpo()), modelo="m")
    assert r.informe == informe_de_episodio(res) == resumen_crudo(res)


def test_el_resultado_vacio_se_puede_serializar():
    vacia = ResultadoLeccion(leccion=None, informe="")
    assert vacia.a_jsonl()["leccion"] is None
    json.dumps(vacia.a_jsonl())


# --- el prompt no se edita, se versiona --------------------------------------------------


def test_el_prompt_nombra_todo_el_catalogo():
    """Misma alarma que en la v1: si alguien anade una accion al simulador o un tipo de
    alerta a la telemetria, el prompt se queda atras sin que nada falle al correr. Entonces
    toca crear un reflexion_v3.md, no retocar este."""
    from pathlib import Path

    from sandbox2v1.env.actions import TipoDefensa
    from sandbox2v1.env.telemetry import TIPOS_ALERTA

    texto = (Path("prompts") / f"{VERSION_PROMPT}.md").read_text(encoding="utf-8")
    faltan = [t for t in TIPOS_ALERTA if t not in texto]
    faltan += [a.value for a in TipoDefensa if a.value not in texto]
    assert not faltan, f"el prompt {VERSION_PROMPT} no nombra {faltan}"


def test_el_prompt_describe_el_lenguaje_de_patrones_que_existe():
    """Las claves del JSON que pide el prompt tienen que ser las que `Patron` sabe leer."""
    from pathlib import Path

    texto = (Path("prompts") / f"{VERSION_PROMPT}.md").read_text(encoding="utf-8")
    seccion = texto.split("=== sistema", 1)[1]
    for clave in ("eslabones", "mismo_host", "separacion_max", "subred", "tipo"):
        assert clave in seccion, f"el prompt no explica `{clave}`"
    for campo in ("por_que_distingue", "no_deja_de_vigilar", "accion_sugerida", "confianza"):
        assert campo in seccion


def test_el_prompt_no_sugiere_que_patron_escribir():
    """Si trajera la tactica, el experimento mediria el prompt y no la reflexion. Ningun
    tipo de alerta puede aparecer fuera de la lista que los enumera."""
    from pathlib import Path

    from sandbox2v1.env.telemetry import TIPOS_ALERTA

    sistema = (Path("prompts") / f"{VERSION_PROMPT}.md").read_text(encoding="utf-8")
    sistema = sistema.split("=== sistema", 1)[1]
    lista = "\n".join(
        l for l in sistema.splitlines() if sum(t in l for t in TIPOS_ALERTA) >= 2
    )
    sueltos = [
        t for t in TIPOS_ALERTA if sistema.count(t) > lista.count(t)
    ]
    assert not sueltos, f"el prompt nombra {sueltos} fuera de la lista: eso es una sugerencia"
