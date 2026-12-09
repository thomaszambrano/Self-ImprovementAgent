"""Pruebas de la reflexion y la recuperacion. Ninguna llama al endpoint.

El cliente se sustituye por dobles: `llamar` en `reflexionar`, y `embeber`/`reordenar` en
`Recuperador`. No es solo por coste. Lo que estas pruebas tienen que fijar es el
comportamiento del bucle —cuando reintenta, que descarta, que registra, que ve la
condicion A— y eso no se puede comprobar contra un modelo que contesta distinto cada vez.
"""

from __future__ import annotations

import json

import pytest

from sandbox2v1.agents.llm_client import RespuestaChat
from sandbox2v1.env.actions import TipoDefensa
from sandbox2v1.env.telemetry import TIPOS_ALERTA
from sandbox2v1.eval.metrics import MetricasEpisodio
from sandbox2v1.memory.reflect import (
    VERSION_PROMPT,
    alertas_vistas,
    informe_de_episodio,
    reflexionar,
    resumen_crudo,
    tipos_vistos,
)
from sandbox2v1.memory.retrieve import (
    TURNOS_DE_RECUPERACION,
    DefensorConMemoria,
    Recuperador,
    bloque_de_resumenes,
    texto_de_consulta,
)
from sandbox2v1.memory.schema import K_PROMPT, Reflexion
from sandbox2v1.memory.store import FilaResumen, Memoria

DIM = 8
RAIZ_PROMPTS = "prompts"


# --- dobles del episodio -------------------------------------------------------------


class ResultadoFalso:
    """Un `ResultadoEpisodio` con lo justo. No se usa el de verdad a proposito: asi las
    pruebas del informe no dependen de correr el motor."""

    def __init__(self, **kw):
        self.semilla = kw.get("semilla", 7)
        self.turnos = kw.get("turnos", 12)
        self.exfiltracion = kw.get("exfiltracion", False)
        self.atacante_exfiltro = kw.get("atacante_exfiltro")
        self.defensor_gana = not self.exfiltracion
        self.hosts_comprometidos = kw.get("hosts_comprometidos", 2)
        self.hosts_comprometidos_ids = kw.get("hosts_comprometidos_ids", ["pc-03", "srv-web-01"])
        self.falsos_positivos = kw.get("falsos_positivos", 1)
        self.turno_deteccion = kw.get("turno_deteccion", {"ruidoso": 4, "sigiloso": None})
        self.alertas_totales = kw.get("alertas_totales", 9)
        self.alertas_falsas = kw.get("alertas_falsas", 3)
        self.motivo_fin = kw.get("motivo_fin", "limite de turnos")
        self.registro = kw.get("registro", _registro())
        self.instantaneas = kw.get("instantaneas", _instantaneas())


def _instantaneas():
    def foto(turno, alertas, falsas=()):
        return {
            "turno": turno,
            "verdad": {"comprometidos": {}, "aislados": [], "alertas_falsas": list(falsas),
                       "exfiltro": None, "activos": ["sigiloso", "ruidoso"]},
            "defensor": {"alertas": alertas, "aislados": [], "investigaciones": [],
                         "falsos_positivos": 0},
        }

    a = lambda t, tipo, host, sev="alta": {  # noqa: E731
        "turno": t, "tipo": tipo, "host": host, "subred": "usuarios", "severidad": sev
    }
    return [
        foto(1, [a(1, "ALERTA_ESCANEO_RED", "pc-01")]),
        foto(2, [a(2, "ALERTA_ESCANEO_RED", "pc-01"), a(2, "ALERTA_LOGIN_FALLIDO", "srv-db-01", "media")]),
        foto(3, [a(3, "ALERTA_LOGIN_FALLIDO", "srv-db-01", "media")], falsas=["pc-04"]),
        foto(4, []),
    ]


