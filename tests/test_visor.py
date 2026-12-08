"""Pruebas de la foto por turno y del visor que la dibuja.

Lo que importa aqui no es que el HTML sea bonito, sino que no mienta: que la verdad y la
vista del defensor sigan separadas en el archivo, que las capas se ordenen en el sentido
en que se mueve el atacante, y que un episodio viejo -grabado antes de que existiera la
foto- se degrade con un aviso en vez de inventarse el estado.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from sandbox2v1.agents.baseline_defenders import DefensorPorReglas
from sandbox2v1.agents.scripted_attackers import preparar
from sandbox2v1.env.engine import Motor
from sandbox2v1.env.network import cargar_escenario
from sandbox2v1.eval.replay import construir, disposicion, guion, leer_episodio, visor
from sandbox2v1.runner.episode import ConfigExperimento, correr_experimento, ruta_episodio

RAIZ = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def escenario():
    return cargar_escenario()


@pytest.fixture(scope="module")
def resultado(escenario):
    _, atacantes = preparar(escenario, 7, 1)
    return Motor(escenario, 7, atacantes, DefensorPorReglas(escenario)).correr()


# --- la foto por turno --------------------------------------------------------------


def test_hay_una_foto_por_turno(resultado):
    assert len(resultado.instantaneas) == resultado.turnos
    assert [i["turno"] for i in resultado.instantaneas] == list(range(1, resultado.turnos + 1))


def test_la_foto_separa_la_verdad_de_la_vista_del_defensor(resultado):
    """La frontera de informacion es una propiedad del archivo, no del dibujo."""
    for foto in resultado.instantaneas:
        assert set(foto) == {"turno", "verdad", "defensor"}
        assert set(foto["verdad"]) >= {"comprometidos", "aislados", "exfiltro"}
        assert set(foto["defensor"]) >= {"alertas", "investigaciones", "falsos_positivos"}


def test_la_vista_del_defensor_no_lleva_la_lista_de_comprometidos(resultado):
    """Si esto falla, el visor podria pintar la verdad creyendo que es la observacion."""
    for foto in resultado.instantaneas:
        crudo = json.dumps(foto["defensor"])
        for host in foto["verdad"]["comprometidos"]:
            if host in crudo:
                # Solo puede aparecer si el defensor lo investigo o lo aislo el mismo.
                vistos = {i["host"] for i in foto["defensor"]["investigaciones"]}
                vistos |= set(foto["defensor"]["aislados"])
                vistos |= {a["host"] for a in foto["defensor"]["alertas"]}
                assert host in vistos, f"{host} aparece en la vista sin motivo"


def test_hay_al_menos_un_turno_con_punto_ciego(resultado):
    """El punto ciego es lo que el visor existe para ensenar: debe poder ocurrir."""
    ciegos = [
        i for i in resultado.instantaneas
        if set(i["verdad"]["comprometidos"]) - set(i["defensor"]["aislados"])
    ]
    assert ciegos, "sin punto ciego en ningun turno, la vista no tendria nada que mostrar"


# --- la disposicion en capas ---------------------------------------------------------


def test_las_capas_van_en_el_sentido_del_atacante(escenario):
    """Izquierda = donde entra el atacante; derecha = a donde quiere llegar."""
    red = disposicion(escenario)
    entrada = {escenario.host(a.host).subred for a in escenario.atacantes.values()}
    x_entrada = min(red["nodos"][h.id]["x"] for h in escenario.hosts if h.subred in entrada)
    sensibles = [h for h in escenario.hosts if h.datos_sensibles]
    assert sensibles, "el escenario deberia tener algun host con datos sensibles"
    assert all(red["nodos"][h.id]["x"] > x_entrada for h in sensibles)


def test_todos_los_hosts_tienen_sitio(escenario):
    red = disposicion(escenario)
    assert set(red["nodos"]) == {h.id for h in escenario.hosts}
    assert all(0 < n["x"] < red["ancho"] and 0 < n["y"] < red["alto"] for n in red["nodos"].values())


def test_no_hay_dos_hosts_en_la_misma_coordenada(escenario):
    red = disposicion(escenario)
    puntos = [(n["x"], n["y"]) for n in red["nodos"].values()]
    assert len(set(puntos)) == len(puntos)


# --- el visor ------------------------------------------------------------------------


@pytest.fixture
def jsonl(tmp_path):
    cfg = ConfigExperimento.cargar(RAIZ / "configs/experiments/base_reglas.yaml")
    correr_experimento(cfg, semillas=[7], raiz=tmp_path, verboso=False)
    return ruta_episodio(cfg.nombre, 7, tmp_path)


def test_el_jsonl_lleva_las_lineas_de_estado(jsonl):
    tipos = [json.loads(l)["tipo"] for l in jsonl.read_text(encoding="utf-8").splitlines()]
    assert tipos.count("estado") > 0
    assert tipos[0] == "cabecera" and tipos[-1] == "metricas"


def test_el_visor_se_construye_y_dibuja_todos_los_turnos(jsonl, escenario):
    ep = leer_episodio(jsonl)
    g = guion(ep, escenario)
    assert g["tiene_estado"] is True
    assert len(g["turnos"]) == ep["metricas"]["turnos"]
    html = visor(ep, escenario)
    assert html.startswith("<!DOCTYPE html>") and html.rstrip().endswith("</html>")
    assert "window.__EPISODIO__" in html
    assert '<div class="rp-aviso">' not in html


def test_el_visor_escribe_el_html_junto_al_episodio(jsonl, escenario):
    salida = construir(jsonl)
    assert salida == jsonl.with_suffix(".html") and salida.exists()


def test_un_episodio_sin_fotos_avisa_en_vez_de_inventarselas(jsonl, escenario):
    """Los episodios de la condicion A se grabaron antes de que existiera la foto."""
    viejo = [
        l for l in jsonl.read_text(encoding="utf-8").splitlines()
        if json.loads(l)["tipo"] != "estado"
    ]
    ruta = jsonl.with_name("ep_viejo.jsonl")
    ruta.write_text("\n".join(viejo) + "\n", encoding="utf-8")
    ep = leer_episodio(ruta)
    g = guion(ep, escenario)
    assert g["tiene_estado"] is False
    assert all(t["estado"] is None for t in g["turnos"])
    assert '<div class="rp-aviso">' in visor(ep, escenario)


def test_un_jsonl_sin_cabecera_se_rechaza(tmp_path):
    ruta = tmp_path / "roto.jsonl"
    ruta.write_text('{"tipo":"turno","turno":1}\n', encoding="utf-8")
    with pytest.raises(ValueError):
        leer_episodio(ruta)
