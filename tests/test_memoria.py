"""Pruebas de la fase 3: el esquema de memoria y el almacen.

Ninguna llama al endpoint. Los vectores son inventados a mano, porque lo que hay que
comprobar no es que el modelo embeba bien, sino que el almacen no mezcle secuencias, que
la validacion descarte lo generico y que la contabilidad de utilidad sume donde debe.
"""

from __future__ import annotations

import json
import math

import pytest

from sandbox2v1.env.actions import TipoDefensa
from sandbox2v1.eval.metrics import MetricasEpisodio
from sandbox2v1.memory.schema import (
    ACCIONES,
    MAX_PALABRAS,
    UMBRAL_FUSION,
    CONTENIDO_MEMORIA,
    ErrorDeReflexion,
    Reflexion,
    extraer,
    que_guarda,
    usa_memoria,
    validar,
)
from sandbox2v1.memory.store import (
    Memoria,
    bloque_de_lecciones,
    coseno,
    desempaquetar,
    empaquetar,
)
from sandbox2v1.runner.episode import CONDICIONES, ConfigExperimento

DIM = 16  # en produccion son 4096; aqui 16 basta y las pruebas son legibles


def vec(*valores: float) -> list[float]:
    """Vector de DIM dimensiones a partir de los primeros valores; el resto, ceros."""
    v = list(valores) + [0.0] * (DIM - len(valores))
    return v[:DIM]


def una_reflexion(**cambios) -> Reflexion:
    base = dict(
        perfil_atacante_estimado="sigiloso",
        senales_clave=["ALERTA_LOGIN_FALLIDO en srv-db-01"],
        error_principal="Aisle pc-01 por una alerta de fondo y deje avanzar al sigiloso",
        leccion=(
            "Si hay ALERTA_LOGIN_FALLIDO repetida en servidores, investigar_host en "
            "servidores antes de aislar en usuarios"
        ),
        accion_recomendada="investigar_host",
        confianza=0.7,
    )
    base.update(cambios)
    return Reflexion(**base)


def unas_metricas(**cambios) -> MetricasEpisodio:
    base = dict(
        semilla=0, condicion="memoria_con_reflexion", modelo="m", version_prompt="defensor_v2",
        turnos=20, exfiltracion=False, defensor_gana=True, hosts_comprometidos=2,
        falsos_positivos=3, turno_deteccion={"sigiloso": 9, "ruidoso": 4},
        tokens_entrada=100, tokens_salida=20,
    )
    base.update(cambios)
    return MetricasEpisodio(**base)


# --- el mapa de condiciones ----------------------------------------------------------


def test_la_condicion_a_no_lee_ni_escribe_memoria():
    """El control tiene que seguir siendo un control; esto es una prueba, no un comentario."""
    assert usa_memoria("sin_memoria") is False
    assert que_guarda("sin_memoria") is None


def test_b_guarda_resumen_y_c_reflexion():
    assert que_guarda("memoria_sin_reflexion") == "resumen"
    assert que_guarda("memoria_con_reflexion") == "reflexion"
    assert usa_memoria("memoria_sin_reflexion") and usa_memoria("memoria_con_reflexion")


def test_el_mapa_cubre_exactamente_las_condiciones_del_runner():
    """Si alguien anade una condicion y olvida decir que hace con la memoria, falla aqui."""
    assert set(CONTENIDO_MEMORIA) == set(CONDICIONES)


def test_una_condicion_desconocida_se_rechaza():
    with pytest.raises(ValueError):
        usa_memoria("memoria_magica")


@pytest.mark.parametrize(
    "archivo,condicion",
    [
        ("A_sin_memoria", "sin_memoria"),
        ("B_memoria_cruda", "memoria_sin_reflexion"),
        ("C_reflexion", "memoria_con_reflexion"),
    ],
)
def test_las_tres_configuraciones_cargan_y_solo_difieren_en_la_condicion(archivo, condicion):
    cfg = ConfigExperimento.cargar(f"configs/experiments/{archivo}.yaml")
    assert cfg.condicion == condicion
    a = ConfigExperimento.cargar("configs/experiments/A_sin_memoria.yaml")
    b = ConfigExperimento.cargar("configs/experiments/B_memoria_cruda.yaml")
    c = ConfigExperimento.cargar("configs/experiments/C_reflexion.yaml")
    # B y C tienen que correr EXACTAMENTE las mismas semillas: son las dos condiciones
    # que se comparan entre si y la prueba empareja semilla con semilla.
    assert b.semillas == c.semillas
    # A es el control y lleva mas semillas corridas que la rejilla de la fase 4 (las 20
    # de la fase 2, que se reusan sin volver a pagarlas). Basta que las de B y C esten
    # dentro: la comparacion descarta las semillas que no estan en las dos condiciones.
    assert set(cfg.semillas) <= set(a.semillas)
    assert cfg.escenario == a.escenario
    assert cfg.agresividad == a.agresividad
    assert cfg.defensor.model_dump() == a.defensor.model_dump()