def _registro():
    return [
        {"turno": 1, "actor": "sigiloso", "accion": {"tipo": "escanear"}, "exito": True,
         "detalle": "", "datos": {}},
        {"turno": 1, "actor": "defensor",
         "accion": {"tipo": "investigar_host", "objetivo": "pc-01"},
         "exito": True, "detalle": "investigado pc-01", "datos": {"comprometido": False}},
        {"turno": 2, "actor": "defensor",
         "accion": {"tipo": "aislar_host", "objetivo": "pc-01"},
         "exito": True, "detalle": "pc-01 aislado",
         "datos": {"estaba_comprometido": True, "por": ["ruidoso"]}},
        {"turno": 3, "actor": "defensor",
         "accion": {"tipo": "aislar_host", "objetivo": "pc-05"},
         "exito": True, "detalle": "pc-05 aislado",
         "datos": {"estaba_comprometido": False, "por": []}},
        {"turno": 4, "actor": "defensor",
         "accion": {"tipo": "aislar_host", "objetivo": "no-existe"},
         "exito": False, "detalle": "no-existe no existe", "datos": {}},
    ]


def unas_metricas(**kw):
    base = dict(
        semilla=7, condicion="memoria_con_reflexion", modelo="m", version_prompt="defensor_v2",
        turnos=12, exfiltracion=False, defensor_gana=True, hosts_comprometidos=2,
        falsos_positivos=1, turno_primera_confirmacion=2, tokens_entrada=10, tokens_salida=5,
    )
    base.update(kw)
    return MetricasEpisodio(**base)


def respuesta(texto: str, **kw) -> RespuestaChat:
    base = dict(modelo="falso", tokens_entrada=100, tokens_salida=30, latencia_s=0.5)
    base.update(kw)
    return RespuestaChat(texto=texto, **base)


JSON_BUENA = json.dumps(
    {
        "perfil_atacante_estimado": "ruidoso",
        "senales_clave": ["ALERTA_ESCANEO_RED en pc-01"],
        "error_principal": "Aisle pc-05 sin investigarlo y gaste el turno",
        "leccion": "Si ALERTA_ESCANEO_RED repetida en pc-01, entonces aislar_host en pc-01",
        "accion_recomendada": "aislar_host",
        "confianza": 0.7,
    }
)

JSON_GENERICA = json.dumps(
    {
        "perfil_atacante_estimado": "ambos",
        "senales_clave": ["actividad sospechosa"],
        "error_principal": "Reaccione tarde",
        "leccion": "Hay que investigar antes de aislar",
        "accion_recomendada": "investigar_host",
        "confianza": 0.9,
    }
)


# --- el prompt -----------------------------------------------------------------------


def test_el_prompt_nombra_todo_el_catalogo():
    """El prompt no se edita nunca, asi que esta prueba es la alarma.

    Si alguien anade una accion al simulador o un tipo de alerta a la telemetria, el
    prompt se queda atras sin que nada falle en produccion: la reflexion simplemente no
    podria nombrarlos. Entonces toca crear reflexion_v2.md, no retocar el v1.
    """
    texto = (__import__("pathlib").Path(RAIZ_PROMPTS) / f"{VERSION_PROMPT}.md").read_text(
        encoding="utf-8"
    )
    faltan = [t for t in TIPOS_ALERTA if t not in texto]
    faltan += [a.value for a in TipoDefensa if a.value not in texto]
    assert not faltan, f"el prompt {VERSION_PROMPT} no nombra {faltan}"


def test_la_seccion_usuario_solo_tiene_el_hueco_del_informe():
    """Si tuviera otro `{...}` el `.format()` de reflect.py reventaria o dejaria basura."""
    from sandbox2v1.agents.llm_defender import Plantilla

    p = Plantilla.cargar(VERSION_PROMPT)
    assert "{informe}" in p.usuario
    assert p.usuario.format(informe="XYZ").count("XYZ") == 1
    assert "{" not in p.usuario.replace("{informe}", "")


# --- el informe ----------------------------------------------------------------------


def test_el_informe_dice_lo_que_el_defensor_no_veia():
    inf = informe_de_episodio(ResultadoFalso(), unas_metricas())
    assert "nunca los contuviste: pc-03, srv-web-01" in inf
    assert "no lo contuviste nunca" in inf          # al sigiloso
    assert "turno 4" in inf                          # al ruidoso si
    assert "3 eran falsas" in inf
    assert "pc-04" in inf                            # host con alerta de ruido


