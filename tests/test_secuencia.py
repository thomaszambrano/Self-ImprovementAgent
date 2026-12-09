"""Pruebas del bucle completo: episodio, reflexion, memoria, recuperacion, credito.

Ninguna llama al endpoint. El defensor es el de reglas (no gasta API) y las tres piezas
que si costarian —la reflexion, el embedding y el reranker— entran como dobles. Lo que se
fija aqui no es la calidad de ninguna leccion, sino la mecanica: que haya una reflexion
por episodio, que cada episodio registre lo que recupero, que la condicion A no toque la
memoria, y que una semilla no vea la memoria de otra.

Es la prueba que acompana al criterio de la fase 3 de PLAN.md. Con dobles comprueba el
bucle; la corrida real de 10 episodios con el modelo es otra cosa y cuesta tokens.
"""

from __future__ import annotations

import json

import pytest

from sandbox2v1.memory.reflect import ResultadoReflexion
from sandbox2v1.memory.schema import Reflexion
from sandbox2v1.memory.store import Memoria
from sandbox2v1.runner.episode import (
    ConfigDefensor,
    ConfigExperimento,
    correr_experimento,
    correr_secuencia,
    ruta_episodio,
)

# Dimension holgada: el doble de embedding da una ranura propia a cada texto distinto,
# asi que dos lecciones distintas nunca se parecen por un artefacto del doble.
DIM = 64


# --- configuraciones y dobles --------------------------------------------------------


def una_config(condicion: str, *, nombre: str | None = None, episodios: int = 3, semillas=(7,)):
    """La misma configuracion para las tres condiciones salvo la condicion.

    Defensor de reglas a proposito: el bucle de memoria no depende de que el defensor sea
    un LLM, y asi estas pruebas corren en medio segundo y sin clave de API.
    """
    return ConfigExperimento(
        nombre=nombre or f"prueba_{condicion}",
        condicion=condicion,
        escenario="configs/scenarios/red_10_hosts.yaml",
        agresividad=1,
        semillas=list(semillas),
        defensor=ConfigDefensor(tipo="reglas"),
        episodios_por_secuencia=episodios,
        metrica_de_credito="falsos_positivos",
    )


class ReflexionDoble:
    """Devuelve una leccion distinta por llamada, con su vector propio.

    Distinta a proposito: si todas fueran iguales el almacen las fusionaria (que es lo
    correcto) y no se podria comprobar que hay una reflexion por episodio.
    """

    def __init__(self, *, valida: bool = True) -> None:
        self.valida = valida
        self.llamadas: list[dict] = []

    def __call__(self, resultado, metricas=None, **kw):
        self.llamadas.append({"indice": kw.get("indice"), "semilla": kw.get("semilla")})
        if not self.valida:
            return ResultadoReflexion(
                reflexion=None, informe="informe", intentos=2,
                motivo="la leccion no cita ninguna alerta del episodio",
                tipos_del_episodio=["ALERTA_ESCANEO_RED"], modelo="doble",
            )
        n = len(self.llamadas) - 1
        return ResultadoReflexion(
            reflexion=Reflexion(
                perfil_atacante_estimado="ruidoso",
                senales_clave=[f"ALERTA_ESCANEO_RED en pc-0{n % 9}"],
                error_principal="Aisle sin investigar",
                leccion=f"Si ALERTA_ESCANEO_RED en pc-0{n % 9}, entonces aislar_host en pc-0{n % 9}",
                accion_recomendada="aislar_host",
                confianza=0.6,
            ),
            informe="informe", intentos=1, tipos_del_episodio=["ALERTA_ESCANEO_RED"],
            tokens_entrada=100, tokens_salida=40, modelo="doble",
        )