# --- la reflexion y su validacion ----------------------------------------------------


def test_una_reflexion_concreta_pasa():
    r = una_reflexion()
    assert validar(r, ["ALERTA_LOGIN_FALLIDO", "ALERTA_ESCANEO_RED"]) is r


def test_se_rechaza_la_leccion_generica():
    """El riesgo numero uno del proyecto: suena bien y no cambia ninguna decision."""
    r = una_reflexion(
        senales_clave=["actividad sospechosa"],
        error_principal="No reaccione a tiempo",
        leccion="Hay que investigar antes de aislar",
    )
    with pytest.raises(ErrorDeReflexion, match="no cita"):
        validar(r, ["ALERTA_LOGIN_FALLIDO"])


def test_se_rechaza_citar_una_alerta_que_no_ocurrio():
    """Citar un tipo del catalogo no basta: tiene que haber salido en ESE episodio."""
    r = una_reflexion()
    with pytest.raises(ErrorDeReflexion, match="no ocurrieron"):
        validar(r, ["ALERTA_TRANSFERENCIA_GRANDE"])


def test_el_motivo_del_rechazo_dice_que_alertas_si_ocurrieron():
    """Ese texto es lo que se le devuelve al modelo en el unico reintento."""
    r = una_reflexion()
    with pytest.raises(ErrorDeReflexion) as e:
        validar(r, ["ALERTA_ESCANEO_RED"])
    assert "ALERTA_ESCANEO_RED" in str(e.value)


def test_se_rechaza_pasarse_de_palabras():
    r = una_reflexion(leccion="ALERTA_LOGIN_FALLIDO " + "palabra " * MAX_PALABRAS)
    with pytest.raises(ErrorDeReflexion, match="tope"):
        validar(r, ["ALERTA_LOGIN_FALLIDO"])


def test_una_accion_fuera_del_catalogo_no_valida():
    with pytest.raises(Exception):
        una_reflexion(accion_recomendada="desconectar_el_cable")


@pytest.mark.parametrize("accion", [t.value for t in TipoDefensa])
def test_todas_las_acciones_del_catalogo_son_aceptables(accion):
    assert accion in ACCIONES
    una_reflexion(accion_recomendada=accion)


def test_la_confianza_esta_acotada():
    with pytest.raises(Exception):
        una_reflexion(confianza=1.4)


@pytest.mark.parametrize(
    "texto",
    [
        '{"perfil_atacante_estimado":"ruidoso","senales_clave":["ALERTA_ESCANEO_RED en pc-01"],'
        '"error_principal":"tarde","leccion":"Si ALERTA_ESCANEO_RED, aislar_host",'
        '"accion_recomendada":"aislar_host","confianza":0.5}',
        'Aqui va mi reflexion:\n```json\n{"perfil_atacante_estimado":"ruidoso",'
        '"senales_clave":["ALERTA_ESCANEO_RED en pc-01"],"error_principal":"tarde",'
        '"leccion":"Si ALERTA_ESCANEO_RED, aislar_host","accion_recomendada":"aislar_host",'
        '"confianza":0.5}\n```\nEso es todo.',
    ],
)
def test_extraer_tolera_prosa_y_cercas(texto):
    r = extraer(texto)
    assert r.accion_recomendada == "aislar_host"


@pytest.mark.parametrize("texto", ["sin json", "[1,2,3]", "{no es json}"])
def test_extraer_rechaza_lo_que_no_es_una_reflexion(texto):
    with pytest.raises(ErrorDeReflexion):
        extraer(texto)


def test_el_texto_a_embeber_lleva_situacion_y_regla():
    """Se embebe la situacion, no la redaccion: por eso entran senales y perfil."""
    t = una_reflexion().texto_a_embeber()
    assert "sigiloso" in t and "ALERTA_LOGIN_FALLIDO" in t and "investigar_host" in t


# --- vectores ------------------------------------------------------------------------


