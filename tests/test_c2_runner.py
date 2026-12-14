"""El bucle completo de C2, con dobles y sin una sola llamada al endpoint.

`test_schema_v2.py`, `test_reflexion_v2.py` y `test_store_v2.py` prueban cada pieza por
separado. Aqui se prueba lo unico que ninguna de las tres puede ver: que el runner las
enchufa. Son cuatro cosas que, si se desconectan, no dan error —la corrida termina, el
JSONL se escribe, la tabla sale— y el experimento mide otra cosa sin avisar:

1. que la condicion abre `MemoriaV2` y no `Memoria` (sin la tabla `lecciones` el guardado
   se caeria, pero sin la tabla `creditos` el credito por ejes desapareceria en silencio);
2. que la leccion que se guarda es la que paso la medicion, y que el JSONL se queda con la
   medicion **tambien cuando se rechaza**, que es la cuenta de la fase 4b;
3. que lo que entra al prompt del episodio siguiente es la señal y no la orden
   (`accion_sugerida` se guarda pero no se recupera: en la fase 4 el defensor obedecia);
4. que el credito se escribe en los cuatro ejes contra el episodio 0 de la propia semilla.

El defensor es el de reglas: el bucle de memoria no depende de que el defensor sea un LLM,
y asi esto corre en segundos y sin `NVIDIA_API_KEY`.
"""

from __future__ import annotations

import json
import sqlite3

import pytest

from sandbox2v1.memory.patron import Discriminacion, Eslabon, Patron
from sandbox2v1.memory.reflect_v2 import ResultadoLeccion
from sandbox2v1.memory.schema_v2 import EJES_CREDITO, Leccion
from sandbox2v1.memory.store_v2 import MemoriaV2
from sandbox2v1.runner.episode import (
    CONDICION_PATRON,
    ConfigDefensor,
    ConfigExperimento,
    correr_secuencia,
    ruta_episodio,
)

DIM = 64
SEMILLA = 7


def una_config(*, nombre: str = "prueba_c2", episodios: int = 2) -> ConfigExperimento:
    return ConfigExperimento(
        nombre=nombre,
        condicion=CONDICION_PATRON,
        escenario="configs/scenarios/red_10_hosts.yaml",
        agresividad=1,
        semillas=[SEMILLA],
        defensor=ConfigDefensor(tipo="reglas"),
        episodios_por_secuencia=episodios,
    )


def una_leccion(n: int = 0) -> Leccion:
    """Una leccion valida y distinta por episodio, con su patron de dos eslabones."""
    tipos = ["ALERTA_ESCANEO_RED", "ALERTA_LOGIN_FALLIDO", "ALERTA_PRIVILEGIO_INUSUAL"]
    return Leccion(
        perfil_atacante_estimado="sigiloso",
        patron=Patron(
            eslabones=(
                Eslabon(tipo=tipos[n % 3]),
                Eslabon(tipo="ALERTA_PRIVILEGIO_INUSUAL"),
            ),
            mismo_host=True,
            separacion_max=4,
        ),
        por_que_distingue=f"Senal {n}: la escalada sigue al sondeo en la misma maquina.",
        no_deja_de_vigilar="Los picos de trafico, que delatan al ruidoso.",
        accion_sugerida="aislar_host",
        confianza=0.6,
    )


def una_discriminacion() -> Discriminacion:
    """Una medicion que pasa la vara. El runner no la vuelve a juzgar; solo la guarda."""
    return Discriminacion(
        perfil="sigiloso", aciertos=2, fallos=0, perdidos=1,
        primer_disparo=4, turno_deteccion_real=9,
        hosts_con_alerta=8, hosts_del_perfil=3,
        hosts_acertados=["pc-01", "pc-02"], hosts_fallados=[],
    )