class EmbebedorDoble:
    """Un vector distinto por texto, estable y ortogonal entre textos distintos.

    Sin ortogonalidad el coseno entre dos lecciones distintas pasaria del umbral de
    fusion (0,92) y el almacen las juntaria por un artefacto del doble, no por el diseno.
    """

    def __init__(self) -> None:
        self.textos: list[str] = []
        self.tipos: list[str] = []
        self.ranuras: dict[str, int] = {}

    def __call__(self, modelo, textos, **kw):
        self.tipos.append(kw.get("tipo_entrada", ""))
        salida = []
        for t in textos:
            self.textos.append(t)
            ranura = self.ranuras.setdefault(t, len(self.ranuras) % DIM)
            v = [0.0] * DIM
            v[ranura] = 1.0
            salida.append(v)
        return salida


def reordenar_identidad(modelo, consulta, pasajes):
    return [(i, 10.0 - i) for i in range(len(pasajes))]


def explotar(*a, **kw):
    raise AssertionError("la condicion A no debe llamar a ningun endpoint")


def lineas(ruta, tipo):
    return [
        d for d in (json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines() if l.strip())
        if d.get("tipo") == tipo
    ]


def correr(cfg, semilla=7, *, raiz, refl=None, emb=None, **kw):
    return correr_secuencia(
        cfg, semilla, raiz=raiz, verboso=False,
        reflexionar_con=refl or ReflexionDoble(),
        embeber=emb or EmbebedorDoble(),
        reordenar=reordenar_identidad,
        **kw,
    )


# --- el criterio de la fase 3 --------------------------------------------------------


def test_diez_episodios_de_c_dejan_diez_reflexiones_validas(tmp_path):
    """El criterio de PLAN.md, con dobles: 10 episodios, 10 reflexiones, todas validas."""
    cfg = una_config("memoria_con_reflexion", episodios=10)
    refl = ReflexionDoble()
    filas = correr(cfg, raiz=tmp_path, refl=refl)

    assert len(filas) == 10
    assert [f.indice_en_secuencia for f in filas] == list(range(10))
    assert [ll["indice"] for ll in refl.llamadas] == list(range(10))

    with Memoria.de_experimento(cfg.nombre, tmp_path) as mem:
        assert len(mem.episodios("memoria_con_reflexion", 7)) == 10
        vivas = mem.candidatas("memoria_con_reflexion", 7)
        assert len(vivas) == 9, "nueve lecciones distintas; la decima repite y se fusiona"
        assert sum(f.evidencia for f in vivas) == 10

    for i in range(10):
        ruta = ruta_episodio(cfg.nombre, 7, tmp_path, i)
        reflexiones = lineas(ruta, "reflexion")
        assert len(reflexiones) == 1 and reflexiones[0]["valida"]


def test_cada_episodio_registra_lo_que_recupero(tmp_path):
    """Sin esto no se puede atribuir nada: hay que saber que leccion estaba delante."""
    cfg = una_config("memoria_con_reflexion", episodios=4)
    correr(cfg, raiz=tmp_path)

    with Memoria.de_experimento(cfg.nombre, tmp_path) as mem:
        fichas = mem.episodios("memoria_con_reflexion", 7)
        recuperadas = {f["indice_en_secuencia"]: len(mem.recuperadas_en(f["id"])) for f in fichas}
    assert recuperadas[0] == 0, "en el primer episodio la memoria esta vacia"
    assert all(recuperadas[i] > 0 for i in (1, 2, 3)), recuperadas

    ruta = ruta_episodio(cfg.nombre, 7, tmp_path, 3)
    recs = lineas(ruta, "recuperacion")
    assert recs, "el JSONL tambien lo lleva, no solo la base"
    # El turno 0 es el bloque inicial, que se elige por evidencia y no gasta llamada; los
    # turnos 3 y 10 son las dos consultas de verdad.
    assert {r["turno"] for r in recs} <= {0, 3, 10}
    assert [r["modo"] for r in recs if r["turno"] == 0] == ["evidencia"]