def test_el_vector_sobrevive_al_viaje_por_sqlite():
    v = [0.5, -0.25, 0.125, 0.0]
    assert desempaquetar(empaquetar(v)) == pytest.approx(v)


def test_coseno_es_uno_consigo_mismo_y_cero_con_el_ortogonal():
    a, b = vec(1, 0), vec(0, 1)
    assert coseno(a, a) == pytest.approx(1.0)
    assert coseno(a, b) == pytest.approx(0.0)


def test_coseno_del_vector_nulo_no_revienta():
    assert coseno(vec(0), vec(1, 1)) == 0.0


def test_coseno_exige_la_misma_dimension():
    with pytest.raises(ValueError):
        coseno([1.0, 0.0], [1.0, 0.0, 0.0])


# --- el almacen ----------------------------------------------------------------------


@pytest.fixture
def mem(tmp_path):
    with Memoria(tmp_path / "memoria.sqlite") as m:
        yield m


def _guardar(mem, *, condicion="memoria_con_reflexion", semilla=0, indice=0, v=None, **kw):
    eid = mem.guardar_episodio(
        condicion=condicion, semilla=semilla, indice_en_secuencia=indice,
        metricas=unas_metricas(semilla=semilla, condicion=condicion, **kw),
    )
    rid, fus = mem.guardar_reflexion(
        episodio_id=eid, condicion=condicion, semilla=semilla,
        reflexion=una_reflexion(), embedding=v if v is not None else vec(1, 0),
    )
    return eid, rid, fus


def test_guardar_y_recuperar_una_reflexion(mem):
    eid, rid, fus = _guardar(mem)
    assert not fus
    filas = mem.candidatas("memoria_con_reflexion", 0)
    assert [f.id for f in filas] == [rid]
    assert filas[0].episodio_id == eid
    assert filas[0].reflexion.accion_recomendada == "investigar_host"
    assert filas[0].embedding == pytest.approx(vec(1, 0))


def test_la_memoria_no_cruza_semillas(mem):
    _guardar(mem, semilla=0)
    _guardar(mem, semilla=1)
    assert len(mem.candidatas("memoria_con_reflexion", 0)) == 1
    assert len(mem.candidatas("memoria_con_reflexion", 1)) == 1
    assert len(mem.candidatas("memoria_con_reflexion", 2)) == 0


def test_la_memoria_no_cruza_condiciones(mem):
    """B y C pueden compartir archivo y aun asi no verse: la clave es (condicion, semilla)."""
    _guardar(mem, condicion="memoria_con_reflexion", semilla=0)
    _guardar(mem, condicion="memoria_sin_reflexion", semilla=0)
    assert len(mem.candidatas("memoria_con_reflexion", 0)) == 1
    assert len(mem.candidatas("memoria_sin_reflexion", 0)) == 1


def test_dos_reflexiones_casi_iguales_se_fusionan_en_vez_de_duplicarse(mem):
    _guardar(mem, v=vec(1, 0))
    _, rid2, fus = _guardar(mem, indice=1, v=vec(1, 0.01))
    assert fus, f"coseno {coseno(vec(1, 0), vec(1, 0.01)):.4f} deberia pasar de {UMBRAL_FUSION}"
    filas = mem.candidatas("memoria_con_reflexion", 0)
    assert len(filas) == 1 and filas[0].evidencia == 2 and filas[0].id == rid2


def test_dos_reflexiones_distintas_conviven(mem):
    _guardar(mem, v=vec(1, 0))
    _guardar(mem, indice=1, v=vec(0, 1))
    assert len(mem.candidatas("memoria_con_reflexion", 0)) == 2


def test_mas_parecidas_ordena_por_coseno(mem):
    _guardar(mem, v=vec(1, 0))
    _guardar(mem, indice=1, v=vec(0, 1))
    _guardar(mem, indice=2, v=vec(0.6, 0.8))
    orden = mem.mas_parecidas("memoria_con_reflexion", 0, vec(1, 0), k=2)
    assert [round(p, 3) for _, p in orden] == [1.0, 0.6]


def test_una_reflexion_nueva_nace_con_utilidad_uno(mem):
    """Si naciera en cero, se archivaria sin haber tenido ocasion de servir."""
    _guardar(mem)
    assert mem.candidatas("memoria_con_reflexion", 0)[0].utilidad == 1.0


