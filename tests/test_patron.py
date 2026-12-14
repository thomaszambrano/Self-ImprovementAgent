"""Pruebas del lenguaje de patrones y de la prueba de discriminacion (fase 4b).

Ninguna llama al endpoint ni al motor: las alertas se escriben a mano, porque lo que hay
que comprobar no es que el simulador las genere bien, sino que un patron que se dispara
sobre todo **no entre en la memoria**. Ese es el fallo medido de la fase 4: en 59 de 60
episodios aparecen los seis tipos de alerta, asi que una regla "si ALERTA_X entonces
aislar" tiene antecedente siempre verdadero.
"""

from __future__ import annotations

import pytest

from sandbox2v1.memory.patron import (
    CUALQUIERA,
    MAX_ESLABONES,
    Discriminacion,
    ErrorDePatron,
    Eslabon,
    Patron,
    disparos,
    evaluar,
)

ESCANEO = "ALERTA_ESCANEO_RED"
PRIVILEGIO = "ALERTA_PRIVILEGIO_INUSUAL"
EXPLOTACION = "ALERTA_EXPLOTACION_SERVICIO"
LOGIN = "ALERTA_LOGIN_FALLIDO"


def al(turno: int, tipo: str, host: str, subred: str = "usuarios", sev: str = "media") -> dict:
    return {"turno": turno, "tipo": tipo, "host": host, "subred": subred, "severidad": sev}


# --- el lenguaje ---------------------------------------------------------------------


def test_un_eslabon_con_tipo_inventado_no_se_construye():
    with pytest.raises(ErrorDePatron, match="no existe"):
        Eslabon(tipo="ALERTA_QUE_NO_EXISTE")


def test_cadena_vacia_o_demasiado_larga_no_se_construye():
    with pytest.raises(ErrorDePatron, match="eslabones"):
        Patron(eslabones=())
    larga = tuple(Eslabon(tipo=ESCANEO) for _ in range(MAX_ESLABONES + 1))
    with pytest.raises(ErrorDePatron, match="eslabones"):
        Patron(eslabones=larga)


def test_ventana_fuera_de_rango_o_imposible_no_se_construye():
    with pytest.raises(ErrorDePatron, match="separacion_max"):
        Patron(eslabones=(Eslabon(tipo=ESCANEO),), separacion_max=-1)
    with pytest.raises(ErrorDePatron, match="no puede cumplirse"):
        Patron(eslabones=(Eslabon(tipo=ESCANEO), Eslabon(tipo=LOGIN)), separacion_max=0)


def test_ida_y_vuelta_por_json():
    p = Patron(
        eslabones=(Eslabon(tipo=PRIVILEGIO, subred="usuarios"), Eslabon(tipo=ESCANEO)),
        mismo_host=False,
        separacion_max=4,
    )
    assert Patron.de_json(p.a_json()) == p


def test_de_json_normaliza_el_tipo_a_mayusculas():
    p = Patron.de_json({"eslabones": [{"tipo": "alerta_escaneo_red"}]})
    assert p.eslabones[0].tipo == ESCANEO


# --- cuando dispara ------------------------------------------------------------------


def test_un_solo_eslabon_dispara_en_cada_host_que_tuvo_esa_alerta():
    alertas = [al(1, ESCANEO, "pc-01"), al(3, ESCANEO, "pc-02"), al(4, LOGIN, "pc-03")]
    ds = disparos(Patron(eslabones=(Eslabon(tipo=ESCANEO),)), alertas)
    assert [(d.host, d.turno) for d in ds] == [("pc-01", 1), ("pc-02", 3)]


def test_la_subred_del_eslabon_acota_donde_dispara():
    alertas = [al(1, ESCANEO, "pc-01", "usuarios"), al(2, ESCANEO, "srv-db-01", "servidores")]
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred="servidores"),))
    assert [d.host for d in disparos(p, alertas)] == ["srv-db-01"]


