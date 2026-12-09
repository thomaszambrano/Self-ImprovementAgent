"""Pruebas de la fase 2: el defensor LLM, las metricas y el runner.

Ninguna llama al endpoint. El defensor LLM se prueba con un `chat` falso, porque lo que
hay que verificar no es que el modelo decida bien, sino que el codigo que lo rodea haga
siempre lo mismo: valide, reintente una vez, cuente el error y no rompa el episodio.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from sandbox2v1.agents import llm_defender as ld
from sandbox2v1.agents.baseline_defenders import DefensorPorReglas
from sandbox2v1.agents.llm_client import RespuestaChat
from sandbox2v1.agents.llm_defender import (
    DefensorLLM,
    ErrorDeFormato,
    Plantilla,
    RespuestaDefensor,
    extraer_json,
)
from sandbox2v1.agents.scripted_attackers import preparar
from sandbox2v1.env.actions import TipoDefensa
from sandbox2v1.env.engine import Motor
from sandbox2v1.env.network import cargar_escenario
from sandbox2v1.eval.metrics import medir, resumen, tabla
from sandbox2v1.runner.episode import (
    ConfigExperimento,
    cargar_metricas,
    construir_defensor,
    correr_experimento,
    ruta_episodio,
)

RAIZ = Path(__file__).resolve().parents[1]


# --- plantillas ------------------------------------------------------------------


@pytest.mark.parametrize("version", ["defensor_v1", "defensor_v2"])
def test_las_plantillas_cargan_y_traen_el_bloque_de_memoria(version):
    p = Plantilla.cargar(version)
    assert p.sistema and p.usuario
    # El bloque {memoria} tiene que estar en TODAS las versiones: si A usara una plantilla
    # sin el y C una con el, la diferencia medida mezclaria memoria con cambio de texto.
    assert "{memoria}" in p.usuario
    assert "{observacion}" in p.usuario


def test_una_plantilla_sin_secciones_falla_al_cargar(tmp_path):
    (tmp_path / "roto.md").write_text("solo prosa, sin secciones", encoding="utf-8")
    with pytest.raises(ValueError, match="secciones"):
        Plantilla.cargar("roto", directorio=tmp_path)


def test_falta_la_plantilla(tmp_path):
    with pytest.raises(FileNotFoundError):
        Plantilla.cargar("no_existe", directorio=tmp_path)


def test_v1_no_se_edita_nunca():
    """v1 es el registro de que vieron las corridas hechas con v1.

    Esta prueba no comprueba el contenido exacto, solo que el aviso sigue ahi: si alguien
    borra la advertencia es porque esta por editar el archivo.
    """
    texto = (RAIZ / "prompts" / "defensor_v1.md").read_text(encoding="utf-8")
    assert "NO se edita este" in texto


# --- parseo de la respuesta ------------------------------------------------------


@pytest.mark.parametrize(
    "texto",
    [
        '{"accion": "investigar_host", "objetivo": "pc-01"}',
        '```json\n{"accion": "investigar_host", "objetivo": "pc-01"}\n```',
        'Claro, mi decision:\n{"accion": "investigar_host", "objetivo": "pc-01"}\nGracias.',
    ],
)
def test_extraer_json_tolera_prosa_y_cercas(texto):
    assert extraer_json(texto)["objetivo"] == "pc-01"


@pytest.mark.parametrize("texto", ["sin json", "[1, 2, 3]", "{roto", ""])
def test_extraer_json_rechaza_lo_que_no_es_un_objeto(texto):
    with pytest.raises(ErrorDeFormato):
        extraer_json(texto)


def test_una_accion_fuera_del_catalogo_es_error_de_formato():
    with pytest.raises(ErrorDeFormato, match="catalogo"):
        RespuestaDefensor(accion="apagar_todo", objetivo="pc-01").a_accion()


def test_faltar_un_campo_obligatorio_es_error_de_formato():
    # bloquear_conexion necesita objetivo Y destino; sin destino no se puede construir.
    with pytest.raises(ErrorDeFormato):
        RespuestaDefensor(accion="bloquear_conexion", objetivo="oficinas").a_accion()


def test_los_campos_vacios_se_normalizan_a_none():
    a = RespuestaDefensor(accion="no_hacer_nada", objetivo="", destino="  ").a_accion()
    assert a.tipo is TipoDefensa.NO_HACER_NADA
    assert a.objetivo is None and a.destino is None


# --- el defensor LLM con un chat falso -------------------------------------------


class ChatFalso:
    """Devuelve respuestas de una lista y cuenta las llamadas."""

    def __init__(self, respuestas: list[str]) -> None:
        self.respuestas = list(respuestas)
        self.llamadas: list[list[dict]] = []

    def __call__(self, modelo, mensajes, **kw):
        self.llamadas.append(mensajes)
        texto = self.respuestas.pop(0) if self.respuestas else self.respuestas_ultima
        return RespuestaChat(
            texto=texto, modelo=modelo, tokens_entrada=100, tokens_salida=20,
            razonamiento="", motivo_fin="stop", desde_cache=False, latencia_s=0.1,
            huella="falsa",
        )

    respuestas_ultima = '{"accion": "no_hacer_nada"}'


@pytest.fixture
def observacion():
    esc = cargar_escenario()
    _, atacantes = preparar(esc, 0, 1)
    motor = Motor(esc, 0, atacantes, DefensorPorReglas(esc))
    motor.paso()
    from sandbox2v1.env.observation import vista_defensor

    return vista_defensor(esc, motor.estado)


def _defensor(monkeypatch, respuestas, **kw):
    falso = ChatFalso(respuestas)
    monkeypatch.setattr(ld, "chat", falso)
    monkeypatch.setattr(ld, "modelo_de_rol", lambda rol: "modelo/falso")
    return DefensorLLM(version_prompt="defensor_v2", **kw), falso


def test_una_respuesta_buena_se_resuelve_en_una_llamada(monkeypatch, observacion):
    d, falso = _defensor(monkeypatch, ['{"accion": "investigar_host", "objetivo": "pc-01"}'])
    accion = d.actuar(observacion)
    assert accion.tipo is TipoDefensa.INVESTIGAR_HOST and accion.objetivo == "pc-01"
    assert len(falso.llamadas) == 1
    assert d.errores_de_formato == 0
    assert d.tokens_entrada == 100 and d.tokens_salida == 20


def test_un_json_malo_se_reintenta_una_vez_y_el_aviso_lleva_el_error(monkeypatch, observacion):
    d, falso = _defensor(
        monkeypatch,
        ["esto no es json", '{"accion": "aislar_host", "objetivo": "pc-01"}'],
    )
    accion = d.actuar(observacion)
    assert accion.tipo is TipoDefensa.AISLAR_HOST
    assert len(falso.llamadas) == 2
    # El reintento tiene que decirle QUE estuvo mal; si no, es la misma pregunta otra vez.
    assert "no se pudo usar" in falso.llamadas[1][1]["content"]
    # Se resolvio: no cuenta como error de formato del episodio.
    assert d.errores_de_formato == 0
    assert d.turnos[-1].intentos == 2


def test_dos_respuestas_malas_dan_no_hacer_nada_y_cuentan_como_error(monkeypatch, observacion):
    d, falso = _defensor(monkeypatch, ["basura", "mas basura"])
    accion = d.actuar(observacion)
    # El fallback es pasar turno a proposito: un defensor que no sabe responder no debe
    # parecer mejor de lo que es.
    assert accion.tipo is TipoDefensa.NO_HACER_NADA
    assert len(falso.llamadas) == 2
    assert d.errores_de_formato == 1
    assert d.turnos[-1].error


def test_no_se_reintenta_mas_de_una_vez(monkeypatch, observacion):
    d, falso = _defensor(monkeypatch, ["basura"] * 5)
    d.actuar(observacion)
    assert len(falso.llamadas) == 2


def test_la_verdad_no_llega_al_prompt(monkeypatch, observacion):
    """La frontera de informacion: el prompt no puede contener estado verdadero."""
    d, _ = _defensor(monkeypatch, ['{"accion": "no_hacer_nada"}'])
    texto = "\n".join(m["content"] for m in d.construir_mensajes(observacion))
    assert "es_falsa" not in texto
    assert "comprometido_de_verdad" not in texto
    # Lo que si tiene que ver: el inventario y el catalogo.
    assert "Turno 1" in texto and "investigar_host" in texto


def test_el_bloque_de_memoria_entra_por_un_solo_sitio(monkeypatch, observacion):
    d, _ = _defensor(monkeypatch, ['{"accion": "no_hacer_nada"}'])
    sin = "\n".join(m["content"] for m in d.construir_mensajes(observacion))
    d.bloque_memoria = "LECCION DE PRUEBA 123\n"
    con = "\n".join(m["content"] for m in d.construir_mensajes(observacion))
    assert "LECCION DE PRUEBA 123" in con and "LECCION DE PRUEBA 123" not in sin
    # Y nada mas cambia: la memoria no debe mover el resto del prompt.
    assert con.replace("LECCION DE PRUEBA 123\n", "") == sin


def test_el_historial_se_recorta_a_la_ventana(monkeypatch, observacion):
    d, _ = _defensor(monkeypatch, [], turnos_de_historial=3)
    for i in range(6):
        d._historial.append(f"t{i}: accion_{i}")
    texto = d._historial_texto()
    assert "accion_5" in texto and "accion_0" not in texto
    assert "se omiten las 3 primeras" in texto


def test_reiniciar_limpia_turnos_e_historial(monkeypatch, observacion):
    d, _ = _defensor(monkeypatch, ['{"accion": "no_hacer_nada"}'])
    d.actuar(observacion)
    assert d.turnos
    d.reiniciar()
    assert not d.turnos and not d._historial


def test_un_episodio_entero_con_chat_falso_no_se_rompe(monkeypatch):
    """Aunque el modelo conteste basura en los 40 turnos, el episodio termina."""
    esc = cargar_escenario()
    _, atacantes = preparar(esc, 3, 1)
    d, _ = _defensor(monkeypatch, [])
    monkeypatch.setattr(ld, "chat", ChatFalso(["basura"] * 500))
    r = Motor(esc, 3, atacantes, d).correr()
    assert r.turnos > 0
    assert d.errores_de_formato == len(d.turnos)


# --- metricas ---------------------------------------------------------------------


@pytest.fixture
def resultado_reglas():
    esc = cargar_escenario()
    _, atacantes = preparar(esc, 1, 1)
    return Motor(esc, 1, atacantes, DefensorPorReglas(esc)).correr()


def test_el_registro_guarda_los_datos_del_resultado(resultado_reglas):
    """Sin `datos` el JSONL no guardaria el hallazgo de las investigaciones."""
    inv = [
        e for e in resultado_reglas.registro
        if e["actor"] == "defensor" and e["accion"]["tipo"] == "investigar_host"
    ]
    assert inv, "el defensor por reglas investiga; si no, esta prueba no prueba nada"
    assert all("comprometido" in e["datos"] for e in inv)


def test_medir_concuerda_con_el_resultado(resultado_reglas):
    m = medir(resultado_reglas, condicion="sin_memoria", defensor="reglas")
    assert m.semilla == resultado_reglas.semilla
    assert m.hosts_comprometidos == resultado_reglas.hosts_comprometidos
    assert m.defensor_gana == resultado_reglas.defensor_gana
    assert m.atacantes_detectados == sum(
        1 for t in resultado_reglas.turno_deteccion.values() if t is not None
    )
    assert sum(m.reparto_acciones.values()) == m.acciones_defensor


def test_una_deteccion_cuenta_solo_con_contencion():
    """Un defensor que solo investiga no detecta nada, por definicion de la metrica."""

    class SoloInvestiga:
        nombre = "solo_investiga"

        def __init__(self, escenario):
            self.hosts = [h.id for h in escenario.hosts]
            self.i = 0

        def actuar(self, obs):
            from sandbox2v1.env.actions import AccionDefensa

            h = self.hosts[self.i % len(self.hosts)]
            self.i += 1
            return AccionDefensa(tipo=TipoDefensa.INVESTIGAR_HOST, objetivo=h)

        def reiniciar(self):
            self.i = 0

    esc = cargar_escenario()
    _, atacantes = preparar(esc, 2, 1)
    r = Motor(esc, 2, atacantes, SoloInvestiga(esc)).correr()
    m = medir(r, defensor="solo_investiga")
    assert m.atacantes_detectados == 0
    assert m.falsos_positivos == 0  # no contiene nada, asi que no se equivoca conteniendo
    # Pero si confirmo algo por investigacion, y nunca lo contuvo: eso es lo que mide la
    # demora, y aqui tiene que quedar sin definir.
    assert m.demora_confirmar_a_contener is None


def test_resumen_trae_media_desviacion_y_n(resultado_reglas):
    esc = cargar_escenario()
    filas = []
    for s in (0, 1, 2):
        _, atk = preparar(esc, s, 1)
        filas.append(medir(Motor(esc, s, atk, DefensorPorReglas(esc)).correr(), condicion="sin_memoria"))
    r = resumen(filas)
    assert r["n"] == 3 and r["semillas"] == [0, 1, 2]
    assert set(r["hosts_comprometidos"]) == {"media", "desv"}
    assert 0.0 <= r["victorias"] <= 1.0
    assert "sin_memoria" in tabla([r])


def test_resumen_se_niega_a_resumir_cero_episodios():
    """Nunca una tabla sin episodios detras."""
    with pytest.raises(ValueError, match="sin episodios"):
        resumen([])


# --- runner -----------------------------------------------------------------------


def test_los_dos_experimentos_del_repo_cargan():
    for nombre in ("base_reglas", "A_sin_memoria"):
        cfg = ConfigExperimento.cargar(f"configs/experiments/{nombre}.yaml")
        assert cfg.nombre == nombre
        assert len(cfg.semillas) >= 5, "PLAN.md pide 5 semillas como minimo"
        assert cfg.agresividad == 1


def test_a_y_la_base_comparten_escenario_agresividad_y_semillas():
    """Si no coinciden, comparar el LLM con la linea base no dice nada."""
    a = ConfigExperimento.cargar("configs/experiments/A_sin_memoria.yaml")
    b = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    assert a.semillas == b.semillas
    assert a.escenario == b.escenario
    assert a.agresividad == b.agresividad


def test_una_condicion_desconocida_se_rechaza(tmp_path):
    ruta = tmp_path / "mala.yaml"
    ruta.write_text("nombre: mala\ncondicion: memoria_magica\n", encoding="utf-8")
    with pytest.raises(ValueError, match="condicion"):
        ConfigExperimento.cargar(ruta)


def test_un_defensor_desconocido_se_rechaza():
    from sandbox2v1.runner.episode import ConfigDefensor

    esc = cargar_escenario()
    with pytest.raises(ValueError, match="desconocido"):
        construir_defensor(ConfigDefensor(tipo="telepata"), esc, 0)


def test_el_runner_escribe_un_jsonl_completo_y_releible(tmp_path):
    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    filas = correr_experimento(cfg, semillas=[0, 1], raiz=tmp_path, verboso=False)
    assert len(filas) == 2

    ruta = ruta_episodio(cfg.nombre, 0, tmp_path)
    lineas = [json.loads(l) for l in ruta.read_text(encoding="utf-8").splitlines()]
    assert lineas[0]["tipo"] == "cabecera"
    assert lineas[-1]["tipo"] == "metricas"
    cab = lineas[0]
    # Lo que PLAN.md exige guardar por episodio.
    for clave in ("semilla", "modelo", "defensor", "commit", "condicion", "agresividad"):
        assert clave in cab
    assert any(l["tipo"] == "turno" for l in lineas)

    # Y se puede rehacer la tabla leyendo solo el disco.
    releidas = cargar_metricas(cfg.nombre, tmp_path)
    assert [m.semilla for m in releidas] == [0, 1]
    assert resumen(releidas)["n"] == 2


def test_un_episodio_cortado_no_entra_en_la_tabla(tmp_path):
    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    correr_experimento(cfg, semillas=[0, 1], raiz=tmp_path, verboso=False)
    # Simula una corrida interrumpida: el archivo queda sin su linea de metricas.
    ruta = ruta_episodio(cfg.nombre, 1, tmp_path)
    lineas = ruta.read_text(encoding="utf-8").splitlines()
    ruta.write_text("\n".join(lineas[:-1]) + "\n", encoding="utf-8")
    releidas = cargar_metricas(cfg.nombre, tmp_path)
    assert [m.semilla for m in releidas] == [0], "una corrida a medias no se promedia"


def test_el_runner_no_acepta_memoria_en_un_defensor_que_no_la_tiene(tmp_path):
    from sandbox2v1.runner.episode import correr_episodio

    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    with pytest.raises(ValueError, match="no acepta memoria"):
        correr_episodio(cfg, 0, raiz=tmp_path, bloque_memoria="una leccion")


def test_el_mismo_experimento_dos_veces_da_lo_mismo(tmp_path):
    """Sin LLM, el pipeline completo es determinista por semilla."""
    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    a = correr_experimento(cfg, semillas=[7], raiz=tmp_path / "a", verboso=False)[0]
    b = correr_experimento(cfg, semillas=[7], raiz=tmp_path / "b", verboso=False)[0]
    campos = a.model_dump(exclude={"latencia_s"})
    assert campos == b.model_dump(exclude={"latencia_s"})


# --- el informe grafico con las lineas base ---------------------------------------


def test_la_comparacion_se_niega_sin_condiciones():
    from sandbox2v1.eval.report import comparacion_defensores

    with pytest.raises(ValueError, match="sin condiciones"):
        comparacion_defensores([])


def test_la_comparacion_dibuja_desde_episodios_corridos(tmp_path):
    from sandbox2v1.eval.report import comparacion_defensores

    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    filas = correr_experimento(cfg, semillas=[0, 1, 2], raiz=tmp_path, verboso=False)
    r = resumen(filas)
    r["etiqueta"] = "base_reglas"
    svg = comparacion_defensores([r])
    assert svg.startswith("<svg") and "base_reglas" in svg
    assert "nan" not in svg.lower() and "None" not in svg
    assert "falsos positivos" in svg and "menos es mejor" in svg


def test_la_comparacion_avisa_si_las_condiciones_tienen_distinto_n(tmp_path):
    """Comparar 5 semillas contra 20 sesga la lectura; la figura lo tiene que decir."""
    from sandbox2v1.eval.report import comparacion_defensores

    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    a = resumen(correr_experimento(cfg, semillas=[0, 1, 2], raiz=tmp_path / "a", verboso=False))
    b = resumen(correr_experimento(cfg, semillas=[0, 1], raiz=tmp_path / "b", verboso=False))
    a["etiqueta"], b["etiqueta"] = "tres", "dos"
    svg = comparacion_defensores([a, b])
    assert "distinto numero de semillas" in svg


def test_la_comparacion_tolera_un_panel_sin_dato(tmp_path):
    """Si un panel llega None se dibuja 'sin dato' en vez de una barra inventada.

    Desde que la deteccion se censura en el tope de turnos, `resumen()` ya no devuelve
    None ahi: un episodio sin deteccion vale 40 y se reporta como censurado. El panel
    None sigue siendo posible para metricas opcionales, y esta prueba lo cubre.
    """
    from sandbox2v1.eval.report import comparacion_defensores

    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    r = resumen(correr_experimento(cfg, semillas=[0], raiz=tmp_path, verboso=False))
    r["principal"] = None
    r["etiqueta"] = "sin_detecciones"
    assert "sin dato" in comparacion_defensores([r])


def test_una_deteccion_que_nunca_ocurre_se_censura_en_el_tope(tmp_path):
    """docs/protocolo.md: si nunca se detecta se registra 40 y se reporta la censura."""
    from sandbox2v1.eval.metrics import MetricasEpisodio

    def fila(semilla, sigiloso):
        return MetricasEpisodio(
            semilla=semilla, turnos=40, exfiltracion=False, defensor_gana=False,
            hosts_comprometidos=3, falsos_positivos=1,
            turno_deteccion={"sigiloso": sigiloso, "ruidoso": 5},
        )

    r = resumen([fila(0, 4), fila(1, None)])
    # Antes esta media era 4.0, porque el episodio sin deteccion desaparecia.
    assert r["turno_deteccion"]["sigiloso"]["media"] == 22.0
    assert r["turno_deteccion"]["sigiloso"]["censura"] == 0.5
    assert r["turno_deteccion"]["sigiloso"]["tope"] == 40
    assert r["turno_deteccion"]["ruidoso"]["censura"] == 0.0
    assert r["principal"]["atacante"] == "sigiloso"
    assert r["principal"]["media"] == 22.0


def test_la_desviacion_de_la_tabla_es_entre_semillas(tmp_path):
    """Dos semillas de 2 episodios: la desviacion sale de las medias por semilla."""
    from sandbox2v1.eval.metrics import MetricasEpisodio, tabla as tabla_txt

    def fila(semilla, indice, fp):
        return MetricasEpisodio(
            semilla=semilla, indice_en_secuencia=indice, turnos=10, exfiltracion=False,
            defensor_gana=True, hosts_comprometidos=0, falsos_positivos=fp,
            turno_deteccion={"sigiloso": 3, "ruidoso": 2},
        )

    # Semilla 0: 0 y 20 (media 10). Semilla 1: 10 y 10 (media 10). Entre semillas: 0.
    filas = [fila(0, 0, 0), fila(0, 1, 20), fila(1, 0, 10), fila(1, 1, 10)]
    r = resumen(filas)
    assert r["n"] == 4 and r["n_semillas"] == 2 and r["episodios_por_semilla"] == 2.0
    assert r["falsos_positivos"]["desv"] > 5.0, "entre episodios hay dispersion"
    assert r["entre_semillas"]["falsos_positivos"] == {"media": 10.0, "desv": 0.0}
    texto = tabla_txt([r])
    assert "10.0+-0.0" in texto
    assert "no son independientes" in texto


def test_la_tabla_se_rehace_desde_el_disco_sin_correr_nada(tmp_path, capsys):
    """La fase 2 se cierra cuando la tabla sale de los JSONL, no de volver a correr."""
    from sandbox2v1.runner.episode import main

    cfg_path = "configs/experiments/base_reglas.yaml"
    cfg = ConfigExperimento.cargar(cfg_path)
    correr_experimento(cfg, semillas=[0, 1, 2], raiz=tmp_path, verboso=False)
    capsys.readouterr()

    main(["--config", cfg_path, "--runs", str(tmp_path), "--tabla"])
    salida = capsys.readouterr().out
    assert "base_reglas" in salida and "semillas [0, 1, 2]" in salida
    assert "agresividad 1" in salida


def test_la_tabla_se_niega_si_no_hay_episodios(tmp_path):
    from sandbox2v1.runner.episode import main

    with pytest.raises(SystemExit, match="ningun episodio"):
        main(["--config", "configs/experiments/base_reglas.yaml",
              "--runs", str(tmp_path), "--tabla"])


def test_un_episodio_que_falla_no_tumba_la_corrida(tmp_path, monkeypatch, capsys):
    """La skill lo pide: reportar la corrida fallida y no mezclarla con las completas."""
    import sandbox2v1.runner.episode as ep

    real = ep.correr_episodio
    llamadas = {"n": 0}

    def falla_en_la_segunda(cfg, semilla, **kw):
        llamadas["n"] += 1
        if semilla == 1:
            raise TimeoutError("el endpoint no contesto")
        return real(cfg, semilla, **kw)

    monkeypatch.setattr(ep, "correr_episodio", falla_en_la_segunda)
    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    filas = ep.correr_experimento(cfg, semillas=[0, 1, 2], raiz=tmp_path, verboso=True)

    assert [f.semilla for f in filas] == [0, 2], "la semilla fallida no entra en la tabla"
    assert llamadas["n"] == 3, "las semillas posteriores se siguen corriendo"
    assert "FALLO" in capsys.readouterr().out


def test_el_tope_de_reloj_corta_un_episodio_colgado(tmp_path, capsys):
    """Una conexion muerta no lanza excepcion: se queda colgada. El tope la corta."""
    import time as _t

    import sandbox2v1.runner.episode as ep

    class SeCuelga:
        nombre = "se_cuelga"

        def actuar(self, obs):
            _t.sleep(30)  # lo corta la alarma antes

        def reiniciar(self):
            pass

    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    original = ep.construir_defensor
    ep.construir_defensor = lambda c, e, s: SeCuelga()
    try:
        filas = ep.correr_experimento(
            cfg, semillas=[0], raiz=tmp_path, verboso=True, limite_s=1
        )
    finally:
        ep.construir_defensor = original
    assert filas == [], "un episodio cortado no produce metricas"
    assert "FALLO" in capsys.readouterr().out


def test_sin_tope_el_episodio_corre_normal(tmp_path):
    """limite_s=0 desactiva la alarma; el resto no cambia."""
    cfg = ConfigExperimento.cargar("configs/experiments/base_reglas.yaml")
    from sandbox2v1.runner.episode import correr_episodio

    m = correr_episodio(cfg, 0, raiz=tmp_path, limite_s=0)
    assert m.semilla == 0 and m.turnos > 0