class DestilarDoble:
    """Devuelve una leccion distinta por episodio, o ninguna si `valida=False`."""

    def __init__(self, *, valida: bool = True) -> None:
        self.valida = valida
        self.llamadas: list[dict] = []

    def __call__(self, resultado, metricas=None, **kw):
        self.llamadas.append({"indice": kw.get("indice"), "semilla": kw.get("semilla")})
        n = len(self.llamadas) - 1
        if not self.valida:
            d = Discriminacion(
                perfil="sigiloso", aciertos=1, fallos=4, perdidos=2,
                primer_disparo=3, turno_deteccion_real=9,
                hosts_con_alerta=8, hosts_del_perfil=3,
                hosts_acertados=["pc-01"], hosts_fallados=["pc-03", "pc-04", "pc-05", "pc-06"],
            )
            return ResultadoLeccion(
                leccion=None, informe="informe", discriminacion=d, intentos=2,
                motivo="acierta 1 y falla 4", tipos_del_episodio=["ALERTA_ESCANEO_RED"],
                modelo="doble",
            )
        return ResultadoLeccion(
            leccion=una_leccion(n), informe="informe", discriminacion=una_discriminacion(),
            intentos=1, tipos_del_episodio=["ALERTA_ESCANEO_RED", "ALERTA_PRIVILEGIO_INUSUAL"],
            tokens_entrada=100, tokens_salida=40, modelo="doble",
        )


class EmbebedorDoble:
    """Un vector ortogonal por texto distinto, para que nada se fusione por artefacto."""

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
    raise AssertionError("esta pieza no deberia llamarse en C2")


def lineas(ruta, tipo):
    return [
        d for d in (json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines() if l.strip())
        if d.get("tipo") == tipo
    ]


def correr(cfg, *, raiz, dest=None, emb=None, **kw):
    return correr_secuencia(
        cfg, SEMILLA, raiz=raiz, verboso=False,
        destilar_con=dest or DestilarDoble(),
        # C2 no pasa por `reflexionar`: si lo hiciera, la condicion estaria escribiendo
        # reflexiones v1 en una memoria que no las sabe recuperar.
        reflexionar_con=explotar,
        embeber=emb or EmbebedorDoble(),
        reordenar=reordenar_identidad,
        **kw,
    )


# --- el enchufe ----------------------------------------------------------------------


def test_la_condicion_abre_memoria_v2_con_sus_dos_tablas(tmp_path):
    """Con `Memoria` a secas no habria ni `lecciones` ni `creditos`."""
    cfg = una_config()
    correr(cfg, raiz=tmp_path)

    ruta = tmp_path / cfg.nombre / "memoria.sqlite"
    assert ruta.exists()
    with sqlite3.connect(ruta) as con:
        tablas = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"lecciones", "creditos", "episodios", "recuperaciones"} <= tablas
    # Y la tabla de la v1 sigue ahi y vacia: C2 no escribe reflexiones.
    with sqlite3.connect(ruta) as con:
        assert con.execute("SELECT count(*) FROM reflexiones").fetchone()[0] == 0


def test_dos_episodios_dejan_dos_lecciones_y_una_llamada_cada_uno(tmp_path):
    cfg = una_config(episodios=2)
    dest = DestilarDoble()
    filas = correr(cfg, raiz=tmp_path, dest=dest)

    assert len(filas) == 2
    assert [ll["indice"] for ll in dest.llamadas] == [0, 1]
    assert {ll["semilla"] for ll in dest.llamadas} == {SEMILLA}

    with MemoriaV2.de_experimento(cfg.nombre, tmp_path) as mem:
        vivas = mem.lecciones(CONDICION_PATRON, SEMILLA)
        assert len(vivas) == 2
        assert all(f.leccion is not None for f in vivas)
        # `discriminacion` vuelve como dict (se guarda en JSON): lo que importa aqui es
        # que la medicion viaja con la leccion hasta la base y no se pierde al guardarla.
        assert {f.discriminacion["aciertos"] for f in vivas} == {2}
        assert {f.discriminacion["precision"] for f in vivas} == {1.0}