def test_el_informe_marca_el_acierto_y_el_falso_positivo():
    inf = informe_de_episodio(ResultadoFalso(), unas_metricas())
    assert "CORRECTO, estaba comprometido por ruidoso" in inf
    assert "FALSO POSITIVO" in inf
    assert "invalida, no se aplico" in inf            # el host inexistente no es un FP


def test_el_informe_agrupa_las_alertas_repetidas():
    inf = informe_de_episodio(ResultadoFalso())
    assert "ALERTA_ESCANEO_RED en pc-01 (usuarios) x2, t1-t2" in inf


def test_el_informe_de_una_derrota_nombra_a_quien_exfiltro():
    inf = informe_de_episodio(
        ResultadoFalso(exfiltracion=True, atacante_exfiltro="sigiloso"), unas_metricas()
    )
    assert "perdiste, el atacante sigiloso" in inf


def test_el_informe_aguanta_un_episodio_sin_fotos():
    """Los 20 episodios de la condicion A se grabaron antes de que existiera la foto."""
    inf = informe_de_episodio(ResultadoFalso(instantaneas=[]), unas_metricas())
    assert "sin las fotos por turno" in inf
    assert "Lo que hiciste" in inf                   # el registro si esta


def test_el_resumen_de_b_es_exactamente_el_informe_de_c():
    """Si difirieran, la ventaja de C podria ser informacion y no reflexion."""
    r, m = ResultadoFalso(), unas_metricas()
    assert resumen_crudo(r, m) == informe_de_episodio(r, m)


def test_los_tipos_vistos_salen_de_la_rama_del_defensor():
    r = ResultadoFalso()
    assert tipos_vistos(r) == {"ALERTA_ESCANEO_RED", "ALERTA_LOGIN_FALLIDO"}
    assert len(alertas_vistas(r)) == 4


# --- la llamada de reflexion ---------------------------------------------------------


def test_una_reflexion_buena_pasa_en_el_primer_intento():
    llamadas = []

    def doble(modelo, mensajes, **kw):
        llamadas.append(mensajes)
        return respuesta(JSON_BUENA)

    res = reflexionar(ResultadoFalso(), unas_metricas(), modelo="m", llamar=doble)
    assert res.valida and res.intentos == 1 and res.motivo is None
    assert res.reflexion.accion_recomendada == "aislar_host"
    assert res.tokens_entrada == 100 and res.tokens_salida == 30
    assert "pc-03" in llamadas[0][1]["content"]      # el informe viaja en el mensaje


def test_una_reflexion_generica_se_reintenta_una_vez_y_se_descarta():
    intentos = []

    def doble(modelo, mensajes, **kw):
        intentos.append(mensajes[1]["content"])
        return respuesta(JSON_GENERICA)

    res = reflexionar(ResultadoFalso(), unas_metricas(), modelo="m", llamar=doble)
    assert not res.valida and res.intentos == 2
    assert "no cita" in res.motivo
    # El segundo intento lleva el motivo del rechazo delante, que es el unico mecanismo
    # de correccion que tiene el modelo.
    assert "se descarto" in intentos[1]
    assert res.tokens_salida == 60                   # se suman los dos intentos


def test_el_reintento_puede_salvar_la_reflexion():
    textos = iter([JSON_GENERICA, JSON_BUENA])

    def doble(modelo, mensajes, **kw):
        return respuesta(next(textos))

    res = reflexionar(ResultadoFalso(), unas_metricas(), modelo="m", llamar=doble)
    assert res.valida and res.intentos == 2 and res.motivo is None


def test_sin_alertas_no_se_gasta_la_llamada():
    """Ninguna reflexion podria citar una señal, asi que pedirla seria tirar tokens."""
    def doble(*a, **kw):
        raise AssertionError("no deberia llamar al modelo")

    res = reflexionar(
        ResultadoFalso(instantaneas=[]), unas_metricas(), modelo="m", llamar=doble
    )
    assert not res.valida and "ninguna alerta" in res.motivo and res.intentos == 0