def test_la_condicion_a_no_abre_memoria_ni_llama_a_nada(tmp_path):
    """La prueba que pide el criterio de la fase 3 por el lado de la ablacion."""
    cfg = una_config("sin_memoria", episodios=3)
    filas = correr_secuencia(
        cfg, 7, raiz=tmp_path, verboso=False,
        reflexionar_con=explotar, embeber=explotar, reordenar=explotar,
    )
    assert len(filas) == 3
    assert not (tmp_path / cfg.nombre / "memoria.sqlite").exists()
    for i in range(3):
        ruta = ruta_episodio(cfg.nombre, 7, tmp_path, i)
        assert not lineas(ruta, "reflexion") and not lineas(ruta, "recuperacion")
        cabecera = lineas(ruta, "cabecera")[0]
        assert cabecera["memoria"] is False and cabecera["caracteres_memoria"] == 0


# --- la condicion B ------------------------------------------------------------------


def test_la_condicion_b_guarda_el_resumen_crudo_y_ninguna_leccion(tmp_path):
    cfg = una_config("memoria_sin_reflexion", episodios=3)
    refl = ReflexionDoble()
    correr(cfg, raiz=tmp_path, refl=refl)

    assert refl.llamadas == [], "B no pide ninguna reflexion: ahi esta la diferencia"
    with Memoria.de_experimento(cfg.nombre, tmp_path) as mem:
        assert len(mem.resumenes("memoria_sin_reflexion", 7)) == 3
        assert mem.candidatas("memoria_sin_reflexion", 7) == []
    assert not lineas(ruta_episodio(cfg.nombre, 7, tmp_path, 1), "reflexion")


def test_el_bloque_de_b_llega_al_defensor_desde_el_segundo_episodio(tmp_path):
    cfg = una_config("memoria_sin_reflexion", episodios=2)
    correr(cfg, raiz=tmp_path)
    primero = lineas(ruta_episodio(cfg.nombre, 7, tmp_path, 0), "cabecera")[0]
    segundo = lineas(ruta_episodio(cfg.nombre, 7, tmp_path, 1), "cabecera")[0]
    assert primero["caracteres_memoria"] == 0
    assert segundo["caracteres_memoria"] > 0 and segundo["memoria"] is True


# --- orden y aislamiento -------------------------------------------------------------


def test_la_media_movil_se_mide_antes_de_guardar_el_episodio(tmp_path, monkeypatch):
    """Si se midiera despues, el episodio entraria en la media contra la que se juzga."""
    orden: list[str] = []
    media_real, guardar_real = Memoria.media_movil, Memoria.guardar_episodio

    def media(self, *a, **kw):
        orden.append("media")
        return media_real(self, *a, **kw)

    def guardar(self, *a, **kw):
        orden.append("guardar")
        return guardar_real(self, *a, **kw)

    monkeypatch.setattr(Memoria, "media_movil", media)
    monkeypatch.setattr(Memoria, "guardar_episodio", guardar)
    correr(una_config("memoria_con_reflexion", episodios=3), raiz=tmp_path)
    assert orden == ["media", "guardar"] * 3


def test_la_memoria_de_una_semilla_no_entra_en_la_otra(tmp_path):
    cfg = una_config("memoria_con_reflexion", episodios=2, semillas=(7, 8))
    for s in (7, 8):
        correr(cfg, s, raiz=tmp_path)
    with Memoria.de_experimento(cfg.nombre, tmp_path) as mem:
        for s in (7, 8):
            vivas = mem.candidatas("memoria_con_reflexion", s)
            assert len(vivas) == 2
            assert {f.semilla for f in vivas} == {s}


def test_el_experimento_corre_la_secuencia_de_cada_semilla(tmp_path, monkeypatch):
    import sandbox2v1.runner.episode as ep

    cfg = una_config("sin_memoria", episodios=2, semillas=(0, 1))
    filas = ep.correr_experimento(cfg, raiz=tmp_path, verboso=False)
    assert [(f.semilla, f.indice_en_secuencia) for f in filas] == [(0, 0), (0, 1), (1, 0), (1, 1)]


def test_un_solo_episodio_conserva_el_nombre_corto_de_la_fase_2(tmp_path):
    cfg = una_config("sin_memoria", episodios=1)
    correr_secuencia(cfg, 7, raiz=tmp_path, verboso=False)
    assert ruta_episodio(cfg.nombre, 7, tmp_path).exists()
    assert not ruta_episodio(cfg.nombre, 7, tmp_path, 0).exists()


