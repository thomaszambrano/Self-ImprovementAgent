"""Pruebas de la guarda contra repetir una corrida encima de otra.

El defecto que cubren: la SQLite vive en `runs/<nombre>/memoria.sqlite` y persiste entre
corridas. Sin guarda, repetir condicion y semilla dejaba que el episodio 0 de la segunda
vuelta recuperara lecciones de la primera, y eso no hace fallar nada: solo invalida la
comparacion. Sin endpoint: defensor por reglas y dobles.
"""

from __future__ import annotations

import pytest

from sandbox2v1.memory.store import Memoria
from sandbox2v1.runner import episode as ep

from test_secuencia import (  # type: ignore[import-not-found]
    EmbebedorDoble,
    ReflexionDoble,
    una_config,
)


def correr(cfg, raiz, *, semillas=(7,), rehacer=False):
    return ep.correr_experimento(
        cfg, semillas=list(semillas), raiz=raiz, episodios=2, verboso=False,
        rehacer=rehacer,
    )


def test_correr_dos_veces_lo_mismo_falla_en_vez_de_contaminar(tmp_path):
    cfg = una_config("sin_memoria", nombre="A_dup")
    correr(cfg, tmp_path)
    with pytest.raises(FileExistsError, match=r"ya tiene episodios de las semillas \[7\]"):
        correr(cfg, tmp_path)


def test_el_mensaje_dice_como_salir_del_paso(tmp_path):
    cfg = una_config("sin_memoria", nombre="A_dup2")
    correr(cfg, tmp_path)
    with pytest.raises(FileExistsError, match="--rehacer"):
        correr(cfg, tmp_path)


def test_rehacer_deja_la_segunda_corrida_igual_que_la_primera(tmp_path):
    cfg = una_config("sin_memoria", nombre="A_dup3")
    primera = correr(cfg, tmp_path)
    segunda = correr(cfg, tmp_path, rehacer=True)
    assert [m.falsos_positivos for m in primera] == [m.falsos_positivos for m in segunda]
    assert len(list((tmp_path / "A_dup3").glob("ep_*.jsonl"))) == 2


def test_rehacer_borra_las_lecciones_de_la_corrida_anterior(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_dup")
    emb = EmbebedorDoble()
    ep.correr_secuencia(cfg, 7, raiz=tmp_path, episodios=3, verboso=False,
                        embeber=emb, reflexionar_con=ReflexionDoble())
    with Memoria.de_experimento("C_dup", tmp_path) as m:
        assert len(m.candidatas("memoria_con_reflexion", 7, incluir_archivadas=True)) > 0
        assert m.semillas("memoria_con_reflexion") == [7]

    ep.limpiar_secuencia(cfg, 7, tmp_path, verboso=False)

    with Memoria.de_experimento("C_dup", tmp_path) as m:
        assert m.candidatas("memoria_con_reflexion", 7, incluir_archivadas=True) == []
        assert m.semillas("memoria_con_reflexion") == []
    assert ep.episodios_ya_en_disco("C_dup", 7, tmp_path) == []


def test_limpiar_una_semilla_no_toca_las_otras(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_dup2")
    emb = EmbebedorDoble()
    for s in (7, 8):
        ep.correr_secuencia(cfg, s, raiz=tmp_path, episodios=2, verboso=False,
                            embeber=emb, reflexionar_con=ReflexionDoble())
    ep.limpiar_secuencia(cfg, 7, tmp_path, verboso=False)
    with Memoria.de_experimento("C_dup2", tmp_path) as m:
        assert m.semillas("memoria_con_reflexion") == [8]
        assert m.candidatas("memoria_con_reflexion", 8, incluir_archivadas=True)
    assert ep.episodios_ya_en_disco("C_dup2", 8, tmp_path)


def test_limpiar_lo_que_no_existe_no_falla(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_vacio")
    ep.limpiar_secuencia(cfg, 99, tmp_path, verboso=False)  # no levanta


def test_olvidar_devuelve_cuantas_filas_borro(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_cuenta")
    emb = EmbebedorDoble()
    ep.correr_secuencia(cfg, 7, raiz=tmp_path, episodios=3, verboso=False,
                        embeber=emb, reflexionar_con=ReflexionDoble())
    with Memoria.de_experimento("C_cuenta", tmp_path) as m:
        borradas = m.olvidar("memoria_con_reflexion", 7)
    assert borradas["episodios"] == 3
    assert borradas["reflexiones"] >= 1
    assert borradas["recuperaciones"] >= 1


def test_una_semilla_nueva_pasa_la_guarda_aunque_haya_otras_corridas(tmp_path):
    cfg = una_config("sin_memoria", nombre="A_mixto")
    correr(cfg, tmp_path, semillas=(7,))
    filas = correr(cfg, tmp_path, semillas=(8,))
    assert {m.semilla for m in filas} == {8}


def test_los_episodios_retenidos_tambien_estan_protegidos(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret_dup")
    emb = EmbebedorDoble()
    ep.correr_secuencia(cfg, 7, raiz=tmp_path, episodios=2, verboso=False,
                        embeber=emb, reflexionar_con=ReflexionDoble())
    ep.correr_retenidas(cfg, [99], raiz=tmp_path, verboso=False, embeber=emb)
    with pytest.raises(FileExistsError, match="C_ret_dup_retenidas"):
        ep.correr_retenidas(cfg, [99], raiz=tmp_path, verboso=False, embeber=emb)
    # Con --rehacer vuelve a correr, y la memoria de entrenamiento sigue intacta.
    ep.correr_retenidas(cfg, [99], raiz=tmp_path, verboso=False, embeber=emb, rehacer=True)
    with Memoria.de_experimento("C_ret_dup", tmp_path) as m:
        assert m.semillas("memoria_con_reflexion") == [7]