def test_un_json_roto_tambien_se_descarta_sin_levantar():
    def doble(*a, **kw):
        return respuesta("lo siento, no puedo")

    res = reflexionar(ResultadoFalso(), unas_metricas(), modelo="m", llamar=doble)
    assert not res.valida and res.intentos == 2


def test_la_linea_del_jsonl_lleva_todo_lo_necesario_para_auditar():
    def doble(*a, **kw):
        return respuesta(JSON_BUENA)

    linea = reflexionar(ResultadoFalso(), unas_metricas(), modelo="m", llamar=doble).a_jsonl()
    assert linea["tipo"] == "reflexion" and linea["valida"] is True
    assert linea["version_prompt"] == VERSION_PROMPT and linea["modelo"] == "m"
    assert linea["tipos_del_episodio"] == ["ALERTA_ESCANEO_RED", "ALERTA_LOGIN_FALLIDO"]
    assert linea["reflexion"]["accion_recomendada"] == "aislar_host"
    assert json.dumps(linea)                         # serializable tal cual


def test_pensar_va_apagado_por_defecto():
    """Razonar cuesta ~14x tokens de salida; CLAUDE.md pide una razon medida."""
    visto = {}

    def doble(modelo, mensajes, **kw):
        visto.update(kw)
        return respuesta(JSON_BUENA)

    reflexionar(ResultadoFalso(), unas_metricas(), modelo="m", llamar=doble)
    assert visto["pensar"] is False and visto["formato_json"] is True


# --- la recuperacion -----------------------------------------------------------------


def vec(*v):
    return (list(v) + [0.0] * DIM)[:DIM]


def una_reflexion(leccion="Si ALERTA_ESCANEO_RED en pc-01, entonces aislar_host en pc-01"):
    return Reflexion(
        perfil_atacante_estimado="ruidoso",
        senales_clave=["ALERTA_ESCANEO_RED en pc-01"],
        error_principal="tarde",
        leccion=leccion,
        accion_recomendada="aislar_host",
        confianza=0.6,
    )


@pytest.fixture
def mem(tmp_path):
    with Memoria(tmp_path / "m.sqlite") as m:
        yield m


def sembrar(mem, condicion="memoria_con_reflexion", semilla=0, n=3):
    """n reflexiones distintas en la secuencia, con vectores ortogonales."""
    ids = []
    for i in range(n):
        eid = mem.guardar_episodio(
            condicion=condicion, semilla=semilla, indice_en_secuencia=i,
            metricas=unas_metricas(condicion=condicion, semilla=semilla),
        )
        rid, _ = mem.guardar_reflexion(
            episodio_id=eid, condicion=condicion, semilla=semilla,
            reflexion=una_reflexion(f"Si ALERTA_ESCANEO_RED, entonces aislar_host en pc-0{i}"),
            embedding=vec(*([0.0] * i + [1.0])),
        )
        ids.append(rid)
    return ids


def embeber_fijo(vector):
    def doble(modelo, textos, **kw):
        assert kw.get("tipo_entrada") == "query"
        return [list(vector) for _ in textos]
    return doble


def reordenar_identidad(modelo, consulta, pasajes):
    """El reranker que respeta el orden del coseno. Separa un fallo de orden de un fallo
    de recuperacion: si una prueba falla con este doble, el problema no es el reranker."""
    return [(i, 10.0 - i) for i in range(len(pasajes))]


def test_la_condicion_a_no_recupera_ni_llama_a_nada(mem):
    def explotar(*a, **kw):
        raise AssertionError("la condicion A no debe llamar a ningun modelo")

    r = Recuperador(mem, "sin_memoria", 0, embeber=explotar, reordenar=explotar)
    assert r.activo is False
    assert r.bloque_inicial() == ""
    assert r.al_turno(TURNOS_DE_RECUPERACION[0], [{"tipo": "ALERTA_ESCANEO_RED"}]) is None
    assert r.bloque == "" and r.registro == []


def test_sin_almacen_tampoco_hay_recuperacion():
    r = Recuperador(None, "memoria_con_reflexion", 0)
    assert r.activo is False and r.bloque_inicial() == ""


