"""Pruebas de la memoria de la fase 4b: lecciones y credito por ejes.

La prueba que da sentido al archivo es `test_una_leccion_tipo_oraculo_se_archiva_aunque_
brille_en_un_eje`: reproduce con numeros lo que midio la prueba del techo —detectar al
sigiloso en 3,83 turnos y arruinar todo lo demas— y comprueba que el credito de la fase 4,
que era un solo bit, le habria dado la nota maxima y el de la fase 4b la archiva.
"""

from __future__ import annotations

import pytest

from sandbox2v1.eval.metrics import TOPE_TURNOS
from sandbox2v1.memory.patron import Eslabon, Patron
from sandbox2v1.memory.schema_v2 import EJES_CREDITO, Leccion
from sandbox2v1.memory.store_v2 import MemoriaV2, bloque_de_lecciones_v2

ESCANEO = "ALERTA_ESCANEO_RED"
PRIVILEGIO = "ALERTA_PRIVILEGIO_INUSUAL"
TRANSFERENCIA = "ALERTA_TRANSFERENCIA_GRANDE"
COND = "memoria_con_reflexion"
DIM = 8


class MetricasFalsas:
    def __init__(self, **kw):
        self.modelo = "m"
        self.version_prompt = "defensor_v2"
        self.turnos = kw.get("turnos", 20)
        self.hosts_comprometidos = kw.get("hosts_comprometidos", 2)
        self.falsos_positivos = kw.get("falsos_positivos", 8)
        self.exfiltracion = kw.get("exfiltracion", False)
        self.turno_deteccion = kw.get("turno_deteccion", {"sigiloso": 9, "ruidoso": 6})
        self.tokens_entrada = 1000
        self.tokens_salida = 200


def una_leccion(tipo: str = PRIVILEGIO, **cambios) -> Leccion:
    datos = {
        "perfil_atacante_estimado": "sigiloso",
        "patron": Patron(
            eslabones=(Eslabon(tipo=tipo, subred="usuarios"), Eslabon(tipo=ESCANEO)),
            separacion_max=4,
        ),
        "por_que_distingue": "Esa secuencia no sale del ruido de fondo.",
        "no_deja_de_vigilar": "Las transferencias grandes en la subred critica.",
        "accion_sugerida": "investigar_host",
        "confianza": 0.6,
    }
    datos.update(cambios)
    return Leccion(**datos)


@pytest.fixture
def mem(tmp_path):
    with MemoriaV2(tmp_path / "memoria.sqlite") as m:
        yield m


def _vec(x: float) -> list[float]:
    return [x] + [0.0] * (DIM - 1)


def _semilla_con_episodio_cero(mem, semilla=0, **kw):
    """El episodio 0 es la foto sin memoria: la referencia contra la que se juzga todo."""
    return mem.guardar_episodio(
        condicion=COND, semilla=semilla, indice_en_secuencia=0,
        metricas=MetricasFalsas(**kw),
    )


# --- guardar y leer --------------------------------------------------------------------


def test_una_leccion_vuelve_entera_del_disco(mem):
    ep = _semilla_con_episodio_cero(mem)
    lid, fusionada = mem.guardar_leccion(
        episodio_id=ep, condicion=COND, semilla=0, leccion=una_leccion(),
        discriminacion={"precision": 1.0, "aciertos": 2}, embedding=_vec(1.0),
    )
    assert not fusionada
    (fila,) = mem.lecciones(COND, 0)
    assert fila.id == lid
    assert fila.leccion == una_leccion()
    assert fila.discriminacion["precision"] == 1.0
    assert fila.embedding == pytest.approx(_vec(1.0))
    assert fila.balance == {} and fila.episodios_juzgados == 0


def test_dos_lecciones_casi_identicas_se_fusionan_y_suman_evidencia(mem):
    ep = _semilla_con_episodio_cero(mem)
    kw = dict(episodio_id=ep, condicion=COND, semilla=0)
    primera, _ = mem.guardar_leccion(**kw, leccion=una_leccion(), embedding=_vec(1.0))
    segunda, fusionada = mem.guardar_leccion(**kw, leccion=una_leccion(), embedding=_vec(0.999))
    assert fusionada and segunda == primera
    (fila,) = mem.lecciones(COND, 0)
    assert fila.evidencia == 2


def test_una_secuencia_no_ve_las_lecciones_de_otra_semilla(mem):
    for s in (0, 1):
        ep = _semilla_con_episodio_cero(mem, semilla=s)
        mem.guardar_leccion(
            episodio_id=ep, condicion=COND, semilla=s,
            leccion=una_leccion(), embedding=_vec(1.0 if s == 0 else -1.0),
        )
    assert len(mem.lecciones(COND, 0)) == 1
    assert len(mem.lecciones(COND, 0, tambien_semillas=[1])) == 2


