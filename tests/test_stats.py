"""Pruebas de la comparacion estadistica. Sin endpoint y sin leer runs/."""

from __future__ import annotations

import pytest

from sandbox2v1.eval import stats
from sandbox2v1.eval.metrics import MetricasEpisodio


def fila(semilla: int, indice: int, fp: int, *, condicion: str = "x") -> MetricasEpisodio:
    return MetricasEpisodio(
        semilla=semilla,
        indice_en_secuencia=indice,
        condicion=condicion,
        turnos=10,
        exfiltracion=False,
        defensor_gana=True,
        hosts_comprometidos=0,
        falsos_positivos=fp,
    )


def test_la_media_por_semilla_promedia_los_episodios_de_esa_semilla():
    filas = [fila(1, 0, 10), fila(1, 1, 20), fila(2, 0, 4)]
    assert stats.agregar_por_semilla(filas, "falsos_positivos") == {1: 15.0, 2: 4.0}


def test_desde_descarta_los_primeros_episodios():
    filas = [fila(1, 0, 100), fila(1, 1, 10), fila(1, 2, 20)]
    assert stats.agregar_por_semilla(filas, "falsos_positivos", desde=1) == {1: 15.0}


def test_una_semilla_sin_episodios_despues_del_corte_desaparece():
    filas = [fila(1, 0, 5), fila(2, 0, 5), fila(2, 3, 7)]
    assert stats.agregar_por_semilla(filas, "falsos_positivos", desde=3) == {2: 7.0}


def test_emparejar_descarta_las_semillas_que_no_estan_en_las_dos():
    semillas, difs = stats.emparejar({1: 10.0, 2: 8.0, 9: 1.0}, {1: 4.0, 2: 8.0, 7: 0.0})
    assert semillas == [1, 2]
    assert difs == [6.0, 0.0]


def test_la_p_minima_es_dos_entre_dos_a_la_n():
    # Este es el numero que decide la rejilla antes de gastar tokens.
    assert stats.p_minima_alcanzable(5) == pytest.approx(0.0625)
    assert stats.p_minima_alcanzable(6) == pytest.approx(0.03125)
    assert stats.p_minima_alcanzable(8) == pytest.approx(0.0078125)
    assert stats.p_minima_alcanzable(0) == 1.0


def test_con_cinco_semillas_ninguna_comparacion_puede_ser_significativa():
    # Diferencias todas del mismo signo y enormes: el caso mas favorable que existe.
    difs = [10.0, 11.0, 12.0, 13.0, 14.0]
    assert stats.permutacion_signos(difs) == pytest.approx(0.0625)
    assert stats.permutacion_signos(difs) > 0.05


def test_con_seis_semillas_el_mismo_patron_si_baja_de_cinco_por_ciento():
    difs = [10.0, 11.0, 12.0, 13.0, 14.0, 15.0]
    assert stats.permutacion_signos(difs) == pytest.approx(0.03125)


def test_diferencias_todas_cero_dan_p_uno():
    assert stats.permutacion_signos([0.0, 0.0, 0.0]) == 1.0


def test_diferencias_mezcladas_no_son_significativas():
    difs = [5.0, -4.0, 6.0, -5.0, 4.0, -6.0]
    assert stats.permutacion_signos(difs) > 0.5


def test_sin_semillas_en_comun_la_prueba_se_niega_a_inventar():
    with pytest.raises(ValueError, match="sin diferencias"):
        stats.permutacion_signos([])
    with pytest.raises(ValueError, match="comparten 0 semillas"):
        stats.comparar({"a": [fila(1, 0, 5)], "b": [fila(2, 0, 5)]})


def test_demasiadas_semillas_avisan_en_vez_de_aproximar():
    with pytest.raises(ValueError, match="Monte Carlo"):
        stats.permutacion_signos([1.0] * 23)


def test_comparar_devuelve_una_fila_por_pareja():
    a = [fila(s, 0, 20, condicion="A") for s in (1, 2, 3)]
    b = [fila(s, 0, 10, condicion="B") for s in (1, 2, 3)]
    c = [fila(s, 0, 5, condicion="C") for s in (1, 2, 3)]
    comps = stats.comparar({"A": a, "B": b, "C": c})
    assert [(x.condicion_a, x.condicion_b) for x in comps] == [
        ("A", "B"), ("A", "C"), ("B", "C")
    ]
    assert all(x.n == 3 for x in comps)


def test_la_direccion_de_la_metrica_decide_quien_mejora():
    # falsos_positivos: menos es mejor, asi que C (5) le gana a A (20).
    peor = [fila(s, 0, 20) for s in (1, 2, 3)]
    mejor = [fila(s, 0, 5) for s in (1, 2, 3)]
    comp = stats.comparar({"A": peor, "C": mejor}, "falsos_positivos")[0]
    assert comp.diferencia == pytest.approx(15.0)
    assert comp.mejora == "C"


def test_en_una_metrica_de_mas_es_mejor_el_signo_se_lee_al_reves():
    assert "atacantes_detectados" not in stats.MENOS_ES_MEJOR
    pocos = [fila(s, 0, 0) for s in (1, 2, 3)]
    muchos = [fila(s, 0, 0) for s in (1, 2, 3)]
    for m in muchos:
        object.__setattr__(m, "atacantes_detectados", 2)
    comp = stats.comparar({"A": pocos, "C": muchos}, "atacantes_detectados")[0]
    assert comp.diferencia == pytest.approx(-2.0)
    assert comp.mejora == "C"