def test_la_cadena_exige_el_mismo_host_y_el_orden():
    alertas = [
        al(1, PRIVILEGIO, "pc-03"),
        al(2, ESCANEO, "pc-03"),
        al(5, ESCANEO, "pc-01"),   # pc-01 tiene el segundo eslabon pero no el primero
    ]
    p = Patron(eslabones=(Eslabon(tipo=PRIVILEGIO), Eslabon(tipo=ESCANEO)), separacion_max=6)
    assert [(d.host, d.turno) for d in disparos(p, alertas)] == [("pc-03", 2)]
    # El orden importa: la cadena inversa no se cumple en ningun host.
    invertido = Patron(
        eslabones=(Eslabon(tipo=EXPLOTACION), Eslabon(tipo=PRIVILEGIO)), separacion_max=6
    )
    assert disparos(invertido, alertas) == []


def test_la_ventana_de_turnos_corta_la_cadena():
    alertas = [al(1, PRIVILEGIO, "pc-03"), al(12, ESCANEO, "pc-03")]
    p = Patron(eslabones=(Eslabon(tipo=PRIVILEGIO), Eslabon(tipo=ESCANEO)), separacion_max=3)
    assert disparos(p, alertas) == []
    ancho = Patron(eslabones=p.eslabones, separacion_max=20)
    assert [d.turno for d in disparos(ancho, alertas)] == [12]


def test_sin_mismo_host_la_cadena_cruza_maquinas_y_se_atribuye_al_ultimo_eslabon():
    alertas = [al(1, PRIVILEGIO, "pc-03"), al(2, EXPLOTACION, "srv-db-01", "servidores")]
    p = Patron(
        eslabones=(Eslabon(tipo=PRIVILEGIO), Eslabon(tipo=EXPLOTACION)),
        mismo_host=False,
        separacion_max=6,
    )
    assert [(d.host, d.turno) for d in disparos(p, alertas)] == [("srv-db-01", 2)]
    # Con `mismo_host` la misma cadena no se cumple en ninguna parte.
    assert disparos(Patron(eslabones=p.eslabones, separacion_max=6), alertas) == []


def test_se_queda_el_primer_disparo_de_cada_host():
    alertas = [al(1, ESCANEO, "pc-01"), al(7, ESCANEO, "pc-01")]
    ds = disparos(Patron(eslabones=(Eslabon(tipo=ESCANEO),)), alertas)
    assert [(d.host, d.turno) for d in ds] == [("pc-01", 1)]


# --- la prueba de discriminacion -----------------------------------------------------


def un_episodio() -> tuple[list[dict], dict[str, list[str]]]:
    """Un episodio parecido a los medidos: la cadena del sigiloso y ruido por todas partes.

    `pc-03` y `srv-db-01` los comprometio el sigiloso; `pc-01`, el ruidoso. Los otros seis
    hosts tienen alertas y estan limpios, que es el reparto real: con 1,5 alertas falsas
    por turno de media, casi todos los hosts acaban con alguna.
    """
    alertas = [
        al(2, PRIVILEGIO, "pc-03"),
        al(4, ESCANEO, "pc-03"),
        al(6, EXPLOTACION, "srv-db-01", "servidores"),
        al(1, LOGIN, "pc-01"),
        al(3, ESCANEO, "pc-02"),
        al(5, LOGIN, "pc-04"),
        al(7, ESCANEO, "srv-web-01", "servidores"),
        al(8, PRIVILEGIO, "srv-mail-01", "servidores"),
        al(9, LOGIN, "dc-01", "critica"),
        al(10, ESCANEO, "srv-file-01", "servidores"),
    ]
    verdad = {"pc-03": ["sigiloso"], "srv-db-01": ["sigiloso"], "pc-01": ["ruidoso"]}
    return alertas, verdad


def test_un_patron_de_un_tipo_suelto_no_discrimina():
    """El fallo medido de la fase 4, ahora rechazado por codigo."""
    alertas, verdad = un_episodio()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred=CUALQUIERA),))
    d = evaluar(p, alertas, verdad, perfil="sigiloso", turno_deteccion=12)
    assert d.aciertos == 1 and d.fallos == 3       # pc-03 contra pc-02, srv-web-01, srv-file-01
    assert d.precision == pytest.approx(0.25)
    assert not d.discrimina
    assert "precision" in (d.motivo() or "")