def test_el_contador_de_recuperacion_sube_una_vez_por_episodio(mem):
    """La v1 tocaba `reflexiones`; un id de leccion no esta ahi y el contador se quedaria
    en cero sin que nada fallase."""
    ep = _semilla_con_episodio_cero(mem)
    lid, _ = mem.guardar_leccion(
        episodio_id=ep, condicion=COND, semilla=0, leccion=una_leccion(), embedding=_vec(1.0)
    )
    for turno in (0, 3, 10):
        mem.registrar_recuperacion(episodio_id="ep_x", reflexion_id=lid, turno=turno)
    (fila,) = mem.lecciones(COND, 0)
    assert fila.veces_recuperada == 1
    assert len(mem.recuperadas_en("ep_x")) == 3


# --- la referencia ------------------------------------------------------------------------


def test_la_referencia_es_el_episodio_cero_y_censura_la_deteccion_nula(mem):
    _semilla_con_episodio_cero(mem, turno_deteccion={"sigiloso": None, "ruidoso": 6})
    assert mem.referencia(COND, 0, "deteccion_sigiloso") == float(TOPE_TURNOS)
    assert mem.referencia(COND, 0, "deteccion_ruidoso") == 6.0
    assert mem.referencia(COND, 0, "falsos_positivos") == 8.0


def test_sin_episodio_cero_no_hay_referencia_y_el_credito_se_salta(mem):
    """Si la semilla empieza por el episodio 1, no hay foto limpia contra la que comparar."""
    mem.guardar_episodio(
        condicion=COND, semilla=4, indice_en_secuencia=1, metricas=MetricasFalsas()
    )
    assert mem.referencia(COND, 4, "deteccion_sigiloso") is None


def test_un_eje_inventado_no_se_acredita_en_silencio(mem):
    with pytest.raises(ValueError, match="eje"):
        mem.referencia(COND, 0, "lo_que_sea")


# --- el credito por ejes -------------------------------------------------------------------


def _leccion_presente(mem, episodio_id="ep_1", semilla=0):
    ep0 = _semilla_con_episodio_cero(mem, semilla=semilla)
    lid, _ = mem.guardar_leccion(
        episodio_id=ep0, condicion=COND, semilla=semilla,
        leccion=una_leccion(), embedding=_vec(1.0),
    )
    mem.registrar_recuperacion(episodio_id=episodio_id, reflexion_id=lid, turno=0)
    return lid


def test_el_credito_escribe_un_signo_por_eje(mem):
    lid = _leccion_presente(mem)
    escritas = mem.acreditar_ejes(
        "ep_1",
        valores={
            "deteccion_sigiloso": 4,      # referencia 9 -> mejor
            "deteccion_ruidoso": 20,      # referencia 6 -> peor
            "hosts_comprometidos": 2,     # referencia 2 -> empate
            "falsos_positivos": 3,        # referencia 8 -> mejor
        },
    )
    assert escritas == dict.fromkeys(EJES_CREDITO, 1)
    bal = mem.balance(lid)
    assert bal["deteccion_sigiloso"] == (1, 0)
    assert bal["deteccion_ruidoso"] == (0, 1)
    assert bal["hosts_comprometidos"] == (0, 0)   # el empate no cuenta para ningun lado
    assert bal["falsos_positivos"] == (1, 0)


def test_una_deteccion_nula_cuenta_como_el_tope_y_no_como_dato_que_falta(mem):
    """Si "nunca lo detecto" se saltara, el eje se saltaria justo en el peor episodio."""
    lid = _leccion_presente(mem)
    mem.acreditar_ejes("ep_1", valores={"deteccion_ruidoso": None})
    assert mem.balance(lid)["deteccion_ruidoso"] == (0, 1)


def test_acreditar_dos_veces_el_mismo_episodio_no_duplica(mem):
    lid = _leccion_presente(mem)
    for _ in range(2):
        mem.acreditar_ejes("ep_1", valores={"deteccion_sigiloso": 4})
    assert mem.balance(lid)["deteccion_sigiloso"] == (1, 0)


def test_sin_lecciones_presentes_no_se_escribe_credito(mem):
    _semilla_con_episodio_cero(mem)
    assert mem.acreditar_ejes("ep_sin_nada", valores={"deteccion_sigiloso": 1}) == dict.fromkeys(
        EJES_CREDITO, 0
    )


# --- archivar ---------------------------------------------------------------------------


def test_una_leccion_que_mejora_todo_no_se_archiva(mem):
    lid = _leccion_presente(mem)
    for i, ep in enumerate(("ep_1", "ep_2")):
        if i:
            mem.registrar_recuperacion(episodio_id=ep, reflexion_id=lid, turno=0)
        mem.acreditar_ejes(ep, valores={
            "deteccion_sigiloso": 4, "deteccion_ruidoso": 3,
            "hosts_comprometidos": 0, "falsos_positivos": 1,
        })
    assert mem.archivar_daninas(COND, 0) == []
    assert len(mem.lecciones(COND, 0)) == 1


