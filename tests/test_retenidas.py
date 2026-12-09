"""Pruebas de la evaluacion en semillas retenidas (fase 4, paso 2).

Sin endpoint: defensor por reglas y dobles para embedding y rerank. Lo que se comprueba
aqui es la propiedad que hace valida la prueba de generalizacion: el episodio retenido
**lee** la memoria entrenada y no **escribe** nada en ella.
"""

from __future__ import annotations

import json

import pytest

from sandbox2v1.memory.store import Memoria
from sandbox2v1.runner import episode as ep

from test_secuencia import (  # type: ignore[import-not-found]
    EmbebedorDoble,
    ReflexionDoble,
    explotar,
    lineas,
    reordenar_identidad,
    una_config,
)


def entrenar(cfg, raiz, semillas=(7,), episodios=2):
    """Deja una memoria entrenada en runs/<nombre>/memoria.sqlite."""
    emb = EmbebedorDoble()
    for s in semillas:
        ep.correr_secuencia(
            cfg, s, raiz=raiz, episodios=episodios, verboso=False,
            embeber=emb, reordenar=reordenar_identidad,
            reflexionar_con=ReflexionDoble(),
        )
    return emb


def estado(cfg, raiz):
    """Lo que hay guardado en la memoria, para comparar antes y despues."""
    with Memoria.de_experimento(cfg.nombre, raiz) as m:
        refl = {
            f.id: (f.evidencia, f.veces_recuperada, f.veces_util, f.archivada)
            for f in m.candidatas(cfg.condicion, 7, incluir_archivadas=True)
        }
        return m.semillas(cfg.condicion), refl


