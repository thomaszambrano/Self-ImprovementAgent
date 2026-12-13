"""Pruebas del esquema de leccion de la fase 4b.

Tres de ellas existen por tres cosas que la fase 4 dejo medidas, y estan ahi para que el
fallo no pueda volver sin romper la suite:

- `test_una_leccion_con_patron_trivial_no_entra`: el antecedente siempre verdadero (32 de
  60 lecciones de la fase 4 tenian forma si-entonces y el antecedente se cumplia en casi
  todos los hosts).
- `test_el_bloque_del_prompt_no_lleva_la_accion`: la parte imperativa es la que el defensor
  obedecia a ciegas (31 de esas 32 mandaban aislar).
- `test_no_deja_de_vigilar_es_obligatorio_y_no_vale_un_hueco`: la leccion del oraculo, que
  era perfecta sobre el sigiloso, ciego al defensor sobre el ruidoso (6,0 a 21,3 turnos).
"""

from __future__ import annotations

import json

import pytest

from sandbox2v1.memory.patron import CUALQUIERA, Eslabon, Patron
from sandbox2v1.memory.schema_v2 import (
    EJES_CREDITO,
    MAX_PALABRAS_V2,
    VERSION_ESQUEMA,
    ErrorDeReflexion,
    Leccion,
    extraer,
    validar,
)

ESCANEO = "ALERTA_ESCANEO_RED"
PRIVILEGIO = "ALERTA_PRIVILEGIO_INUSUAL"
EXPLOTACION = "ALERTA_EXPLOTACION_SERVICIO"
LOGIN = "ALERTA_LOGIN_FALLIDO"


def al(turno: int, tipo: str, host: str, subred: str = "usuarios") -> dict:
    return {"turno": turno, "tipo": tipo, "host": host, "subred": subred, "severidad": "media"}


def un_episodio() -> tuple[list[dict], dict[str, list[str]]]:
    """El mismo reparto que en `test_patron.py`: cadena del sigiloso y ruido por todas partes."""
    alertas = [
        al(2, PRIVILEGIO, "pc-03"),
        al(4, ESCANEO, "pc-03"),
        al(6, EXPLOTACION, "srv-db-01", "servidores"),
        al(1, LOGIN, "pc-01"),
        al(3, ESCANEO, "pc-02"),
        al(5, LOGIN, "pc-04"),
        al(7, ESCANEO, "srv-web-01", "servidores"),
        al(8, PRIVILEGIO, "srv-mail-01", "servidores"),
        al(9, LOGIN, "dc-01", "critica"),
        al(10, ESCANEO, "srv-file-01", "servidores"),
    ]
    verdad = {"pc-03": ["sigiloso"], "srv-db-01": ["sigiloso"], "pc-01": ["ruidoso"]}
    return alertas, verdad


CADENA = Patron(
    eslabones=(Eslabon(tipo=PRIVILEGIO, subred="usuarios"), Eslabon(tipo=ESCANEO)),
    mismo_host=True,
    separacion_max=4,
)
TRIVIAL = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred=CUALQUIERA),))


def una_leccion(patron: Patron = CADENA, **cambios) -> Leccion:
    datos = {
        "perfil_atacante_estimado": "sigiloso",
        "patron": patron,
        "por_que_distingue": "El escalado y el escaneo seguidos en la misma maquina de usuarios "
        "no aparecen juntos en el ruido de fondo.",
        "no_deja_de_vigilar": "Las transferencias grandes en la subred critica, que esta cadena "
        "no cubre.",
        "accion_sugerida": "investigar_host",
        "confianza": 0.6,
    }
    datos.update(cambios)
    return Leccion(**datos)


# --- la forma de la leccion ----------------------------------------------------------


def test_la_leccion_no_tiene_campo_de_texto_imperativo():
    """La v1 tenia `leccion: str`, y ahi vivia la orden. Si vuelve, esto falla."""
    campos = set(Leccion.model_fields)
    assert "leccion" not in campos
    assert campos == {
        "perfil_atacante_estimado",
        "patron",
        "por_que_distingue",
        "no_deja_de_vigilar",
        "accion_sugerida",
        "confianza",
    }


def test_el_patron_llega_como_objeto_o_como_json():
    desde_json = una_leccion(patron=CADENA.a_json())
    assert desde_json.patron == CADENA


def test_una_accion_fuera_del_catalogo_no_se_construye():
    with pytest.raises(Exception, match="catalogo"):
        una_leccion(accion_sugerida="llamar_al_soc")


def test_confianza_fuera_de_rango_no_se_construye():
    with pytest.raises(Exception):
        una_leccion(confianza=1.4)


def test_no_deja_de_vigilar_es_obligatorio_y_no_vale_un_hueco():
    with pytest.raises(Exception):
        una_leccion(no_deja_de_vigilar="")
    with pytest.raises(Exception, match="vigilando"):
        una_leccion(no_deja_de_vigilar="ninguno")
    with pytest.raises(Exception, match="vigilando"):
        una_leccion(por_que_distingue="  n/a  ")