def test_el_jsonl_guarda_la_medicion_aunque_la_leccion_se_caiga(tmp_path):
    """La cuenta de por que se cayeron las lecciones se hace sobre esta linea."""
    cfg = una_config(episodios=2)
    correr(cfg, raiz=tmp_path, dest=DestilarDoble(valida=False))

    ruta = ruta_episodio(cfg.nombre, SEMILLA, tmp_path, 0)
    ll = lineas(ruta, "leccion")
    assert len(ll) == 1
    assert ll[0]["valida"] is False
    assert ll[0]["motivo"] == "acierta 1 y falla 4"
    assert ll[0]["leccion"] is None
    assert ll[0]["discriminacion"]["fallos"] == 4, \
        "sin esto no se puede contar por que la vara rechazo el patron"

    with MemoriaV2.de_experimento(cfg.nombre, tmp_path) as mem:
        assert mem.lecciones(CONDICION_PATRON, SEMILLA) == []
        assert len(mem.episodios(CONDICION_PATRON, SEMILLA)) == 2, \
            "la ficha del episodio se guarda igual: la metrica no depende de la leccion"


def test_sin_leccion_valida_la_semilla_llega_al_episodio_1_como_la_condicion_a(tmp_path):
    """El riesgo que PLAN.md pre-registra, comprobado: C2 degenera en A, no se rompe."""
    cfg = una_config(episodios=2)
    filas = correr(cfg, raiz=tmp_path, dest=DestilarDoble(valida=False))

    assert len(filas) == 2
    cabecera = lineas(ruta_episodio(cfg.nombre, SEMILLA, tmp_path, 1), "cabecera")[0]
    assert cabecera["caracteres_memoria"] == 0


# --- lo que entra al prompt ------------------------------------------------------------


def test_el_episodio_1_lee_la_leccion_del_0_y_no_su_accion(tmp_path):
    """El cambio de mecanismo de la fase 4b: se recupera la señal, no la orden.

    En la fase 4, 31 de 32 lecciones mandaban aislar y el defensor obedecia; por eso
    `accion_sugerida` se guarda —para poder analizarla— pero no entra al bloque.
    """
    cfg = una_config(episodios=2)
    correr(cfg, raiz=tmp_path)

    cab0 = lineas(ruta_episodio(cfg.nombre, SEMILLA, tmp_path, 0), "cabecera")[0]
    cab1 = lineas(ruta_episodio(cfg.nombre, SEMILLA, tmp_path, 1), "cabecera")[0]
    assert cab0["caracteres_memoria"] == 0, "el primer episodio se juega sin memoria"
    assert cab1["caracteres_memoria"] > 0

    recs = lineas(ruta_episodio(cfg.nombre, SEMILLA, tmp_path, 1), "recuperacion")
    assert recs, "el episodio tiene que registrar que leccion estaba delante"
    texto = "\n".join(r.get("bloque", "") or "" for r in recs)
    with MemoriaV2.de_experimento(cfg.nombre, tmp_path) as mem:
        fila = mem.lecciones(CONDICION_PATRON, SEMILLA)[0]
        bloque = fila.leccion.como_bloque()
    assert "Sin dejar de vigilar" in bloque
    assert "aislar_host" not in bloque, "la orden no se recupera"
    assert fila.leccion.accion_sugerida == "aislar_host", "pero si se guarda"
    assert texto == "" or "aislar_host" not in texto


def test_el_episodio_1_registra_la_recuperacion_contra_su_propia_ficha(tmp_path):
    """Sin esto el credito por ejes no tendria a quien repartirse."""
    cfg = una_config(episodios=2)
    correr(cfg, raiz=tmp_path)

    with MemoriaV2.de_experimento(cfg.nombre, tmp_path) as mem:
        fichas = {f["indice_en_secuencia"]: f["id"] for f in mem.episodios(CONDICION_PATRON, SEMILLA)}
        assert len(mem.recuperadas_en(fichas[0])) == 0
        assert len(mem.recuperadas_en(fichas[1])) > 0


# --- el credito ------------------------------------------------------------------------