def test_concluyente_exige_que_la_rejilla_lo_permitiera():
    # Cinco semillas con el patron mas favorable: p = 0,0625, no concluyente.
    a = [fila(s, 0, 30) for s in range(5)]
    c = [fila(s, 0, 10 + s) for s in range(5)]
    comp = stats.comparar({"A": a, "C": c})[0]
    assert comp.p == pytest.approx(0.0625)
    assert not comp.concluyente
    # Con seis, el mismo patron si concluye.
    a6 = [fila(s, 0, 30) for s in range(6)]
    c6 = [fila(s, 0, 10 + s) for s in range(6)]
    comp6 = stats.comparar({"A": a6, "C": c6})[0]
    assert comp6.p < 0.05 and comp6.concluyente


def test_la_tabla_avisa_cuando_la_rejilla_no_alcanza():
    a = [fila(s, 0, 30) for s in range(5)]
    c = [fila(s, 0, 10) for s in range(5)]
    texto = stats.tabla(stats.comparar({"A": a, "C": c}))
    assert "ATENCION" in texto and "0.0625" in texto
    assert stats.tabla([]) == "sin comparaciones"


def test_la_tabla_dice_cuantos_episodios_se_descartaron():
    a = [fila(s, i, 30) for s in range(6) for i in range(3)]
    c = [fila(s, i, 10) for s in range(6) for i in range(3)]
    texto = stats.tabla(stats.comparar({"A": a, "C": c}, desde=1))
    assert "Episodios 0 a 0 descartados" in texto
    assert "ATENCION" not in texto


# --- la curva y la pendiente --------------------------------------------------------


def test_por_indice_promedia_entre_semillas_no_dentro_de_una():
    # Dos semillas, dos episodios cada una. El punto del episodio 0 es la media de las
    # dos semillas (10 y 20), y su desviacion es la de esas dos y nada mas.
    filas = [fila(1, 0, 10), fila(1, 1, 2), fila(2, 0, 20), fila(2, 1, 4)]
    puntos = stats.por_indice(filas, "falsos_positivos")
    assert puntos[0][0] == 15.0 and puntos[1][0] == 3.0
    assert puntos[0][2] == 2 and puntos[1][2] == 2
    assert puntos[0][1] > puntos[1][1]  # el episodio 0 dispersa mas


def test_una_sola_semilla_no_tiene_desviacion_y_lo_dice_en_la_cuenta():
    puntos = stats.por_indice([fila(1, 0, 10), fila(1, 1, 4)], "falsos_positivos")
    assert puntos[0] == (10.0, 0.0, 1)


def test_la_pendiente_es_por_semilla_y_no_una_recta_sobre_todo_el_monton():
    # Dos semillas que bajan 2 por episodio, pero en niveles muy distintos. Una sola
    # recta sobre los seis puntos juntos mezclaria el nivel con la tendencia; la media
    # de las dos pendientes es exactamente -2.
    filas = [fila(1, i, 30 - 2 * i) for i in range(3)]
    filas += [fila(2, i, 100 - 2 * i) for i in range(3)]
    q = stats.pendiente_de_aprendizaje(filas, "falsos_positivos", condicion="C")
    assert q.pendiente == pytest.approx(-2.0)
    assert q.n == 2 and q.episodios == 3 and q.condicion == "C"


def test_la_pendiente_que_baja_cuenta_como_aprender_solo_si_la_rejilla_alcanza():
    # Seis semillas, todas bajando: p = 2/64 = 0,03125, por debajo de 0,05.
    seis = [fila(s, i, 50 - 3 * i) for s in range(6) for i in range(4)]
    q = stats.pendiente_de_aprendizaje(seis, "falsos_positivos")
    assert q.pendiente == pytest.approx(-3.0) and q.p == pytest.approx(2 / 64)
    assert q.aprende
    # Las mismas pendientes con cinco semillas no pueden ser significativas.
    cinco = [f for f in seis if f.semilla < 5]
    assert not stats.pendiente_de_aprendizaje(cinco, "falsos_positivos").aprende


def test_subir_no_es_aprender_en_una_metrica_donde_menos_es_mejor():
    peor = [fila(s, i, 10 + 3 * i) for s in range(6) for i in range(4)]
    q = stats.pendiente_de_aprendizaje(peor, "falsos_positivos")
    assert q.pendiente > 0 and q.p < 0.05 and not q.aprende


def test_sin_secuencia_no_hay_pendiente_que_medir():
    with pytest.raises(ValueError, match="mas de un episodio"):
        stats.pendiente_de_aprendizaje([fila(1, 0, 5), fila(2, 0, 7)], "falsos_positivos")


def test_con_una_semilla_la_pendiente_se_dibuja_pero_no_se_prueba():
    q = stats.pendiente_de_aprendizaje([fila(1, i, 10 - i) for i in range(5)], "falsos_positivos")
    assert q.n == 1 and q.p == 1.0 and not q.aprende
    assert "no se prueba" in stats.tabla_pendientes([q])