def test_recuperar_cuenta_y_queda_registrado(mem):
    eid, rid, _ = _guardar(mem)
    mem.registrar_recuperacion(
        episodio_id=eid, reflexion_id=rid, turno=1, similitud=0.8, rerank=2.1, posicion=0
    )
    assert mem.candidatas("memoria_con_reflexion", 0)[0].veces_recuperada == 1
    filas = mem.recuperadas_en(eid)
    assert len(filas) == 1 and filas[0]["turno"] == 1 and filas[0]["puntaje_rerank"] == 2.1


def test_acreditar_solo_sube_a_las_que_estuvieron_presentes(mem):
    eid, rid, _ = _guardar(mem)
    _, otra, _ = _guardar(mem, indice=1, v=vec(0, 1))
    mem.registrar_recuperacion(episodio_id=eid, reflexion_id=rid, turno=1)
    assert mem.acreditar(eid, util=True) == 1
    por_id = {f.id: f for f in mem.candidatas("memoria_con_reflexion", 0)}
    assert por_id[rid].veces_util == 1 and por_id[otra].veces_util == 0


def test_acreditar_sin_credito_no_sube_nada(mem):
    eid, rid, _ = _guardar(mem)
    mem.registrar_recuperacion(episodio_id=eid, reflexion_id=rid, turno=1)
    mem.acreditar(eid, util=False)
    f = mem.candidatas("memoria_con_reflexion", 0)[0]
    assert f.veces_util == 0 and f.utilidad == 0.0


def _recuperar_en_episodios(mem, rid, n, *, turnos=(0, 3, 10), desde=1):
    """La leccion entra al prompt en n episodios distintos, en varios turnos de cada uno."""
    for i in range(n):
        eid = mem.guardar_episodio(
            condicion="memoria_con_reflexion", semilla=0, indice_en_secuencia=desde + i,
            metricas=unas_metricas(semilla=0, condicion="memoria_con_reflexion"),
        )
        for t in turnos:
            mem.registrar_recuperacion(episodio_id=eid, reflexion_id=rid, turno=t)


def test_se_archiva_lo_muy_recuperado_y_poco_util(mem):
    _, rid, _ = _guardar(mem)
    _recuperar_en_episodios(mem, rid, 5)
    assert mem.archivar_inutiles("memoria_con_reflexion", 0) == [rid]
    assert mem.candidatas("memoria_con_reflexion", 0) == []
    assert len(mem.candidatas("memoria_con_reflexion", 0, incluir_archivadas=True)) == 1


def test_archivar_no_borra_la_fila(mem):
    """Archivada sale del prompt, no del analisis posterior."""
    eid, rid, _ = _guardar(mem)
    mem.registrar_recuperacion(episodio_id=eid, reflexion_id=rid, turno=0)
    _recuperar_en_episodios(mem, rid, 5)
    mem.archivar_inutiles("memoria_con_reflexion", 0)
    assert mem.recuperadas_en(eid) != []


def test_no_se_archiva_lo_poco_recuperado(mem):
    _, rid, _ = _guardar(mem)
    _recuperar_en_episodios(mem, rid, 4)
    assert mem.archivar_inutiles("memoria_con_reflexion", 0) == []


def test_recuperar_en_varios_turnos_del_mismo_episodio_cuenta_una_vez(mem):
    """El bug que arruino la primera corrida de C.

    `veces_util` sube una vez por episodio. Si `veces_recuperada` subiera una vez por
    turno, con recuperacion en los turnos 0, 3 y 10 la utilidad tendria un techo de
    1/3 = 0,333 y el umbral de archivado de 0,3 archivaria casi cualquier leccion. En la
    corrida real archivo 29 de 31. El detalle por turno se conserva en `recuperaciones`.
    """
    eid, rid, _ = _guardar(mem)
    for t in (0, 3, 10):
        mem.registrar_recuperacion(episodio_id=eid, reflexion_id=rid, turno=t)
    f = mem.candidatas("memoria_con_reflexion", 0)[0]
    assert f.veces_recuperada == 1, "la unidad es el episodio, no el turno"
    assert len(mem.recuperadas_en(eid)) == 3, "el detalle por turno no se pierde"
    mem.acreditar(eid, util=True)
    assert mem.candidatas("memoria_con_reflexion", 0)[0].utilidad == 1.0


