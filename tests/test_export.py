"""El extracto de `runs/` que vive dentro del repositorio.

`runs/` está en `.gitignore` y existe solo en el portátil donde se corrió. Estas pruebas
cuidan dos cosas distintas:

1. que el exportador haga bien su trabajo (columnas fijas, orden estable, `None` como
   vacío, detección del desfase), con directorios de mentira;
2. que **las cifras publicadas en `docs/resultados.md` se puedan rehacer desde el CSV
   commiteado**. Eso convierte la regla de CLAUDE.md —«toda cifra sale de un JSONL en
   runs/»— en algo que el CI comprueba, y no en una promesa: si alguien edita una media en
   la documentación, o si el CSV se queda viejo, esto falla.

Ninguna llama al endpoint ni necesita `runs/`.
"""

from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from sandbox2v1.eval import export
from sandbox2v1.eval.metrics import TOPE_TURNOS

RAIZ = Path(__file__).resolve().parents[1]
CSV = RAIZ / "docs" / "datos" / "episodios.csv"
MANIFIESTO = RAIZ / "docs" / "datos" / "MANIFIESTO.md"


def _filas() -> list[dict]:
    with CSV.open(newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _deteccion_censurada(filas, experimento: str) -> float:
    """La métrica principal del protocolo, calculada solo con el CSV.

    Censurar en el tope es una decisión de análisis que está escrita en
    `docs/protocolo.md`: el CSV guarda el vacío, que significa "nunca se detectó".
    """
    v = [
        TOPE_TURNOS if f["turno_deteccion_sigiloso"] == "" else int(f["turno_deteccion_sigiloso"])
        for f in filas
        if f["experimento"] == experimento
    ]
    assert v, f"no hay episodios de {experimento} en el CSV"
    return sum(v) / len(v)


# --- el extracto commiteado ------------------------------------------------------------


def test_el_csv_esta_commiteado_y_tiene_las_columnas_fijas():
    assert CSV.exists(), "sin el extracto, las cifras de docs/resultados.md no tienen respaldo"
    with CSV.open(newline="", encoding="utf-8") as f:
        cabecera = next(csv.reader(f))
    assert tuple(cabecera) == export.COLUMNAS


def test_el_manifiesto_lleva_el_sha256_de_cada_episodio():
    """Es lo que hace auditable el extracto: de qué archivo salió cada fila."""
    texto = MANIFIESTO.read_text(encoding="utf-8")
    hashes = [l for l in texto.splitlines() if l.startswith("- `ep_")]
    assert len(hashes) == len(_filas()), "un sha256 por episodio, ni más ni menos"
    for linea in hashes:
        assert len(linea.split("`")[3]) == 64, f"sha256 mal formado: {linea}"


def test_cada_fila_es_un_episodio_identificable():
    filas = _filas()
    assert filas
    claves = {(f["experimento"], f["semilla"], f["indice_en_secuencia"]) for f in filas}
    assert len(claves) == len(filas), "hay episodios duplicados en el extracto"
    for f in filas:
        assert f["condicion"], f
        assert int(f["turnos"]) > 0
        assert f["exfiltracion"] in ("True", "False")


def test_las_cifras_de_resultados_se_rehacen_desde_el_csv():
    """El guardia de verdad: la documentación contra los datos.

    Son las tres cifras de la métrica principal que `docs/resultados.md` publica. Si el CSV
    y el documento dejan de coincidir, una de las dos cosas está mal y hay que mirarla.
    """
    filas = _filas()
    assert _deteccion_censurada(filas, "B_memoria_cruda") == pytest.approx(16.63, abs=0.01)
    assert _deteccion_censurada(filas, "C_reflexion") == pytest.approx(12.88, abs=0.01)
    assert _deteccion_censurada(filas, "techo_oraculo") == pytest.approx(3.83, abs=0.01)


def test_la_rejilla_de_la_fase_4_es_la_que_dice_plan_md():
    """6 semillas x 10 episodios en B y C. Si no, la tabla no es la que se publicó."""
    filas = _filas()
    for exp in ("B_memoria_cruda", "C_reflexion"):
        suyas = [f for f in filas if f["experimento"] == exp]
        assert len(suyas) == 60, exp
        assert sorted({int(f["semilla"]) for f in suyas}) == [0, 1, 2, 3, 4, 5]
        assert sorted({int(f["indice_en_secuencia"]) for f in suyas}) == list(range(10))


def test_la_linea_base_por_reglas_no_gasto_un_token():
    """Si aparecen tokens ahí, alguien cambió el defensor de la línea base."""
    filas = _filas()
    base = [f for f in filas if f["experimento"] == "base_reglas"]
    assert base
    assert all(int(f["tokens_entrada"]) == 0 and int(f["tokens_salida"]) == 0 for f in base)


# --- el exportador, con directorios de mentira -----------------------------------------


def _escribir_episodio(carpeta: Path, nombre: str, metricas: dict) -> None:
    carpeta.mkdir(parents=True, exist_ok=True)
    lineas = [
        {"tipo": "cabecera", "semilla": metricas["semilla"]},
        {"tipo": "metricas", **metricas},
    ]
    (carpeta / nombre).write_text(
        "\n".join(json.dumps(l, ensure_ascii=False) for l in lineas) + "\n",
        encoding="utf-8",
    )


def _metricas(semilla: int, indice: int, *, sigiloso: int | None = 7) -> dict:
    return {
        "semilla": semilla,
        "indice_en_secuencia": indice,
        "condicion": "sin_memoria",
        "defensor": "defensor_llm",
        "modelo": "modelo/de-prueba",
        "version_prompt": "defensor_v2",
        "agresividad": 1,
        "turnos": 20,
        "exfiltracion": False,
        "defensor_gana": True,
        "hosts_comprometidos": 1,
        "falsos_positivos": 2,
        "turno_deteccion": {"sigiloso": sigiloso, "ruidoso": 4},
        "atacantes_detectados": 2,
        "turno_primera_confirmacion": 3,
        "demora_confirmar_a_contener": 1,
        "acciones_defensor": 20,
        "acciones_invalidas": 0,
        "errores_de_formato": 0,
        "reparto_acciones": {"aislar_host": 3},
        "alertas_totales": 30,
        "alertas_falsas": 10,
        "tokens_entrada": 1000,
        "tokens_salida": 100,
        "latencia_s": 1.5,
        "desde_cache": False,
    }


@pytest.fixture()
def falso(tmp_path, monkeypatch):
    """Un `runs/` y un `docs/datos/` de mentira, para no tocar los de verdad."""
    runs = tmp_path / "runs"
    datos = tmp_path / "docs" / "datos"
    monkeypatch.setattr(export, "DIR_RUNS", runs)
    monkeypatch.setattr(export, "DIR_DATOS", datos)
    monkeypatch.setattr(export, "CSV", datos / "episodios.csv")
    monkeypatch.setattr(export, "MANIFIESTO", datos / "MANIFIESTO.md")
    # `cargar_metricas` lee del `runs/` de verdad si no se le dice otra cosa.
    import sandbox2v1.runner.episode as ep
    real = ep.cargar_metricas
    monkeypatch.setattr(export, "cargar_metricas", lambda n: real(n, runs))
    return runs, datos


def test_nunca_es_vacio_y_no_la_palabra_none(falso):
    """En el CSV, vacío significa «nunca se detectó». `None` ahí sería ilegible."""
    runs, datos = falso
    _escribir_episodio(runs / "x", "ep_0000.jsonl", _metricas(0, 0, sigiloso=None))
    export.exportar()
    fila = next(iter(csv.DictReader((datos / "episodios.csv").open(encoding="utf-8"))))
    assert fila["turno_deteccion_sigiloso"] == ""
    assert fila["turno_deteccion_ruidoso"] == "4"
    assert "None" not in (datos / "episodios.csv").read_text(encoding="utf-8")


def test_el_orden_no_depende_del_sistema_de_archivos(falso):
    """Si el orden bailara, cada export dejaría un diff falso en git."""
    runs, datos = falso
    for s in (3, 1, 2):
        for i in (1, 0):
            _escribir_episodio(runs / "x", f"ep_{s:04d}_{i:02d}.jsonl", _metricas(s, i))
    export.exportar()
    filas = list(csv.DictReader((datos / "episodios.csv").open(encoding="utf-8")))
    assert [(f["semilla"], f["indice_en_secuencia"]) for f in filas] == [
        ("1", "0"), ("1", "1"), ("2", "0"), ("2", "1"), ("3", "0"), ("3", "1")
    ]
    primero = (datos / "episodios.csv").read_text(encoding="utf-8")
    export.exportar()
    assert (datos / "episodios.csv").read_text(encoding="utf-8") == primero


def test_verificar_avisa_cuando_el_extracto_se_queda_viejo(falso):
    """Es el guardia contra el fallo silencioso: correr y olvidarse de exportar."""
    runs, datos = falso
    _escribir_episodio(runs / "x", "ep_0000.jsonl", _metricas(0, 0))
    export.exportar()
    assert export.verificar() == []

    _escribir_episodio(runs / "x", "ep_0001.jsonl", _metricas(1, 0))
    problemas = export.verificar()
    assert problemas and "no coincide con runs/" in problemas[0]

    export.exportar()
    assert export.verificar() == []


def test_sin_csv_verificar_pide_exportar(falso):
    runs, _ = falso
    _escribir_episodio(runs / "x", "ep_0000.jsonl", _metricas(0, 0))
    problemas = export.verificar()
    assert problemas and "hay que exportar" in problemas[0]


def test_un_experimento_sin_episodios_no_sale_en_el_extracto(falso):
    runs, datos = falso
    (runs / "vacio").mkdir(parents=True)
    _escribir_episodio(runs / "x", "ep_0000.jsonl", _metricas(0, 0))
    export.exportar()
    assert export.experimentos() == ["x"]
    texto = (datos / "MANIFIESTO.md").read_text(encoding="utf-8")
    assert "vacio" not in texto


# --- el camino de vuelta: del CSV a las metricas -------------------------------------


def test_el_csv_rehace_las_mismas_metricas_que_los_jsonl():
    """Quien clona el repositorio no tiene `runs/`: el CSV tiene que bastar.

    No basta con que el CSV se pueda leer; tiene que dar **el mismo resumen**. Si alguna vez
    divergen, `--tabla --desde-csv` estaria publicando cifras que no son las del estudio.
    """
    from sandbox2v1.eval.export import metricas_de_csv
    from sandbox2v1.eval.metrics import resumen
    from sandbox2v1.runner.episode import cargar_metricas

    if not export.DIR_RUNS.exists():
        pytest.skip("sin runs/ no hay contra que comparar; el CI corre esta mitad en el otro test")

    for nombre in export.experimentos():
        de_jsonl = cargar_metricas(nombre)
        if not de_jsonl:
            continue
        assert resumen(de_jsonl) == resumen(metricas_de_csv(nombre)), \
            f"{nombre}: el CSV y los JSONL no dan el mismo resumen"


def test_las_cifras_publicadas_salen_del_csv_por_el_camino_del_runner():
    """La misma comprobacion que `test_las_cifras_de_resultados_se_rehacen_desde_el_csv`,
    pero por el camino que usa de verdad `--tabla --desde-csv`, que es el que ve quien clona.
    """
    from sandbox2v1.eval.export import metricas_de_csv
    from sandbox2v1.eval.metrics import resumen

    r = {n: resumen(metricas_de_csv(n)) for n in ("B_memoria_cruda", "C_reflexion", "techo_oraculo")}
    assert r["B_memoria_cruda"]["principal"]["media"] == pytest.approx(16.63, abs=0.01)
    assert r["C_reflexion"]["principal"]["media"] == pytest.approx(12.88, abs=0.01)
    assert r["techo_oraculo"]["principal"]["media"] == pytest.approx(3.83, abs=0.01)


def test_una_celda_vacia_es_nunca_y_no_el_turno_cero():
    """El bug que arruinaria la metrica principal: censurar un `None` en 0 en vez de en 40."""
    from sandbox2v1.eval.export import _desde_csv

    m = _desde_csv({
        "semilla": "3", "turnos": "40", "exfiltracion": "False", "defensor_gana": "True",
        "turno_deteccion_sigiloso": "", "turno_deteccion_ruidoso": "7",
        "turno_primera_confirmacion": "", "latencia_s": "1.5", "desde_cache": "False",
    })
    assert m.turno_deteccion == {"sigiloso": None, "ruidoso": 7}
    assert m.turno_primera_confirmacion is None
    assert m.deteccion_sigiloso_censurada == 40, "nunca detectado se censura en el tope"


# --- la fase 4b: la condicion C2 ------------------------------------------------------


#: Las unicas dos semillas de C2 cuyo episodio 0 produjo un patron que paso la vara de
#: `memory/schema_v2.py`. En las otras diez el episodio 1 arranco con la memoria vacia.
SEMILLAS_CON_LECCION = (8, 9)

#: Columnas que describen lo que paso en el episodio. Si dos episodios coinciden en todas,
#: son la misma traza: el prompt era identico y la cache por hash lo devolvio entero.
_COLUMNAS_DEL_EPISODIO = (
    "turnos",
    "exfiltracion",
    "defensor_gana",
    "hosts_comprometidos",
    "falsos_positivos",
    "turno_deteccion_sigiloso",
    "turno_deteccion_ruidoso",
    "acciones_defensor",
    "alertas_totales",
    "tokens_entrada",
    "tokens_salida",
)


def _c2_por_semilla(filas) -> dict[int, dict[int, dict]]:
    salida: dict[int, dict[int, dict]] = {}
    for f in filas:
        if f["experimento"] == "C2_patron":
            salida.setdefault(int(f["semilla"]), {})[int(f["indice_en_secuencia"])] = f
    return salida


def test_la_rejilla_de_la_fase_4b_es_12_semillas_por_2_episodios():
    """12 x 2, que es lo que baja el p minimo alcanzable de 0,031 a 0,0005."""
    suyas = _c2_por_semilla(_filas())
    assert sorted(suyas) == list(range(12))
    assert all(sorted(eps) == [0, 1] for eps in suyas.values())


def test_las_cifras_de_la_fase_4b_se_rehacen_desde_el_csv():
    """Las dos medias que publica la seccion 10 de `docs/resultados.md`.

    El episodio 1 detecta **mas tarde** que el 0, no antes: es el resultado nulo (y de
    signo contrario al esperado) de la condicion C2.
    """
    filas = _filas()
    por_ep = {
        i: [f for f in filas if f["experimento"] == "C2_patron" and int(f["indice_en_secuencia"]) == i]
        for i in (0, 1)
    }

    def media(suyas):
        v = [
            TOPE_TURNOS if f["turno_deteccion_sigiloso"] == "" else int(f["turno_deteccion_sigiloso"])
            for f in suyas
        ]
        return sum(v) / len(v)

    assert media(por_ep[0]) == pytest.approx(7.92, abs=0.01)
    assert media(por_ep[1]) == pytest.approx(10.67, abs=0.01)


def test_las_diez_semillas_sin_leccion_repitieron_el_episodio_entero():
    """El corazon del hallazgo de la fase 4b, comprobable solo con el CSV.

    Sin leccion que inyectar, el prompt del episodio 1 es identico al del 0 y la cache por
    hash le devuelve la traza entera: misma deteccion, mismos hosts, **mismos tokens**. Si
    esta prueba empieza a fallar es porque el modelo empezo a pasar la vara, y entonces las
    cifras de la seccion 10 ya no describen la corrida.
    """
    suyas = _c2_por_semilla(_filas())
    repetidas = []
    for semilla, eps in suyas.items():
        iguales = all(eps[0][c] == eps[1][c] for c in _COLUMNAS_DEL_EPISODIO)
        if iguales:
            repetidas.append(semilla)
        else:
            assert semilla in SEMILLAS_CON_LECCION, (
                f"la semilla {semilla} diverge entre sus dos episodios, pero su episodio 0 "
                "no dejo leccion valida"
            )
    assert sorted(repetidas) == [s for s in range(12) if s not in SEMILLAS_CON_LECCION]


def test_las_dos_lecciones_validas_de_c2_empeoraron_el_episodio_siguiente():
    """Las dos semillas que si aprendieron algo detectaron mas tarde y perdieron mas hosts.

    Dos casos no son una tendencia; la prueba esta aqui para que la afirmacion de la
    seccion 10 no se quede sin respaldo en los datos.
    """
    suyas = _c2_por_semilla(_filas())
    for semilla in SEMILLAS_CON_LECCION:
        eps = suyas[semilla]
        det = {
            i: TOPE_TURNOS
            if eps[i]["turno_deteccion_sigiloso"] == ""
            else int(eps[i]["turno_deteccion_sigiloso"])
            for i in (0, 1)
        }
        assert det[1] > det[0], f"semilla {semilla}: la deteccion no empeoro"
        assert int(eps[1]["hosts_comprometidos"]) > int(eps[0]["hosts_comprometidos"]), (
            f"semilla {semilla}: los hosts comprometidos no empeoraron"
        )


def test_el_episodio_0_de_c2_es_a_en_las_doce_semillas():
    """La coherencia que sostiene el nulo de la fase 4b.

    Con la memoria vacia, el prompt del episodio 0 de C2 es el de A y la cache por hash lo
    sirve entero, asi que los dos episodios tienen que ser la misma traza. Que se cumpla en
    las 12 semillas es lo que descarta que el nulo venga de un fallo de montaje; si esta
    prueba falla, C2 dejo de arrancar desde la misma foto sin memoria y la comparacion con
    A ya no es la que publica `docs/resultados.md`.
    """
    filas = _filas()
    a = {int(f["semilla"]): f for f in filas if f["experimento"] == "A_sin_memoria"}
    c2 = {
        int(f["semilla"]): f
        for f in filas
        if f["experimento"] == "C2_patron" and int(f["indice_en_secuencia"]) == 0
    }
    assert sorted(c2) == list(range(12))
    for semilla, fila in c2.items():
        assert semilla in a, f"A no tiene la semilla {semilla}"
        distintas = {c: (a[semilla][c], fila[c]) for c in _COLUMNAS_DEL_EPISODIO if a[semilla][c] != fila[c]}
        assert not distintas, f"semilla {semilla}: C2 ep0 no coincide con A en {distintas}"