def test_la_cadena_del_sigiloso_si_discrimina():
    alertas, verdad = un_episodio()
    p = Patron(
        eslabones=(Eslabon(tipo=PRIVILEGIO, subred="usuarios"), Eslabon(tipo=ESCANEO)),
        separacion_max=4,
    )
    d = evaluar(p, alertas, verdad, perfil="sigiloso", turno_deteccion=12)
    assert d.hosts_acertados == ["pc-03"] and d.fallos == 0
    assert d.precision == 1.0 and d.discrimina
    assert d.motivo() is None
    assert d.primer_disparo == 4 and d.adelanto == 8


def test_un_host_del_otro_atacante_no_cuenta_ni_como_acierto_ni_como_fallo():
    """Contener un host comprometido por el ruidoso no es un falso positivo."""
    alertas, verdad = un_episodio()
    p = Patron(eslabones=(Eslabon(tipo=LOGIN),))
    d = evaluar(p, alertas, verdad, perfil="sigiloso")
    assert "pc-01" not in d.hosts_acertados and "pc-01" not in d.hosts_fallados
    assert sorted(d.hosts_fallados) == ["dc-01", "pc-04"]


def test_un_patron_que_no_ocurre_lo_dice_en_el_motivo():
    alertas, verdad = un_episodio()
    p = Patron(eslabones=(Eslabon(tipo=EXPLOTACION, subred="critica"),))
    d = evaluar(p, alertas, verdad, perfil="sigiloso")
    assert d.aciertos == 0 and d.fallos == 0
    assert not d.discrimina
    assert "no se cumple en ningun host" in (d.motivo() or "")


def test_la_precision_trivial_es_la_vara_a_superar():
    alertas, verdad = un_episodio()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO),))
    d = evaluar(p, alertas, verdad, perfil="sigiloso")
    # 9 hosts con alerta, 2 comprometidos por el sigiloso.
    assert d.hosts_con_alerta == 9 and d.hosts_del_perfil == 2
    assert d.precision_trivial == pytest.approx(2 / 9)
    assert d.precision > d.precision_trivial  # la supera y aun asi no basta
    assert not d.discrimina


def test_cobertura_y_perdidos():
    alertas, verdad = un_episodio()
    p = Patron(eslabones=(Eslabon(tipo=PRIVILEGIO, subred="usuarios"),))
    d = evaluar(p, alertas, verdad, perfil="sigiloso")
    assert d.aciertos == 1 and d.perdidos == 1      # srv-db-01 se pierde
    assert d.cobertura == pytest.approx(0.5)


def test_perfil_ambos_cuenta_los_dos_atacantes():
    alertas, verdad = un_episodio()
    p = Patron(eslabones=(Eslabon(tipo=LOGIN),))
    d = evaluar(p, alertas, verdad, perfil="ambos")
    assert "pc-01" in d.hosts_acertados
    assert d.aciertos == 1 and d.fallos == 2


def test_sin_alertas_no_discrimina_y_no_divide_por_cero():
    d = evaluar(Patron(eslabones=(Eslabon(tipo=ESCANEO),)), [], {}, perfil="sigiloso")
    assert d.precision == 0.0 and d.cobertura == 0.0 and d.precision_trivial == 0.0
    assert not d.discrimina and d.adelanto is None


def test_el_json_de_la_discriminacion_lleva_lo_que_hay_que_auditar():
    alertas, verdad = un_episodio()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO),))
    d = evaluar(p, alertas, verdad, perfil="sigiloso", turno_deteccion=12)
    j = d.a_json()
    assert j["discrimina"] is False
    assert j["hosts_fallados"] and j["precision_trivial"] == pytest.approx(0.222)
    assert set(j) >= {"aciertos", "fallos", "perdidos", "precision", "cobertura", "adelanto"}


def test_como_texto_es_legible_y_no_nombra_ids_de_host():
    p = Patron(
        eslabones=(Eslabon(tipo=PRIVILEGIO, subred="usuarios"), Eslabon(tipo=EXPLOTACION, subred="servidores")),
        separacion_max=5,
    )
    t = p.como_texto()
    assert "usuarios" in t and "servidores" in t and "5 turnos" in t
    assert "pc-" not in t and "srv-" not in t


