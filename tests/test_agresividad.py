"""El eje de agresividad y el informe grafico.

Dos cosas que estas pruebas cuidan y que no son obvias:

1. La agresividad toca el escenario (la evasion de cada cabeza de playa), no solo la
   politica. Si el escenario y la politica quedan en niveles distintos, el episodio se
   corre con una dificultad que nadie eligio y la tabla sale mal sin fallar nunca.
2. El informe no dibuja nada que no salga de un episodio corrido. La curva de
   aprendizaje tiene que negarse a dibujar antes que inventar una linea.
"""

from __future__ import annotations

import pytest

from sandbox2v1.agents.baseline_defenders import DefensorPorReglas
from sandbox2v1.agents.scripted_attackers import (
    MAX_NIVEL,
    NIVELES,
    PerfilAtacante,
    aplicar_agresividad,
    cargar_perfil,
    preparar,
)
from sandbox2v1.env.engine import Motor
from sandbox2v1.env.network import cargar_escenario
from sandbox2v1.eval import report
from sandbox2v1.eval.metrics import medir

SEMILLAS = range(40)


@pytest.fixture(scope="module")
def escenario():
    return cargar_escenario()


def corrida(escenario, nivel: int) -> list:
    filas = []
    for s in SEMILLAS:
        esc, atacantes = preparar(escenario, s, agresividad=nivel)
        filas.append(Motor(esc, s, atacantes, DefensorPorReglas(esc)).correr())
    return filas


# --- el eje -------------------------------------------------------------------------


def test_los_niveles_van_de_menos_a_mas(escenario):
    evasiones = [NIVELES[n].factor_evasion for n in range(len(NIVELES))]
    assert evasiones == sorted(evasiones), "los niveles tienen que estar ordenados"
    assert NIVELES[1].factor_evasion == 1.0, "el nivel 1 es la calibracion de la fase 1"


def test_el_nivel_por_defecto_es_el_calibrado():
    for nombre in ("sigiloso", "ruidoso"):
        assert cargar_perfil(nombre).agresividad == 1


def test_subir_el_nivel_sube_la_evasion_sin_tocar_el_escenario_base(escenario):
    antes = {n: a.evasion for n, a in escenario.atacantes.items()}
    duro = aplicar_agresividad(escenario, MAX_NIVEL)
    assert all(duro.atacantes[n].evasion > antes[n] for n in antes)
    # El escenario cargado del YAML lo comparten las pruebas y las condiciones.
    assert {n: a.evasion for n, a in escenario.atacantes.items()} == antes
    assert all(a.evasion <= 1.0 for a in duro.atacantes.values())


def test_el_nivel_normal_devuelve_el_mismo_escenario(escenario):
    assert aplicar_agresividad(escenario, 1) is escenario


def test_preparar_deja_escenario_y_politica_en_el_mismo_nivel(escenario):
    esc, atacantes = preparar(escenario, 0, agresividad=MAX_NIVEL)
    esperado = NIVELES[MAX_NIVEL]
    assert all(a.nivel is esperado for a in atacantes.values())
    assert esc.atacantes["sigiloso"].evasion > escenario.atacantes["sigiloso"].evasion


def test_mas_agresividad_hace_mas_dano(escenario):
    suave, duro = corrida(escenario, 0), corrida(escenario, MAX_NIVEL)
    gana = lambda f: sum(1 for r in f if r.defensor_gana) / len(f)  # noqa: E731
    compr = lambda f: sum(r.hosts_comprometidos for r in f) / len(f)  # noqa: E731
    assert gana(duro) < gana(suave), "el nivel maximo tiene que costarle al defensor"
    assert compr(duro) > compr(suave)


def test_los_niveles_usables_quedan_en_la_banda_de_calibracion(escenario):
    """La banda de PLAN.md es 30-60 %. El nivel 0 queda fuera a proposito y por eso
    se llama 'contenida': esta para ver el suelo, no para correr experimentos."""
    for nivel in (1, 2, MAX_NIVEL):
        filas = corrida(escenario, nivel)
        tasa = sum(1 for r in filas if r.defensor_gana) / len(filas)
        assert 0.25 <= tasa <= 0.65, f"nivel {nivel} fuera de banda: {tasa:.0%}"