def test_el_bloque_inicial_no_gasta_ninguna_llamada(mem):
    """El escenario es constante dentro de la secuencia: una consulta semantica en el
    turno 0 no sabria mas que ordenar por evidencia, y costaria dos llamadas."""
    def explotar(*a, **kw):
        raise AssertionError("el turno 0 no debe llamar a ningun modelo")

    sembrar(mem, n=4)
    r = Recuperador(mem, "memoria_con_reflexion", 0, embeber=explotar, reordenar=explotar)
    bloque = r.bloque_inicial()
    assert bloque and len(bloque.strip().splitlines()) <= K_PROMPT + 2
    assert r.registro[0].modo == "evidencia" and r.registro[0].candidatas == 4


def test_una_secuencia_vacia_da_bloque_vacio(mem):
    r = Recuperador(mem, "memoria_con_reflexion", 0)
    assert r.bloque_inicial() == ""


def test_se_recupera_en_los_turnos_previstos_y_no_en_otros(mem):
    sembrar(mem)
    llamadas = []

    def doble(modelo, textos, **kw):
        llamadas.append(textos[0])
        return [vec(1.0)]

    r = Recuperador(mem, "memoria_con_reflexion", 0, embeber=doble,
                    reordenar=reordenar_identidad)
    r.bloque_inicial()
    for turno in range(1, 13):
        r.al_turno(turno, [{"tipo": "ALERTA_ESCANEO_RED", "host": "pc-01"}])
    assert len(llamadas) == len(TURNOS_DE_RECUPERACION)
    assert [x.modo for x in r.registro] == ["evidencia"] + ["similitud+rerank"] * 2
    assert [x.turno for x in r.registro] == [0, *TURNOS_DE_RECUPERACION]


def test_la_recuperacion_queda_registrada_en_la_memoria(mem):
    """Sin esto no se puede atribuir ninguna mejora a una leccion concreta."""
    ids = sembrar(mem)
    eid = mem.episodios("memoria_con_reflexion", 0)[0]["id"]
    r = Recuperador(mem, "memoria_con_reflexion", 0, episodio_id=eid,
                    embeber=embeber_fijo(vec(1.0)), reordenar=reordenar_identidad)
    r.al_turno(TURNOS_DE_RECUPERACION[0], [{"tipo": "ALERTA_ESCANEO_RED", "host": "pc-01"}])
    filas = mem.recuperadas_en(eid)
    assert len(filas) == min(K_PROMPT, len(ids))
    assert filas[0]["turno"] == TURNOS_DE_RECUPERACION[0]
    assert filas[0]["puntaje_similitud"] is not None
    por_id = {f.id: f for f in mem.candidatas("memoria_con_reflexion", 0)}
    assert sum(f.veces_recuperada for f in por_id.values()) == len(filas)


def test_sin_episodio_id_se_registra_en_el_jsonl_pero_no_en_la_tabla(mem):
    sembrar(mem)
    r = Recuperador(mem, "memoria_con_reflexion", 0,
                    embeber=embeber_fijo(vec(1.0)), reordenar=reordenar_identidad)
    r.al_turno(TURNOS_DE_RECUPERACION[0], [{"tipo": "ALERTA_ESCANEO_RED"}])
    assert r.a_jsonl()[-1]["modo"] == "similitud+rerank"
    assert all(f.veces_recuperada == 0 for f in mem.candidatas("memoria_con_reflexion", 0))


def test_volcar_cuelga_las_recuperaciones_de_la_ficha_que_se_crea_despues(mem):
    """El caso normal: se recupera durante el episodio y la ficha se guarda al terminar."""
    sembrar(mem)
    r = Recuperador(mem, "memoria_con_reflexion", 0,
                    embeber=embeber_fijo(vec(1.0)), reordenar=reordenar_identidad)
    r.bloque_inicial()
    r.al_turno(TURNOS_DE_RECUPERACION[0], [])
    eid = mem.guardar_episodio(
        condicion="memoria_con_reflexion", semilla=0, indice_en_secuencia=9,
        metricas=unas_metricas(),
    )
    escritas = r.volcar(eid)
    assert escritas == len(mem.recuperadas_en(eid)) > 0
    assert {f["turno"] for f in mem.recuperadas_en(eid)} == {0, TURNOS_DE_RECUPERACION[0]}
    assert r.volcar(eid) == 0, "volcar dos veces duplicaria las recuperaciones"