# --- lo que puede fallar -------------------------------------------------------------


def test_una_reflexion_invalida_no_tumba_la_secuencia(tmp_path):
    cfg = una_config("memoria_con_reflexion", episodios=3)
    filas = correr(cfg, raiz=tmp_path, refl=ReflexionDoble(valida=False))

    assert len(filas) == 3, "los episodios se miden igual"
    with Memoria.de_experimento(cfg.nombre, tmp_path) as mem:
        assert len(mem.episodios("memoria_con_reflexion", 7)) == 3
        assert mem.candidatas("memoria_con_reflexion", 7) == []
    linea = lineas(ruta_episodio(cfg.nombre, 7, tmp_path, 0), "reflexion")[0]
    assert linea["valida"] is False and "no cita" in linea["motivo"]


def test_un_fallo_del_embedding_no_tumba_la_secuencia(tmp_path):
    """Sin vector no hay recuperacion, pero la ficha del episodio se guarda igual."""
    def embeber_roto(modelo, textos, **kw):
        if kw.get("tipo_entrada") == "passage":
            raise RuntimeError("502 del endpoint")
        return EmbebedorDoble()(modelo, textos, **kw)

    cfg = una_config("memoria_con_reflexion", episodios=2)
    filas = correr(cfg, raiz=tmp_path, emb=embeber_roto)
    assert len(filas) == 2
    with Memoria.de_experimento(cfg.nombre, tmp_path) as mem:
        assert len(mem.episodios("memoria_con_reflexion", 7)) == 2
        assert mem.candidatas("memoria_con_reflexion", 7) == []


def test_lo_que_se_guarda_se_embebe_como_passage(tmp_path):
    """Buscar y guardar no son el mismo papel, y el endpoint los distingue."""
    emb = EmbebedorDoble()
    correr(una_config("memoria_con_reflexion", episodios=2), raiz=tmp_path, emb=emb)
    assert "passage" in emb.tipos and "query" in emb.tipos


def test_un_episodio_fallido_no_tumba_los_siguientes(tmp_path, monkeypatch, capsys):
    import sandbox2v1.runner.episode as ep

    real = ep.correr_episodio
    vistas = {"n": 0}

    def falla_en_el_segundo(cfg, semilla, **kw):
        vistas["n"] += 1
        if kw.get("indice") == 1:
            raise TimeoutError("el endpoint no contesto")
        return real(cfg, semilla, **kw)

    monkeypatch.setattr(ep, "correr_episodio", falla_en_el_segundo)
    cfg = una_config("memoria_con_reflexion", episodios=3)
    filas = correr_secuencia(
        cfg, 7, raiz=tmp_path, verboso=True,
        reflexionar_con=ReflexionDoble(), embeber=EmbebedorDoble(),
        reordenar=reordenar_identidad,
    )
    assert [f.indice_en_secuencia for f in filas] == [0, 2]
    assert vistas["n"] == 3
    assert "FALLO" in capsys.readouterr().out
    with Memoria.de_experimento(cfg.nombre, tmp_path) as mem:
        indices = [f["indice_en_secuencia"] for f in mem.episodios("memoria_con_reflexion", 7)]
    assert indices == [0, 2], "el episodio que se corto no deja ficha"


@pytest.mark.parametrize("condicion", ["sin_memoria", "memoria_sin_reflexion", "memoria_con_reflexion"])
def test_las_tres_condiciones_corren_el_mismo_escenario(tmp_path, condicion):
    """La comparacion solo es justa si lo unico que cambia es la condicion."""
    cfg = una_config(condicion, nombre=f"iguales_{condicion}", episodios=1)
    filas = correr(cfg, raiz=tmp_path)
    assert len(filas) == 1
    cabecera = lineas(ruta_episodio(cfg.nombre, 7, tmp_path), "cabecera")[0]
    assert cabecera["escenario"] == "configs/scenarios/red_10_hosts.yaml"
    assert cabecera["agresividad"] == 1
    assert cabecera["condicion"] == condicion