def test_el_credito_se_escribe_en_los_cuatro_ejes(tmp_path):
    """Un solo eje le habria dado la nota maxima a la leccion del oraculo."""
    cfg = una_config(episodios=2)
    correr(cfg, raiz=tmp_path)

    ruta = tmp_path / cfg.nombre / "memoria.sqlite"
    with sqlite3.connect(ruta) as con:
        ejes = {r[0] for r in con.execute("SELECT DISTINCT eje FROM creditos")}
        filas = con.execute("SELECT eje, signo FROM creditos").fetchall()
    assert ejes == set(EJES_CREDITO), ejes
    assert all(s in (-1, 0, 1) for _, s in filas)


def test_el_episodio_0_no_reparte_credito(tmp_path):
    """Es la referencia, no un juicio: no tiene ninguna leccion delante que premiar."""
    cfg = una_config(episodios=2)
    correr(cfg, raiz=tmp_path)

    with MemoriaV2.de_experimento(cfg.nombre, tmp_path) as mem:
        fichas = {f["indice_en_secuencia"]: f["id"] for f in mem.episodios(CONDICION_PATRON, SEMILLA)}
    ruta = tmp_path / cfg.nombre / "memoria.sqlite"
    with sqlite3.connect(ruta) as con:
        ids = {r[0] for r in con.execute("SELECT DISTINCT episodio_id FROM creditos")}
    assert fichas[0] not in ids
    assert fichas[1] in ids


def test_una_semilla_no_ve_la_memoria_de_otra(tmp_path):
    """La regla de CLAUDE.md, tambien en C2: la memoria no cruza semillas."""
    cfg = una_config(episodios=2)
    correr(cfg, raiz=tmp_path)
    correr_secuencia(
        cfg, SEMILLA + 1, raiz=tmp_path, verboso=False,
        destilar_con=DestilarDoble(), reflexionar_con=explotar,
        embeber=EmbebedorDoble(), reordenar=reordenar_identidad,
    )

    with MemoriaV2.de_experimento(cfg.nombre, tmp_path) as mem:
        for s in (SEMILLA, SEMILLA + 1):
            filas = mem.lecciones(CONDICION_PATRON, s)
            assert filas and {f.semilla for f in filas} == {s}


@pytest.mark.parametrize("episodios", [1, 2, 3])
def test_el_numero_de_episodios_manda_sobre_todo_lo_demas(tmp_path, episodios):
    """La rejilla de la fase 4b son 2; que el bucle no dependa de ese numero."""
    cfg = una_config(episodios=episodios)
    dest = DestilarDoble()
    filas = correr(cfg, raiz=tmp_path, dest=dest)
    assert len(filas) == episodios
    assert len(dest.llamadas) == episodios


def test_si_el_embedding_falla_la_leccion_se_pierde_y_el_aviso_sale_igual(tmp_path, capsys):
    """El modo de fallo silencioso que encontro `docs/prevuelo_c2.py`.

    Sin vector no hay nada que guardar, asi que la leccion se cae entera aunque sea valida:
    el JSONL la deja escrita como `valida: true` y la base se queda sin ella. El aviso tiene
    que salir **aunque `verboso` sea falso**, que es como corre una secuencia larga; si no,
    el unico rastro seria un `recuperacion` con `candidatas: 0` en el episodio siguiente.
    """
    def embeber_roto(*a, **k):
        raise RuntimeError("502 del proveedor")

    cfg = una_config(episodios=2)
    correr(cfg, raiz=tmp_path, emb=embeber_roto)

    ll = lineas(ruta_episodio(cfg.nombre, SEMILLA, tmp_path, 0), "leccion")
    assert ll[0]["valida"] is True, "la leccion si era valida: el problema es el embedding"
    with MemoriaV2.de_experimento(cfg.nombre, tmp_path) as mem:
        assert mem.lecciones(CONDICION_PATRON, SEMILLA) == [], "sin vector no se guarda"

    aviso = capsys.readouterr().err
    assert "AVISO" in aviso and "la leccion se pierde" in aviso
    assert "502 del proveedor" in aviso, "el motivo tiene que viajar en el aviso"