def test_volcar_no_escribe_los_fallos(mem):
    sembrar(mem)

    def caerse(*a, **kw):
        raise RuntimeError("502")

    r = Recuperador(mem, "memoria_con_reflexion", 0, embeber=caerse,
                    reordenar=reordenar_identidad)
    r.al_turno(TURNOS_DE_RECUPERACION[0], [])
    eid = mem.guardar_episodio(
        condicion="memoria_con_reflexion", semilla=0, indice_en_secuencia=9,
        metricas=unas_metricas(),
    )
    assert r.volcar(eid) == 0 and mem.recuperadas_en(eid) == []


def test_la_condicion_b_no_vuelca_recuperaciones(mem):
    """La tabla `recuperaciones` es de reflexiones. B recupera resumenes, no lecciones."""
    mem.guardar_episodio(
        condicion="memoria_sin_reflexion", semilla=0, indice_en_secuencia=0,
        metricas=unas_metricas(condicion="memoria_sin_reflexion"),
        resumen="paso esto", embedding_resumen=vec(1.0),
    )
    r = Recuperador(mem, "memoria_sin_reflexion", 0,
                    embeber=embeber_fijo(vec(1.0)), reordenar=reordenar_identidad)
    r.al_turno(TURNOS_DE_RECUPERACION[0], [])
    assert r.volcar("ep_x") == 0


def test_el_reranker_manda_sobre_el_coseno(mem):
    """El coseno trae 20 candidatas; el orden final lo pone el reranker, no la similitud."""
    sembrar(mem, n=3)

    def al_reves(modelo, consulta, pasajes):
        return [(i, float(i)) for i in reversed(range(len(pasajes)))]

    directo = Recuperador(mem, "memoria_con_reflexion", 0,
                          embeber=embeber_fijo(vec(1.0)), reordenar=reordenar_identidad)
    directo.al_turno(3, [])
    invertido = Recuperador(mem, "memoria_con_reflexion", 0,
                            embeber=embeber_fijo(vec(1.0)), reordenar=al_reves)
    invertido.al_turno(3, [])
    assert directo.registro[-1].ids != invertido.registro[-1].ids


def test_un_fallo_del_endpoint_conserva_el_bloque_y_no_levanta(mem):
    sembrar(mem)

    def caerse(*a, **kw):
        raise RuntimeError("502 del endpoint")

    r = Recuperador(mem, "memoria_con_reflexion", 0, embeber=caerse,
                    reordenar=reordenar_identidad)
    antes = r.bloque_inicial()
    assert r.al_turno(TURNOS_DE_RECUPERACION[0], []) is None
    assert r.bloque == antes
    assert r.registro[-1].modo == "fallo" and "502" in r.registro[-1].motivo


def test_un_vector_de_otra_dimension_no_tumba_el_episodio(mem):
    """Pasaria si una corrida cambiara de modelo de embedding a mitad."""
    sembrar(mem)
    r = Recuperador(mem, "memoria_con_reflexion", 0,
                    embeber=embeber_fijo([1.0] * (DIM + 5)), reordenar=reordenar_identidad)
    assert r.al_turno(TURNOS_DE_RECUPERACION[0], []) is None
    assert r.registro[-1].modo == "fallo"


def test_la_condicion_b_recupera_resumenes_y_no_lecciones(mem):
    for i in range(3):
        mem.guardar_episodio(
            condicion="memoria_sin_reflexion", semilla=0, indice_en_secuencia=i,
            metricas=unas_metricas(condicion="memoria_sin_reflexion"),
            resumen=f"episodio {i}: el ruidoso entro por pc-0{i}",
            embedding_resumen=vec(*([0.0] * i + [1.0])),
        )
    r = Recuperador(mem, "memoria_sin_reflexion", 0,
                    embeber=embeber_fijo(vec(1.0)), reordenar=reordenar_identidad)
    bloque = r.al_turno(TURNOS_DE_RECUPERACION[0], [])
    assert "tal como ocurrieron" in bloque and "el ruidoso entro por" in bloque
    assert "confianza" not in bloque                 # eso es formato de leccion, de C