def test_una_leccion_tipo_oraculo_se_archiva_aunque_brille_en_un_eje(mem):
    """La prueba del techo con numeros: optima sobre el sigiloso, desastre en lo demas.

    Con el credito binario de la fase 4 y la deteccion del sigiloso como eje, esta leccion
    habria sacado utilidad 1,0 en los dos episodios y habria sobrevivido.
    """
    lid = _leccion_presente(mem)
    for i, ep in enumerate(("ep_1", "ep_2")):
        if i:
            mem.registrar_recuperacion(episodio_id=ep, reflexion_id=lid, turno=0)
        mem.acreditar_ejes(ep, valores={
            "deteccion_sigiloso": 4,       # referencia 9: mejor, y por mucho
            "deteccion_ruidoso": 21,       # referencia 6: peor, y por mucho
            "hosts_comprometidos": 5,      # referencia 2: peor
            "falsos_positivos": 2,         # referencia 8: mejor
        })
    bal = mem.balance(lid)
    assert bal["deteccion_sigiloso"] == (2, 0)     # brillaria en el eje unico de la v1
    archivadas = mem.archivar_daninas(COND, 0)
    assert [a[0] for a in archivadas] == [lid]
    assert archivadas[0][1] in {"deteccion_ruidoso", "hosts_comprometidos"}
    assert mem.lecciones(COND, 0) == []
    assert len(mem.lecciones(COND, 0, incluir_archivadas=True)) == 1


def test_no_se_archiva_antes_de_tener_episodios_suficientes(mem):
    lid = _leccion_presente(mem)
    mem.acreditar_ejes("ep_1", valores={"deteccion_ruidoso": 30, "hosts_comprometidos": 9})
    assert mem.archivar_daninas(COND, 0, minimo_episodios=2) == []
    assert mem.archivar_daninas(COND, 0, minimo_episodios=1) == [(lid, "deteccion_ruidoso")]


# --- lo que llega al prompt ----------------------------------------------------------------


def test_el_bloque_del_prompt_no_lleva_la_accion_ni_nombra_hosts(mem):
    ep = _semilla_con_episodio_cero(mem)
    mem.guardar_leccion(
        episodio_id=ep, condicion=COND, semilla=0,
        leccion=una_leccion(accion_sugerida="aislar_host"), embedding=_vec(1.0),
    )
    bloque = bloque_de_lecciones_v2(mem.lecciones(COND, 0))
    assert "aislar" not in bloque
    assert "pc-0" not in bloque and "srv-" not in bloque
    assert "Sin dejar de vigilar" in bloque


def test_el_bloque_respeta_el_presupuesto_de_tokens(mem):
    ep = _semilla_con_episodio_cero(mem)
    for i, tipo in enumerate((PRIVILEGIO, TRANSFERENCIA, ESCANEO)):
        # Vectores ortogonales: si fueran paralelos se fusionarian y no habria tres.
        v = [0.0] * DIM
        v[i] = 1.0
        mem.guardar_leccion(
            episodio_id=ep, condicion=COND, semilla=0,
            leccion=una_leccion(tipo=tipo), embedding=v,
        )
    assert len(mem.lecciones(COND, 0)) == 3
    corto = bloque_de_lecciones_v2(mem.lecciones(COND, 0), tope_tokens=40)
    assert corto.count("\n") < 2


def test_las_mas_parecidas_ordenan_por_coseno(mem):
    ep = _semilla_con_episodio_cero(mem)
    for tipo, v in ((PRIVILEGIO, _vec(1.0)), (TRANSFERENCIA, [0.0, 1.0] + [0.0] * (DIM - 2))):
        mem.guardar_leccion(
            episodio_id=ep, condicion=COND, semilla=0,
            leccion=una_leccion(tipo=tipo), embedding=v,
        )
    (mejor, sim), _ = mem.mas_parecidas_v2(COND, 0, _vec(1.0), k=2)
    assert sim == pytest.approx(1.0)
    assert PRIVILEGIO in mejor.leccion.patron.tipos


# --- rehacer una corrida -------------------------------------------------------------------


def test_olvidar_borra_tambien_las_lecciones_y_sus_creditos(mem):
    """Sin esto, `--rehacer` dejaria vivas las lecciones de la corrida anterior."""
    lid = _leccion_presente(mem)
    mem.acreditar_ejes("ep_1", valores={"deteccion_sigiloso": 4})
    borradas = mem.olvidar(COND, 0)
    assert borradas["lecciones"] == 1 and borradas["creditos"] == 1
    assert mem.lecciones(COND, 0, incluir_archivadas=True) == []
    assert mem.balance(lid) == {}
    assert mem.referencia(COND, 0, "deteccion_sigiloso") is None