def test_una_leccion_util_en_todos_los_episodios_nunca_se_archiva(mem):
    """Con el techo de 1/3 esta leccion se archivaba: util en todos y aun asi fuera."""
    _, rid, _ = _guardar(mem)
    for i in range(6):
        eid = mem.guardar_episodio(
            condicion="memoria_con_reflexion", semilla=0, indice_en_secuencia=i + 1,
            metricas=unas_metricas(semilla=0, condicion="memoria_con_reflexion"),
        )
        for t in (0, 3, 10):
            mem.registrar_recuperacion(episodio_id=eid, reflexion_id=rid, turno=t)
        mem.acreditar(eid, util=True)
    f = mem.candidatas("memoria_con_reflexion", 0)[0]
    assert f.utilidad == 1.0
    assert mem.archivar_inutiles("memoria_con_reflexion", 0) == []


def test_la_media_movil_mira_solo_los_ultimos_episodios(mem):
    for i, compr in enumerate([10, 10, 0, 0, 0, 0, 0]):
        mem.guardar_episodio(
            condicion="memoria_con_reflexion", semilla=0, indice_en_secuencia=i,
            metricas=unas_metricas(hosts_comprometidos=compr),
        )
    assert mem.media_movil("memoria_con_reflexion", 0, "hosts_comprometidos", n=5) == 0.0
    assert mem.media_movil("memoria_con_reflexion", 0, "hosts_comprometidos", n=7) == pytest.approx(20 / 7)


def test_la_media_movil_de_una_secuencia_vacia_es_none(mem):
    assert mem.media_movil("memoria_con_reflexion", 99, "falsos_positivos") is None


def test_la_media_movil_rechaza_un_campo_inventado(mem):
    with pytest.raises(ValueError):
        mem.media_movil("memoria_con_reflexion", 0, "suerte")


def test_los_resumenes_son_lo_que_recupera_la_condicion_b(mem):
    mem.guardar_episodio(
        condicion="memoria_sin_reflexion", semilla=0, indice_en_secuencia=0,
        metricas=unas_metricas(condicion="memoria_sin_reflexion"),
        resumen="el ruidoso entro por pc-01 y llego a srv-web-01",
        embedding_resumen=vec(1, 0),
    )
    # Un episodio sin resumen ni vector no es candidato: no hay nada que recuperar.
    mem.guardar_episodio(
        condicion="memoria_sin_reflexion", semilla=0, indice_en_secuencia=1,
        metricas=unas_metricas(condicion="memoria_sin_reflexion"),
    )
    r = mem.resumenes("memoria_sin_reflexion", 0)
    assert len(r) == 1 and r[0].embedding == pytest.approx(vec(1, 0))


def test_la_ficha_del_episodio_guarda_las_detecciones(mem):
    eid = mem.guardar_episodio(
        condicion="memoria_con_reflexion", semilla=3, indice_en_secuencia=0,
        metricas=unas_metricas(semilla=3, turno_deteccion={"sigiloso": None, "ruidoso": 6}),
        ruta_jsonl="runs/C_reflexion/ep_0003.jsonl",
    )
    f = mem.episodios("memoria_con_reflexion", 3)[0]
    assert f["id"] == eid
    assert f["turno_deteccion_sigiloso"] is None and f["turno_deteccion_ruidoso"] == 6
    assert f["ruta_jsonl"].endswith("ep_0003.jsonl")


def test_el_archivo_se_reabre_sin_perder_nada(tmp_path):
    ruta = tmp_path / "memoria.sqlite"
    with Memoria(ruta) as m:
        _, rid, _ = _guardar(m)
    with Memoria(ruta) as m:
        assert [f.id for f in m.candidatas("memoria_con_reflexion", 0)] == [rid]


# --- el bloque que entra al prompt ---------------------------------------------------


def test_el_bloque_recorta_al_presupuesto(mem):
    for i in range(6):
        _guardar(mem, indice=i, v=vec(math.cos(i), math.sin(i)))
    filas = mem.candidatas("memoria_con_reflexion", 0)
    completo = bloque_de_lecciones(filas, tope_tokens=10_000)
    recortado = bloque_de_lecciones(filas, tope_tokens=60)
    assert len(recortado) < len(completo)
    assert len(recortado.splitlines()) < len(filas)


def test_el_bloque_vacio_es_cadena_vacia():
    assert bloque_de_lecciones([]) == ""


def test_el_bloque_no_filtra_la_verdad_del_episodio(mem):
    """Lo que entra al prompt es la regla, no lo que el defensor no podia saber."""
    _guardar(mem)
    bloque = bloque_de_lecciones(mem.candidatas("memoria_con_reflexion", 0))
    assert "comprometido" not in bloque.lower()
    assert json.dumps(bloque)  # es texto plano, serializable tal cual