def test_superar_el_minimo_no_basta_si_no_supera_lo_trivial():
    """La clausula que de verdad aprieta: informacion, no solo mas aciertos que fallos.

    Tres hosts con alerta y uno comprometido: disparar sobre cualquiera que tenga una
    alerta ya acertaria una de cada tres. Un patron con precision 0,50 pasa el minimo
    absoluto y aun asi aporta menos del doble que eso, asi que no entra.
    """
    alertas = [
        al(1, ESCANEO, "pc-03"),
        al(2, ESCANEO, "pc-02"),
        al(3, LOGIN, "pc-04"),
    ]
    verdad = {"pc-03": ["sigiloso"]}
    d = evaluar(Patron(eslabones=(Eslabon(tipo=ESCANEO),)), alertas, verdad, perfil="sigiloso")
    assert d.aciertos == 1 and d.fallos == 1
    assert d.precision == pytest.approx(0.5)          # pasa el minimo absoluto
    assert d.precision_trivial == pytest.approx(1 / 3)
    assert not d.supera_lo_trivial                     # 0,50 < 2 x 0,333
    assert not d.discrimina
    assert "no aporta" in (d.motivo() or "")


def test_un_patron_limpio_supera_lo_trivial_y_entra():
    alertas = [
        al(1, PRIVILEGIO, "pc-03"),
        al(2, ESCANEO, "pc-03"),
        al(2, ESCANEO, "pc-02"),
        al(3, LOGIN, "pc-04"),
    ]
    verdad = {"pc-03": ["sigiloso"]}
    p = Patron(eslabones=(Eslabon(tipo=PRIVILEGIO), Eslabon(tipo=ESCANEO)), separacion_max=3)
    d = evaluar(p, alertas, verdad, perfil="sigiloso")
    assert d.precision == 1.0 and d.supera_lo_trivial and d.discrimina


# --- la vara trivial se mide dentro del ambito del patron ------------------------------
#
# Lo encontro `docs/sonda_vara.py` sobre los 120 episodios ya corridos, antes de gastar un
# token en C2: la forma mas facil de pasar la vara era un patron de UN eslabon con la
# subred puesta. "ALERTA_SESION_REMOTA en usuarios" pasaba en 42 de 60 episodios de C,
# porque el sigiloso trabaja sobre todo en `usuarios` y nombrar esa subred sube la
# precision de 0,20 a 0,33-0,40 sin decir nada del atacante. `usuarios` es el mapa fijo del
# escenario, el mismo en todas las semillas: eso es memorizar la red, no aprender a
# detectar. Comparar contra la vara GLOBAL le regalaba ese salto.


def _red_con_dos_subredes() -> tuple[list[dict], dict[str, list[str]]]:
    """Seis hosts con alerta: los dos de `usuarios` son del sigiloso, los cuatro de
    `servidores` no son de nadie. Asi la vara global (2/6 = 0,33) y la de ambito
    (2/2 = 1,00) se separan todo lo posible."""
    alertas = [
        al(1, ESCANEO, "pc-01", "usuarios"),
        al(2, PRIVILEGIO, "pc-01", "usuarios"),
        al(1, ESCANEO, "pc-02", "usuarios"),
        al(2, PRIVILEGIO, "pc-02", "usuarios"),
        al(1, ESCANEO, "srv-01", "servidores"),
        al(1, ESCANEO, "srv-02", "servidores"),
        al(1, ESCANEO, "srv-03", "servidores"),
        al(1, ESCANEO, "srv-04", "servidores"),
    ]
    return alertas, {"pc-01": ["sigiloso"], "pc-02": ["sigiloso"]}


def test_nombrar_la_subred_mueve_tambien_la_vara_y_no_regala_nada():
    """Un patron que cubre su subred entera no supera a disparar sobre esa subred entera."""
    alertas, verdad = _red_con_dos_subredes()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred="usuarios"),), separacion_max=0)
    d = evaluar(p, alertas, verdad, perfil="sigiloso")

    assert d.aciertos == 2 and d.fallos == 0 and d.precision == 1.0
    assert d.hosts_con_alerta == 6, "la foto global sigue registrandose"
    assert d.hosts_con_alerta_ambito == 2, "pero la vara se mide dentro de `usuarios`"
    assert d.hosts_del_perfil_ambito == 2
    assert d.precision_trivial == 1.0, "en `usuarios` todo host con alerta era del sigiloso"
    assert not d.supera_lo_trivial
    assert not d.discrimina, "nombrar la subred donde vive el atacante no es una leccion"


