"""Pruebas de la fase 0: cache, claves, limitador y registro de modelos. Sin red."""

from __future__ import annotations

import time

import pytest

from sandbox2v1.agents.llm_client import (
    CacheEnDisco,
    ClienteNVIDIA,
    ErrorLLM,
    LimitadorDeTasa,
    cargar_config,
    modelo_de_rol,
)

MENSAJES = [{"role": "user", "content": "turno 1, sin alertas"}]


@pytest.fixture
def cli(tmp_path):
    return ClienteNVIDIA(cargar_config(), api_key="clave-de-prueba", cache_dir=tmp_path, rpm=1000)


def test_config_define_los_cinco_roles():
    roles = cargar_config()["roles"]
    assert {"defensor", "defensor_pequeno", "atacante_llm", "embed", "rerank"} <= set(roles)
    assert all(v.startswith("nvidia/") for v in roles.values())


def test_rol_desconocido_falla():
    with pytest.raises(KeyError):
        modelo_de_rol("defensor_imaginario")


def test_la_clave_es_estable_y_sensible_al_pedido():
    a = CacheEnDisco.clave("chat", {"model": "m", "temperature": 0.2})
    b = CacheEnDisco.clave("chat", {"temperature": 0.2, "model": "m"})
    c = CacheEnDisco.clave("chat", {"model": "m", "temperature": 0.7})
    assert a == b, "el orden de las llaves no debe cambiar la huella"
    assert a != c, "cambiar la temperatura debe cambiar la huella"


def test_cache_ida_y_vuelta(tmp_path):
    cache = CacheEnDisco(tmp_path)
    assert cache.leer("chat", "abc123") is None
    cache.escribir("chat", "abc123", {"respuesta": {"texto": "hola"}})
    assert cache.leer("chat", "abc123")["respuesta"]["texto"] == "hola"
    assert (cache.aciertos, cache.fallos) == (1, 1)


def test_segunda_llamada_identica_sale_de_la_cache(cli, monkeypatch):
    llamadas = {"n": 0}

    def falso_pedir(url, cuerpo):
        llamadas["n"] += 1
        return {
            "model": cuerpo["model"],
            "choices": [{"message": {"content": '{"accion": "no_hacer_nada"}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7},
        }

    monkeypatch.setattr(cli, "_pedir", falso_pedir)
    modelo = modelo_de_rol("defensor", cli.config)

    primera = cli.chat(modelo, MENSAJES)
    segunda = cli.chat(modelo, MENSAJES)

    assert llamadas["n"] == 1, "la repeticion no debe tocar el endpoint"
    assert primera.desde_cache is False and segunda.desde_cache is True
    assert primera.huella == segunda.huella
    assert segunda.texto == primera.texto
    assert (segunda.tokens_entrada, segunda.tokens_salida) == (11, 7)


def test_sin_cache_vuelve_a_pedir(tmp_path, monkeypatch):
    cli = ClienteNVIDIA(cargar_config(), api_key="k", cache_dir=tmp_path, usar_cache=False, rpm=1000)
    llamadas = {"n": 0}
    monkeypatch.setattr(
        cli,
        "_pedir",
        lambda url, cuerpo: (
            llamadas.__setitem__("n", llamadas["n"] + 1),
            {"model": "m", "choices": [{"message": {"content": "x"}}], "usage": {}},
        )[1],
    )
    cli.chat("nvidia/x", MENSAJES)
    cli.chat("nvidia/x", MENSAJES)
    assert llamadas["n"] == 2


def test_sin_clave_avisa_claro(tmp_path, monkeypatch):
    monkeypatch.delenv("NVIDIA_API_KEY", raising=False)
    cli = ClienteNVIDIA(cargar_config(), cache_dir=tmp_path)
    with pytest.raises(ErrorLLM, match="NVIDIA_API_KEY"):
        cli._cabeceras()


def test_clave_vacia_explicita_no_cae_al_entorno(tmp_path, monkeypatch):
    monkeypatch.setenv("NVIDIA_API_KEY", "clave-del-entorno")
    cli = ClienteNVIDIA(cargar_config(), api_key="", cache_dir=tmp_path)
    with pytest.raises(ErrorLLM, match="NVIDIA_API_KEY"):
        cli._cabeceras()


def test_pensar_viaja_en_el_cuerpo_y_cambia_la_huella(cli, monkeypatch):
    cuerpos = []
    monkeypatch.setattr(
        cli,
        "_pedir",
        lambda url, cuerpo: (
            cuerpos.append(cuerpo),
            {"model": "m", "choices": [{"message": {"content": "x"}}], "usage": {}},
        )[1],
    )
    sin = cli.chat("nvidia/x", MENSAJES)
    con = cli.chat("nvidia/x", MENSAJES, pensar=True)

    assert cuerpos[0]["chat_template_kwargs"] == {"thinking": False, "enable_thinking": False}
    assert cuerpos[1]["chat_template_kwargs"] == {"thinking": True, "enable_thinking": True}
    assert sin.huella != con.huella, "razonar o no debe ser parte de la clave de cache"


def test_limitador_frena_al_pasar_el_cupo():
    limitador = LimitadorDeTasa(por_minuto=2)
    inicio = time.monotonic()
    limitador.esperar()
    limitador.esperar()
    assert time.monotonic() - inicio < 0.5, "dentro del cupo no debe dormir"
    assert len(limitador._marcas) == 2


def test_rerank_arma_la_url_del_otro_host(cli, monkeypatch):
    visto = {}

    def falso_pedir(url, cuerpo):
        visto["url"] = url
        return {"rankings": [{"index": 1, "logit": 0.9}, {"index": 0, "logit": 0.1}]}

    monkeypatch.setattr(cli, "_pedir", falso_pedir)
    orden = cli.rerank(modelo_de_rol("rerank", cli.config), "consulta", ["a", "b"])

    assert visto["url"] == (
        "https://ai.api.nvidia.com/v1/retrieval/nvidia/nemotron-3.5-rerank-8b/reranking"
    )
    assert orden == [(1, 0.9), (0, 0.1)], "debe venir ordenado de mayor a menor"