def test_el_atacante_abandona_una_vulnerabilidad_que_no_funciona(escenario):
    """Sin esto insistia con la misma candidata hasta el final del episodio."""
    esc, atacantes = preparar(escenario, 3, agresividad=MAX_NIVEL)
    at = atacantes["ruidoso"]
    at._fallos[("srv-web-01", "VULN-WEB-01")] = NIVELES[MAX_NIVEL].reintentos
    obs = type("O", (), {"vulns_vistas": {"srv-web-01": ["VULN-WEB-01", "VULN-WEB-02"]}})()
    assert at._vulns_de(obs, "srv-web-01", "acceso")[0] == "VULN-WEB-02"


def test_un_nivel_inexistente_se_rechaza():
    with pytest.raises(ValueError):
        PerfilAtacante(nombre="x", agresividad=MAX_NIVEL + 1)


# --- el informe ---------------------------------------------------------------------


def test_la_curva_de_aprendizaje_se_niega_a_dibujar_sin_episodios(escenario):
    esc, atacantes = preparar(escenario, 0, agresividad=1)
    resultado = Motor(esc, 0, atacantes, DefensorPorReglas(esc)).correr()
    uno = medir(resultado)
    with pytest.raises(ValueError, match="sin episodios"):
        report.curva_aprendizaje({})
    with pytest.raises(ValueError, match="B_memoria_cruda"):
        report.curva_aprendizaje({"A_sin_memoria": [uno], "B_memoria_cruda": []})
    # Con datos reales si dibuja.
    dos = uno.model_copy(update={"indice_en_secuencia": 1})
    assert "<svg" in report.curva_aprendizaje({"C_reflexion": [uno, dos]})


def test_la_curva_avisa_cuando_una_condicion_tiene_una_sola_semilla(escenario):
    esc, atacantes = preparar(escenario, 0, agresividad=1)
    resultado = Motor(esc, 0, atacantes, DefensorPorReglas(esc)).correr()
    una = [
        medir(resultado).model_copy(update={"indice_en_secuencia": i})
        for i in (0, 1)
    ]
    svg = report.curva_aprendizaje({"C_reflexion": una})
    assert "una sola semilla" in svg
    # Con dos semillas la banda si tiene sentido y el aviso desaparece.
    dos = una + [m.model_copy(update={"semilla": 1}) for m in una]
    assert "una sola semilla" not in report.curva_aprendizaje({"C_reflexion": dos})


def test_el_informe_sale_de_un_episodio_corrido(escenario):
    esc, atacantes = preparar(escenario, 7, agresividad=1)
    episodio = Motor(esc, 7, atacantes, DefensorPorReglas(esc)).correr()
    datos = {
        "semillas": 2,
        "escenario": "red_10_hosts",
        "niveles": [n.model_dump() for n in NIVELES],
        "filas": [
            {"nivel": n, "nombre_nivel": NIVELES[n].nombre, "defensor": "reglas",
             "victorias": 0.5, "turnos": 30.0, "comprometidos": 2.0, "falsos_pos": 0.0,
             "deteccion": 10.0, "detectados": 0.9}
            for n in range(len(NIVELES))
        ],
    }
    html = report.informe(datos, episodio, esc)
    assert html.startswith("<!DOCTYPE html>") and html.count("<svg") == 3
    assert "nan" not in html.lower()
    # Los hosts del episodio aparecen por nombre, no como numeros sueltos.
    for host in episodio.hosts_comprometidos_ids:
        assert host in html
    # Mientras no existan las fases 2 y 3, la seccion A/B/C se declara pendiente.
    assert "Todavia no hay secuencias corridas" in html


def test_el_informe_tolera_un_episodio_sin_detecciones(escenario):
    """Un episodio donde nadie detecto nada no puede romper la linea de tiempo."""
    from sandbox2v1.agents.baseline_defenders import DefensorPasivo

    esc, atacantes = preparar(escenario, 1, agresividad=1)
    episodio = Motor(esc, 1, atacantes, DefensorPasivo()).correr()
    assert all(v is None for v in episodio.turno_deteccion.values())
    assert "<svg" in report.linea_de_tiempo(episodio, esc)
    assert "<svg" in report.mapa_red(episodio, esc)