def test_con_la_vara_global_ese_mismo_patron_habria_entrado():
    """La prueba de que el arreglo cambia algo: es el caso que antes pasaba."""
    alertas, verdad = _red_con_dos_subredes()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred="usuarios"),), separacion_max=0)
    d = evaluar(p, alertas, verdad, perfil="sigiloso")
    global_ = d.hosts_del_perfil / d.hosts_con_alerta
    assert global_ == pytest.approx(2 / 6)
    assert d.precision >= 2 * global_, "contra la vara global pasaba con holgura"
    assert not d.discrimina, "contra la vara de su ambito, no"


def test_sin_subred_el_ambito_es_la_red_entera_y_nada_cambia():
    """Con `cualquiera` en todos los eslabones el comportamiento es el de siempre."""
    alertas, verdad = _red_con_dos_subredes()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO),), separacion_max=0)
    d = evaluar(p, alertas, verdad, perfil="sigiloso")

    assert d.hosts_con_alerta_ambito is None and d.hosts_del_perfil_ambito is None
    assert d.precision_trivial == pytest.approx(2 / 6)
    assert d.aciertos == 2 and d.fallos == 4, "se dispara en toda la red"


def test_dentro_de_la_subred_el_comportamiento_todavia_puede_ganarse_la_vara():
    """El arreglo no cierra la puerta: cierra el atajo.

    Aqui `usuarios` tiene cuatro hosts con alerta y solo dos son del sigiloso, asi que la
    vara de ambito es 0,50 y hace falta 1,00. La cadena escaneo->privilegio solo se cumple
    en los dos del atacante, asi que entra: eso si es una leccion sobre lo que HIZO.
    """
    alertas, verdad = _red_con_dos_subredes()
    alertas += [al(1, ESCANEO, "pc-03", "usuarios"), al(1, ESCANEO, "pc-04", "usuarios")]
    p = Patron(
        eslabones=(Eslabon(tipo=ESCANEO, subred="usuarios"), Eslabon(tipo=PRIVILEGIO)),
        mismo_host=True, separacion_max=3,
    )
    d = evaluar(p, alertas, verdad, perfil="sigiloso")

    assert d.hosts_con_alerta_ambito == 4 and d.hosts_del_perfil_ambito == 2
    assert d.precision_trivial == 0.5
    assert d.precision == 1.0 and d.discrimina


def test_el_motivo_dice_donde_se_midio_la_vara():
    """El modelo tiene que poder entender por que se le rechazo, o el reintento no sirve."""
    alertas, verdad = _red_con_dos_subredes()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred="usuarios"),), separacion_max=0)
    motivo = evaluar(p, alertas, verdad, perfil="sigiloso").motivo()
    assert motivo and "las mismas subredes que nombra tu patron" in motivo
    assert "fija la subred" not in motivo, "ya no es una salida: mueve tambien la vara"

    # Sin subred, el mismo patron se cae antes, por precision, y ese mensaje no habla de
    # ambitos: solo el de la vara trivial tiene que decir donde se midio.
    sin = Patron(eslabones=(Eslabon(tipo=ESCANEO),), separacion_max=0)
    m2 = evaluar(sin, alertas, verdad, perfil="sigiloso").motivo()
    assert m2 and "precision 0.33" in m2 and "subredes que nombra" not in m2


def test_el_json_lleva_los_dos_recuentos_para_poder_auditarlo():
    alertas, verdad = _red_con_dos_subredes()
    p = Patron(eslabones=(Eslabon(tipo=ESCANEO, subred="usuarios"),), separacion_max=0)
    j = evaluar(p, alertas, verdad, perfil="sigiloso").a_json()
    assert j["hosts_con_alerta"] == 6 and j["hosts_con_alerta_ambito"] == 2
    assert j["hosts_del_perfil"] == 2 and j["hosts_del_perfil_ambito"] == 2
    assert j["precision_trivial"] == 1.0 and j["discrimina"] is False