# --- que se recupera y que no --------------------------------------------------------


def test_el_bloque_del_prompt_no_lleva_la_accion():
    bloque = una_leccion(accion_sugerida="aislar_host").como_bloque()
    assert "aislar" not in bloque
    assert "privilegio" in bloque.lower()
    assert "Sin dejar de vigilar" in bloque
    assert "confianza 0.6" in bloque


def test_el_texto_a_embeber_describe_la_situacion_no_la_accion():
    texto = una_leccion(accion_sugerida="aislar_host").texto_a_embeber()
    assert "aislar" not in texto
    assert "sigiloso" in texto


def test_ni_el_bloque_ni_el_texto_nombran_un_host_concreto():
    """Condicionar sobre `pc-03` seria memorizar la semilla, no aprender."""
    lec = una_leccion()
    for salida in (lec.como_bloque(), lec.texto_a_embeber()):
        assert "pc-0" not in salida and "srv-" not in salida


# --- la prueba de discriminacion como filtro de entrada -------------------------------


def test_una_leccion_con_patron_trivial_no_entra():
    alertas, verdad = un_episodio()
    with pytest.raises(ErrorDeReflexion, match="precision"):
        validar(una_leccion(patron=TRIVIAL), alertas, verdad, turno_deteccion=12)


def test_una_leccion_con_patron_que_discrimina_entra_y_trae_su_medicion():
    alertas, verdad = un_episodio()
    lec, d = validar(una_leccion(), alertas, verdad, turno_deteccion=12)
    assert lec.patron == CADENA
    assert d.discrimina and d.aciertos == 1 and d.fallos == 0
    assert d.precision == pytest.approx(1.0)
    assert d.a_json()["perfil"] == "sigiloso"


def test_un_patron_que_no_se_cumple_en_ningun_host_no_entra():
    alertas, verdad = un_episodio()
    jamas = Patron(eslabones=(Eslabon(tipo=EXPLOTACION, subred="critica"),))
    with pytest.raises(ErrorDeReflexion, match="no se cumple"):
        validar(una_leccion(patron=jamas), alertas, verdad)


def test_el_tope_de_palabras_se_mide_sobre_el_texto_libre():
    alertas, verdad = un_episodio()
    largo = " ".join(["palabra"] * (MAX_PALABRAS_V2 + 1))
    with pytest.raises(ErrorDeReflexion, match="palabras"):
        validar(una_leccion(por_que_distingue=largo), alertas, verdad)
    # El patron no cuenta: una cadena de tres eslabones no gasta presupuesto de prosa.
    lec, _ = validar(una_leccion(), alertas, verdad)
    assert lec.palabras() <= MAX_PALABRAS_V2


# --- leer la respuesta del modelo ------------------------------------------------------


def test_extraer_tolera_cercas_de_codigo_y_prosa_alrededor():
    cuerpo = json.dumps(una_leccion().a_json())
    texto = f"Vale, lo pienso un momento.\n```json\n{cuerpo}\n```\nEspero que sirva."
    assert extraer(texto).patron == CADENA


def test_ida_y_vuelta_por_json():
    original = una_leccion()
    vuelta = extraer(json.dumps(original.a_json()))
    assert vuelta == original
    assert original.a_json()["version_esquema"] == VERSION_ESQUEMA
    assert original.a_json()["patron_texto"] == CADENA.como_texto()


def test_una_respuesta_sin_json_da_un_motivo_y_no_un_crash():
    with pytest.raises(ErrorDeReflexion, match="JSON"):
        extraer("Creo que el atacante entro por la subred de usuarios.")
    with pytest.raises(ErrorDeReflexion, match="JSON invalido"):
        extraer("{ esto no es json }")


def test_un_tipo_de_alerta_inventado_vuelve_como_motivo_corregible():
    """El modelo tiene un reintento; necesita leer que fallo, no un volcado de pydantic."""
    datos = una_leccion().a_json()
    datos["patron"]["eslabones"][0]["tipo"] = "ALERTA_QUE_NO_EXISTE"
    with pytest.raises(ErrorDeReflexion) as e:
        extraer(json.dumps(datos))
    assert "no existe" in str(e.value)
    assert str(e.value).count("\n") == 0


def test_un_campo_que_falta_vuelve_nombrado():
    datos = una_leccion().a_json()
    del datos["no_deja_de_vigilar"]
    with pytest.raises(ErrorDeReflexion, match="no_deja_de_vigilar"):
        extraer(json.dumps(datos))


# --- el credito ------------------------------------------------------------------------


def test_el_credito_tiene_un_eje_por_cada_atacante_y_por_cada_dano():
    """Un solo eje premiaria exactamente la leccion del oraculo, que fue la peor de todas
    en hosts comprometidos y en episodios ganados."""
    assert "deteccion_sigiloso" in EJES_CREDITO
    assert "deteccion_ruidoso" in EJES_CREDITO
    assert "hosts_comprometidos" in EJES_CREDITO
    assert len(EJES_CREDITO) == len(set(EJES_CREDITO)) >= 3