def test_el_bloque_de_c_se_presenta_como_leccion(mem):
    sembrar(mem)
    bloque = Recuperador(mem, "memoria_con_reflexion", 0).bloque_inicial()
    assert "Lecciones que sacaste" in bloque and "confianza" in bloque


def test_el_bloque_de_resumenes_respeta_el_presupuesto():
    filas = [FilaResumen(f"ep{i}", i, "x" * 2000, vec(1.0)) for i in range(5)]
    assert len(bloque_de_resumenes(filas, tope_tokens=100)) < len(
        bloque_de_resumenes(filas, tope_tokens=10_000)
    )


def test_la_consulta_son_las_alertas_y_nada_mas():
    t = texto_de_consulta(5, [{"tipo": "ALERTA_LOGIN_FALLIDO", "host": "srv-db-01",
                               "subred": "servidores", "severidad": "media"}])
    assert "turno 5" in t and "ALERTA_LOGIN_FALLIDO" in t and "srv-db-01" in t
    assert texto_de_consulta(1, []) == "turno 1 | sin alertas"


# --- la envoltura del defensor -------------------------------------------------------


class DefensorDoble:
    nombre = "doble"

    def __init__(self):
        self.bloque_memoria = ""
        self.vistos: list[tuple[int, str]] = []
        self.tokens_entrada = 123
        self.reiniciado = 0

    def actuar(self, obs):
        self.vistos.append((obs.turno, self.bloque_memoria))
        return "accion"

    def reiniciar(self):
        self.reiniciado += 1


class ObsDoble:
    def __init__(self, turno, alertas=()):
        self.turno = turno
        self.alertas = list(alertas)


def test_la_envoltura_refresca_el_bloque_sin_tocar_el_motor(mem):
    sembrar(mem)
    interno = DefensorDoble()
    r = Recuperador(mem, "memoria_con_reflexion", 0,
                    embeber=embeber_fijo(vec(0, 1.0)), reordenar=reordenar_identidad)
    envuelto = DefensorConMemoria(interno, r)
    for turno in (1, 2, 3, 4):
        envuelto.actuar(ObsDoble(turno, [{"tipo": "ALERTA_ESCANEO_RED", "host": "pc-01"}]))
    bloques = [b for _, b in interno.vistos]
    assert all(bloques)                               # memoria desde el turno 1
    assert bloques[0] == bloques[1]                   # turnos 1 y 2: el inicial
    assert bloques[2] != bloques[1]                   # turno 3: refrescado
    assert bloques[3] == bloques[2]                   # turno 4: se conserva


def test_la_envoltura_delega_todo_lo_demas(mem):
    interno = DefensorDoble()
    envuelto = DefensorConMemoria(interno, Recuperador(mem, "sin_memoria", 0))
    assert envuelto.nombre == "doble" and envuelto.tokens_entrada == 123
    envuelto.reiniciar()
    assert interno.reiniciado == 1


def test_asignar_el_bloque_desde_fuera_llega_al_defensor_de_dentro(mem):
    """Trampa facil: con solo __getattr__, la asignacion se quedaria en la envoltura."""
    interno = DefensorDoble()
    envuelto = DefensorConMemoria(interno, Recuperador(mem, "sin_memoria", 0))
    envuelto.bloque_memoria = "LECCIONES"
    assert interno.bloque_memoria == "LECCIONES" and envuelto.bloque_memoria == "LECCIONES"


def test_con_la_condicion_a_la_envoltura_deja_el_bloque_vacio(mem):
    interno = DefensorDoble()
    envuelto = DefensorConMemoria(interno, Recuperador(mem, "sin_memoria", 0))
    envuelto.actuar(ObsDoble(3, [{"tipo": "ALERTA_ESCANEO_RED"}]))
    assert interno.vistos == [(3, "")]