def test_un_episodio_retenido_lee_la_memoria_de_las_semillas_de_entrenamiento(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret")
    emb = entrenar(cfg, tmp_path, semillas=(7, 8))

    filas = ep.correr_retenidas(
        cfg, [99], raiz=tmp_path, verboso=False, embeber=emb, reordenar=reordenar_identidad
    )
    assert len(filas) == 1 and filas[0].semilla == 99

    ruta = tmp_path / "C_ret_retenidas" / "ep_0099.jsonl"
    cab = lineas(ruta, "cabecera")[0]
    assert cab["experimento"] == "C_ret_retenidas"
    assert cab["semillas_fuente"] == [7, 8]
    assert cab["memoria"] and cab["caracteres_memoria"] > 0
    # Recupero lecciones que vienen de otras semillas, que es justo lo que mide.
    recs = lineas(ruta, "recuperacion")
    assert recs and any(r["ids"] for r in recs)


def test_el_episodio_retenido_no_escribe_nada_en_la_memoria(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret2")
    emb = entrenar(cfg, tmp_path, semillas=(7,))
    antes = estado(cfg, tmp_path)

    ep.correr_retenidas(
        cfg, [99, 100], raiz=tmp_path, verboso=False, embeber=emb,
        reordenar=reordenar_identidad,
    )
    # Ni ficha de episodio, ni reflexion nueva, ni credito, ni archivado.
    assert estado(cfg, tmp_path) == antes


def test_no_reflexiona_en_los_episodios_retenidos(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret3")
    emb = entrenar(cfg, tmp_path, semillas=(7,))
    # Si intentara reflexionar, este doble explota y la prueba falla.
    ep.correr_retenidas(
        cfg, [99], raiz=tmp_path, verboso=False, embeber=emb,
        reordenar=reordenar_identidad,
    )
    ruta = tmp_path / "C_ret3_retenidas" / "ep_0099.jsonl"
    assert lineas(ruta, "reflexion") == []
    assert lineas(ruta, "memoria") == []


def test_una_semilla_que_ya_entreno_no_puede_ser_retenida(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret4")
    emb = entrenar(cfg, tmp_path, semillas=(7,))
    with pytest.raises(ValueError, match=r"\[7\] ya estan en la memoria"):
        ep.correr_retenidas(
            cfg, [7, 99], raiz=tmp_path, verboso=False, embeber=emb,
            reordenar=reordenar_identidad,
        )


def test_sin_entrenamiento_previo_se_niega_en_vez_de_evaluar_el_vacio(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret5")
    with pytest.raises(ValueError, match="no tiene episodios"):
        ep.correr_retenidas(cfg, [99], raiz=tmp_path, verboso=False, embeber=explotar)


def test_la_memoria_puede_venir_de_otro_experimento(tmp_path):
    entreno = una_config("memoria_con_reflexion", nombre="C_fuente")
    emb = entrenar(entreno, tmp_path, semillas=(7,))
    evalua = una_config("memoria_con_reflexion", nombre="C_destino")
    ep.correr_retenidas(
        evalua, [99], memoria_de="C_fuente", raiz=tmp_path, verboso=False,
        embeber=emb, reordenar=reordenar_identidad,
    )
    cab = lineas(tmp_path / "C_destino_retenidas" / "ep_0099.jsonl", "cabecera")[0]
    assert cab["semillas_fuente"] == [7]
    # La memoria de origen sigue intacta y el destino no creo almacen propio.
    assert not (tmp_path / "C_destino" / "memoria.sqlite").exists()


def test_en_la_condicion_a_no_se_abre_memoria_ni_se_llama_a_nada(tmp_path):
    cfg = una_config("sin_memoria", nombre="A_ret")
    filas = ep.correr_retenidas(
        cfg, [99], raiz=tmp_path, verboso=False, embeber=explotar, reordenar=explotar
    )
    assert len(filas) == 1
    assert not (tmp_path / "A_ret" / "memoria.sqlite").exists()
    cab = lineas(tmp_path / "A_ret_retenidas" / "ep_0099.jsonl", "cabecera")[0]
    assert cab["semillas_fuente"] == [] and not cab["memoria"]


def test_los_episodios_retenidos_no_se_mezclan_con_los_de_entrenamiento(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret6")
    emb = entrenar(cfg, tmp_path, semillas=(7,), episodios=2)
    ep.correr_retenidas(
        cfg, [99], raiz=tmp_path, verboso=False, embeber=emb,
        reordenar=reordenar_identidad,
    )
    entrenamiento = ep.cargar_metricas("C_ret6", tmp_path)
    retenidos = ep.cargar_metricas("C_ret6_retenidas", tmp_path)
    assert {m.semilla for m in entrenamiento} == {7}
    assert {m.semilla for m in retenidos} == {99}


def test_la_condicion_b_tambien_se_evalua_en_retenidas(tmp_path):
    cfg = una_config("memoria_sin_reflexion", nombre="B_ret")
    emb = entrenar(cfg, tmp_path, semillas=(7,), episodios=2)
    ep.correr_retenidas(
        cfg, [99], raiz=tmp_path, verboso=False, embeber=emb,
        reordenar=reordenar_identidad,
    )
    cab = lineas(tmp_path / "B_ret_retenidas" / "ep_0099.jsonl", "cabecera")[0]
    assert cab["semillas_fuente"] == [7]
    assert cab["memoria"], "B deberia llegar con los resumenes crudos de la semilla 7"


def test_el_cli_acepta_retenidas(tmp_path, monkeypatch, capsys):
    vistas = {}

    def falso(cfg, semillas, **kw):
        vistas["semillas"] = list(semillas)
        vistas["memoria_de"] = kw.get("memoria_de")
        return [
            m for m in [None] if m
        ] or [_metricas_minimas(s) for s in semillas]

    monkeypatch.setattr(ep, "correr_retenidas", falso)
    ep.main([
        "--config", "configs/experiments/C_reflexion.yaml",
        "--retenidas", "101", "--retenidas", "102",
        "--memoria-de", "C_reflexion", "--runs", str(tmp_path),
    ])
    assert vistas == {"semillas": [101, 102], "memoria_de": "C_reflexion"}
    assert "no escribe memoria" in capsys.readouterr().out


def _metricas_minimas(semilla: int):
    from sandbox2v1.eval.metrics import MetricasEpisodio

    return MetricasEpisodio(
        semilla=semilla, condicion="memoria_con_reflexion", turnos=5,
        exfiltracion=False, defensor_gana=True, hosts_comprometidos=0,
        falsos_positivos=0,
    )


def test_el_json_del_episodio_retenido_es_legible_entero(tmp_path):
    cfg = una_config("memoria_con_reflexion", nombre="C_ret7")
    emb = entrenar(cfg, tmp_path, semillas=(7,))
    ep.correr_retenidas(
        cfg, [99], raiz=tmp_path, verboso=False, embeber=emb,
        reordenar=reordenar_identidad,
    )
    ruta = tmp_path / "C_ret7_retenidas" / "ep_0099.jsonl"
    tipos = [json.loads(l)["tipo"] for l in ruta.read_text().splitlines() if l.strip()]
    assert tipos[0] == "cabecera" and tipos[-1] == "metricas"
