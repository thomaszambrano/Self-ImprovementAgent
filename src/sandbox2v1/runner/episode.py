"""Corre episodios desde un YAML de experimento y los deja en `runs/` como JSONL.

Un episodio se guarda en su propio archivo con tres clases de linea:

    {"tipo": "cabecera", ...}   una: semilla, modelo exacto, version de prompt, commit
    {"tipo": "turno", ...}      una por accion de cualquier actor, con `datos`
    {"tipo": "llm", ...}        una por llamada al modelo: tokens, intentos, cache
    {"tipo": "estado", ...}     una por turno: la verdad y la vista del defensor, separadas
    {"tipo": "metricas", ...}   una: el resultado ya medido

La cabecera va primero y las metricas al final a proposito: si una corrida se corta a
mitad, el archivo queda sin la linea de metricas y `cargar_metricas()` lo salta. Asi una
corrida incompleta no se puede colar en una tabla, que es lo que pide la skill
`correr-experimento-2v1`.

El orden es siempre secuencial. El endpoint aguanta ~55 llamadas por minuto en serie pero
rechaza dos tercios de 90 llamadas en paralelo, asi que aqui no hay concurrencia.
"""

from __future__ import annotations

import argparse
import json
import signal
import subprocess
import sys
import time
import webbrowser
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Sequence

import yaml
from pydantic import BaseModel, Field

from ..agents.baseline_defenders import DefensorAislaTodo, DefensorPasivo, DefensorPorReglas
from ..agents.llm_client import embed, modelo_de_rol, rerank
from ..agents.llm_defender import DefensorLLM
from ..agents.scripted_attackers import preparar
from ..env.engine import Motor
from ..env.network import Escenario, cargar_escenario
from ..eval.metrics import MetricasEpisodio, medir, resumen, tabla
from ..memory.reflect import reflexionar, resumen_crudo
from ..memory.reflect_v2 import destilar
from ..memory.retrieve import DefensorConMemoria, Recuperador
from ..memory.retrieve_lecciones import RecuperadorDeLecciones
from ..memory.schema import que_guarda, usa_memoria
from ..memory.store import Memoria
from ..memory.store_v2 import MemoriaV2

RAIZ = Path(__file__).resolve().parents[3]
#: Tope de reloj por episodio: red de seguridad contra una conexion que se queda a medias,
#: porque el timeout de httpx no cubre ni eso ni la suma de los 5 reintentos. Un episodio
#: que lo cruce muere sin linea de metricas, se reporta y la corrida sigue con la siguiente
#: semilla. No se le ha visto dispararse: se anadio en la fase 2 por un diagnostico que
#: resulto falso (dos huecos largos en runs/ eran el Mac suspendido, no el endpoint; ver
#: docs/bitacora.md). Contra eso no sirve, porque signal.alarm no avanza mientras el
#: sistema esta suspendido: para una corrida larga, `caffeinate -i`.
LIMITE_EPISODIO_S = 900
DIR_RUNS = RAIZ / "runs"
CONDICIONES = (
    "sin_memoria",
    "memoria_sin_reflexion",
    "memoria_con_reflexion",
    "memoria_con_patron",   # C2, la fase 4b
)

#: La condicion de la fase 4b, escrita una sola vez: cambia el almacen, el recuperador y la
#: llamada de fin de episodio, y tenerla en tres literales sueltos era pedir que uno de los
#: tres se quedara atras.
CONDICION_PATRON = "memoria_con_patron"


class ConfigDefensor(BaseModel):
    tipo: str = "reglas"
    rol: str = "defensor"  # rol de configs/modelos.yaml, solo si tipo == "llm"
    modelo: str | None = None  # gana sobre `rol` si se fija
    version_prompt: str = "defensor_v1"
    pensar: bool = False
    temperatura: float | None = None
    semilla_modelo: int | None = None


class ConfigExperimento(BaseModel):
    nombre: str
    condicion: str = "sin_memoria"
    descripcion: str = ""
    escenario: str | None = None
    agresividad: int | None = 1
    semillas: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    defensor: ConfigDefensor = Field(default_factory=ConfigDefensor)
    # Cuantos episodios seguidos corre cada semilla. Con 1 (el valor de la fase 2) una
    # semilla es un episodio y no hay secuencia que acumular. Con mas de 1, la memoria se
    # acumula DENTRO de la semilla y se tira al pasar a la siguiente.
    episodios_por_secuencia: int = 1
    # Que metrica decide si un episodio salio mejor que la media movil de los 5
    # anteriores, para dar o quitar credito a las lecciones que estaban delante. Menos es
    # mejor en las tres. La fase 2 midio que `falsos_positivos` es la que tiene recorrido.
    metrica_de_credito: str = "falsos_positivos"

    @classmethod
    def cargar(cls, ruta: Path | str) -> "ConfigExperimento":
        ruta = Path(ruta)
        if not ruta.is_absolute():
            ruta = RAIZ / ruta
        if not ruta.exists():
            raise FileNotFoundError(f"no encuentro el experimento en {ruta}")
        cfg = cls.model_validate(yaml.safe_load(ruta.read_text(encoding="utf-8")))
        if cfg.condicion not in CONDICIONES:
            raise ValueError(f"condicion {cfg.condicion!r}; esperaba una de {CONDICIONES}")
        return cfg


def _commit() -> str:
    """El commit con el que se corrio, para que la tabla se pueda rehacer."""
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=RAIZ, capture_output=True, text=True, timeout=5,
        )
        sucio = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=RAIZ, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "desconocido"
    if r.returncode != 0:
        return "desconocido"
    return r.stdout.strip() + ("+sucio" if sucio.stdout.strip() else "")


def construir_defensor(cfg: ConfigDefensor, escenario: Escenario, semilla: int):
    """Fabrica el defensor del episodio. Es el unico sitio donde se elige cual corre."""
    if cfg.tipo == "reglas":
        return DefensorPorReglas(escenario)
    if cfg.tipo == "pasivo":
        return DefensorPasivo()
    if cfg.tipo == "aisla_todo":
        return DefensorAislaTodo(escenario)
    if cfg.tipo == "llm":
        return DefensorLLM(
            cfg.modelo or modelo_de_rol(cfg.rol),
            version_prompt=cfg.version_prompt,
            # Por defecto la semilla del modelo es la del episodio: dos corridas de la
            # misma semilla son comparables, y semillas distintas no comparten muestreo.
            semilla=cfg.semilla_modelo if cfg.semilla_modelo is not None else semilla,
            temperatura=cfg.temperatura,
            pensar=cfg.pensar,
        )
    raise ValueError(f"defensor {cfg.tipo!r} desconocido")


def _modelo_de(cfg: ConfigDefensor) -> str:
    return (cfg.modelo or modelo_de_rol(cfg.rol)) if cfg.tipo == "llm" else ""


def ruta_episodio(
    nombre: str, semilla: int, raiz: Path | None = None, indice: int | None = None
) -> Path:
    """`ep_0007.jsonl` para una semilla de un solo episodio, `ep_0007_03.jsonl` dentro de
    una secuencia. El nombre corto se conserva a proposito: los episodios de la fase 2 que
    ya estan en `runs/` siguen siendo validos y el comando de `replay` no cambia.
    """
    sufijo = "" if indice is None else f"_{indice:02d}"
    return (raiz or DIR_RUNS) / nombre / f"ep_{semilla:04d}{sufijo}.jsonl"


def anexar(ruta: Path, lineas: Iterable[dict]) -> None:
    """Anade lineas al final de un JSONL ya escrito.

    Lo que se reflexiona pasa despues de medir, asi que su linea va despues de la de
    metricas. Eso no rompe la regla de "sin metricas no cuenta": `cargar_metricas` lee
    todas las lineas y la linea de metricas solo existe si el episodio llego al final.
    """
    with ruta.open("a", encoding="utf-8") as f:
        for linea in lineas:
            f.write(json.dumps(linea, ensure_ascii=False) + "\n")


@contextmanager
def _tope_de_reloj(segundos: int, semilla: int):
    """Corta el episodio si pasa de `segundos`. Solo en el hilo principal y en POSIX.

    No usa el timeout de httpx porque ese no cubre una conexion que se queda a medias ni
    la suma de los reintentos: lo que se acota aqui es el episodio entero.
    """
    if segundos <= 0 or not hasattr(signal, "SIGALRM"):
        yield
        return
    try:
        anterior = signal.signal(
            signal.SIGALRM,
            lambda *_: (_ for _ in ()).throw(
                TimeoutError(f"la semilla {semilla} paso de {segundos} s")
            ),
        )
    except ValueError:  # no estamos en el hilo principal
        yield
        return
    signal.alarm(segundos)
    try:
        yield
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, anterior)


@dataclass
class EpisodioCorrido:
    """Lo que un episodio deja al terminar: sus metricas, su traza y su archivo.

    El `resultado` no se escribe en ningun sitio tal cual: lo necesita la reflexion, que
    es el unico momento en que la verdad del episodio cruza la frontera de informacion.
    """

    metricas: MetricasEpisodio
    resultado: Any
    ruta: Path
    defensor: Any


def correr_episodio(
    cfg: ConfigExperimento,
    semilla: int,
    *,
    raiz: Path | None = None,
    bloque_memoria: str = "",
    indice: int | None = None,
    recuperador: Any | None = None,
    limite_s: int = LIMITE_EPISODIO_S,
    al_terminar: Callable[[EpisodioCorrido], None] | None = None,
) -> MetricasEpisodio:
    """Corre una semilla y escribe su JSONL. Devuelve las metricas ya calculadas.

    La memoria entra por una sola puerta y no toca el prompt, el escenario ni los
    atacantes. Hay dos formas de darla, y la diferencia importa:

    - `bloque_memoria`: un texto fijo, el mismo durante todo el episodio. Es lo que usa un
      ablation manual o una prueba.
    - `recuperador`: un `Recuperador`, que elige que lecciones ve el defensor y las cambia
      en los turnos previstos. Es lo que usan B y C.

    `al_terminar` corre **despues** de escribir el JSONL completo, con las metricas ya
    dentro: lo que pase ahi (reflexionar, guardar en memoria) no puede dejar un episodio a
    medias en disco. Es el gancho por el que `correr_secuencia` cierra el bucle.
    """
    base = cargar_escenario(RAIZ / cfg.escenario if cfg.escenario else None)
    esc, atacantes = preparar(base, semilla, cfg.agresividad)
    defensor = construir_defensor(cfg.defensor, esc, semilla)
    if recuperador is not None and recuperador.activo:
        defensor = DefensorConMemoria(defensor, recuperador)
    if bloque_memoria:
        if not hasattr(defensor, "bloque_memoria"):
            raise ValueError(f"el defensor {cfg.defensor.tipo!r} no acepta memoria")
        defensor.bloque_memoria = bloque_memoria
    # Lo que de verdad va a ver el defensor al empezar, ya sea el texto fijo o el bloque
    # que el recuperador compuso sin gastar llamadas. Se guarda ahora porque durante el
    # episodio el bloque cambia.
    bloque_inicial = getattr(defensor, "bloque_memoria", "") or ""

    t0 = time.time()
    with _tope_de_reloj(limite_s, semilla):
        resultado = Motor(esc, semilla, atacantes, defensor).correr()
    segundos = time.time() - t0

    turnos_llm = [t.model_dump(mode="json") for t in getattr(defensor, "turnos", [])]
    telemetria = {
        "tokens_entrada": getattr(defensor, "tokens_entrada", 0),
        "tokens_salida": getattr(defensor, "tokens_salida", 0),
        "errores_de_formato": getattr(defensor, "errores_de_formato", 0),
        "latencia_s": sum(t["latencia_s"] for t in turnos_llm),
        "desde_cache": bool(turnos_llm) and all(t["desde_cache"] for t in turnos_llm),
    }
    metricas = medir(
        resultado,
        indice_en_secuencia=indice or 0,
        condicion=cfg.condicion,
        defensor=getattr(defensor, "nombre", cfg.defensor.tipo),
        modelo=_modelo_de(cfg.defensor),
        version_prompt=cfg.defensor.version_prompt if cfg.defensor.tipo == "llm" else "",
        agresividad=cfg.agresividad if cfg.agresividad is not None else -1,
        telemetria_llm=telemetria,
    )

    ruta = ruta_episodio(cfg.nombre, semilla, raiz, indice)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    cabecera = {
        "tipo": "cabecera",
        "experimento": cfg.nombre,
        "condicion": cfg.condicion,
        "semilla": semilla,
        "indice_en_secuencia": indice or 0,
        "escenario": cfg.escenario or "configs/scenarios/red_10_hosts.yaml",
        "agresividad": cfg.agresividad,
        "defensor": cfg.defensor.model_dump(),
        "modelo": _modelo_de(cfg.defensor),
        # Lo que pidio la configuracion esta arriba; esto es lo que contesto el endpoint.
        # Si no coinciden, la corrida no es reproducible pidiendo el de arriba.
        "modelos_devueltos": sorted(
            {t["modelo_devuelto"] for t in turnos_llm if t.get("modelo_devuelto")}
        ),
        "memoria": bool(bloque_inicial),
        "caracteres_memoria": len(bloque_inicial),
        # Vacio en el experimento. Con contenido solo en la evaluacion de semillas
        # retenidas, y entonces es el dato que hace auditable de donde salio la memoria.
        "semillas_fuente": list(getattr(recuperador, "semillas_fuente", ()) or ()),
        "commit": _commit(),
        "creado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "segundos": round(segundos, 2),
        "motivo_fin": resultado.motivo_fin,
    }
    lineas = [cabecera]
    lineas += [{"tipo": "turno", **e} for e in resultado.registro]
    lineas += [{"tipo": "llm", **t} for t in turnos_llm]
    lineas += [{"tipo": "estado", **i} for i in resultado.instantaneas]
    # Las recuperaciones pasaron durante el episodio, asi que su linea va antes de las
    # metricas. Sin esto no se puede atribuir nada: una mejora sin saber que leccion
    # estaba delante del defensor no es evidencia de que la memoria sirviera.
    if recuperador is not None:
        lineas += recuperador.a_jsonl()
    lineas.append({"tipo": "metricas", **metricas.model_dump(mode="json")})
    with ruta.open("w", encoding="utf-8") as f:
        for linea in lineas:
            f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    if al_terminar is not None:
        al_terminar(EpisodioCorrido(metricas, resultado, ruta, defensor))
    return metricas


def _corto_csv(ruta: Path) -> str:
    """La ruta del CSV relativa al repositorio, para que el aviso sea copiable."""
    try:
        return str(ruta.relative_to(RAIZ))
    except ValueError:
        return str(ruta)


def cargar_metricas(nombre: str, raiz: Path | None = None) -> list[MetricasEpisodio]:
    """Lee las metricas de los episodios completos de un experimento.

    Un archivo sin linea de metricas es una corrida que se corto: se salta en silencio
    aqui y se reporta en `correr_experimento`, nunca se promedia a medias.
    """
    directorio = (raiz or DIR_RUNS) / nombre
    if not directorio.exists():
        return []
    filas = []
    for ruta in sorted(directorio.glob("ep_*.jsonl")):
        for linea in ruta.read_text(encoding="utf-8").splitlines():
            if not linea.strip():
                continue
            d = json.loads(linea)
            if d.get("tipo") == "metricas":
                filas.append(MetricasEpisodio.model_validate({k: v for k, v in d.items() if k != "tipo"}))
    return filas


def _imprimir(m: MetricasEpisodio, *, con_indice: bool) -> None:
    det = "/".join(str(m.turno_deteccion.get(a) or "--") for a in ("sigiloso", "ruidoso"))
    etiqueta = f"semilla {m.semilla:3d}" + (f" ep {m.indice_en_secuencia:2d}" if con_indice else "")
    print(
        f"  {etiqueta}  {'gana' if m.defensor_gana else 'PIERDE':6s}  "
        f"t={m.turnos:2d}  compr={m.hosts_comprometidos}  fp={m.falsos_positivos}  "
        f"det={det}  errJSON={m.errores_de_formato}  "
        f"tok={m.tokens_entrada}/{m.tokens_salida}",
        flush=True,
    )


def _cerrar_episodio(
    cfg: ConfigExperimento,
    ep: EpisodioCorrido,
    *,
    memoria: Memoria,
    recuperador: Recuperador | None,
    indice: int,
    media_previa: float | None,
    embeber: Callable[..., list[list[float]]] = embed,
    reflexionar_con: Callable[..., Any] = reflexionar,
    destilar_con: Callable[..., Any] = destilar,
    verboso: bool = True,
) -> None:
    """Todo lo que pasa entre un episodio y el siguiente. Aqui vive la fase 3 entera.

    El orden no es decorativo:

    1. Se destila el episodio. En C eso es una llamada que pide la leccion y la valida;
       en B es el mismo informe sin destilar. Es el unico cruce de la frontera.
    2. Se embebe el texto como `passage` (no como `query`): lo que se guarda se va a
       buscar despues desde una consulta, y el endpoint distingue los dos papeles.
    3. Se guarda la ficha del episodio, luego la leccion, y solo entonces se vuelcan las
       recuperaciones: cuelgan de la ficha, que hasta ahora no existia.
    4. Se da credito al grupo de lecciones que estuvo delante del defensor, comparando
       contra la media movil de **antes** de este episodio, que ya venia calculada.
    """
    que = que_guarda(cfg.condicion)
    semilla = ep.metricas.semilla
    texto = ""
    pasaje = ""
    reflexion = None

    leccion = None
    discriminacion = None

    if que == "patron":
        # C2. La diferencia con C no es el informe —es el mismo— sino que aqui la leccion
        # se mide antes de guardarse, y la medicion se escribe en el JSONL aunque la
        # leccion se caiga: es lo que permite contar despues por que se cayeron.
        res = destilar_con(
            ep.resultado, ep.metricas, indice=indice,
            modelo=_modelo_de(cfg.defensor) or None,
            semilla=cfg.defensor.semilla_modelo if cfg.defensor.semilla_modelo is not None else semilla,
            temperatura=cfg.defensor.temperatura,
        )
        anexar(ep.ruta, [res.a_jsonl()])
        if res.valida:
            leccion = res.leccion
            discriminacion = res.discriminacion
            pasaje = leccion.texto_a_embeber()
        elif verboso:
            print(f"    sin leccion: {res.motivo}"[:200], flush=True)
    elif que == "reflexion":
        res = reflexionar_con(
            ep.resultado, ep.metricas, indice=indice,
            modelo=_modelo_de(cfg.defensor) or None,
            semilla=cfg.defensor.semilla_modelo if cfg.defensor.semilla_modelo is not None else semilla,
            temperatura=cfg.defensor.temperatura,
        )
        anexar(ep.ruta, [res.a_jsonl()])
        if res.valida:
            reflexion = res.reflexion
            pasaje = reflexion.texto_a_embeber()
        elif verboso:
            print(f"    sin leccion: {res.motivo}"[:200], flush=True)
    else:
        # La condicion B guarda el informe crudo y lo busca por su propio texto.
        texto = resumen_crudo(ep.resultado, ep.metricas, indice=indice)
        pasaje = texto

    vector: list[float] | None = None
    if pasaje:
        try:
            vector = embeber(modelo_de_rol("embed"), [pasaje], tipo_entrada="passage")[0]
        except Exception as e:  # noqa: BLE001
            # Sin vector no se puede recuperar, pero la ficha del episodio si se guarda:
            # la curva de mejora y la media movil no dependen del embedding.
            #
            # El aviso sale aunque `verboso` sea falso, y es deliberado: si habia una
            # leccion o una reflexion valida, este fallo la tira entera. El JSONL la deja
            # escrita como valida y la base se queda sin ella, asi que el unico rastro
            # seria un `recuperacion` con `candidatas: 0` en el episodio siguiente. Lo
            # encontro `docs/prevuelo_c2.py`; callarlo cuesta una semilla.
            print(
                f"    AVISO: embedding fallido, {'la leccion se pierde' if (leccion is not None or reflexion is not None) else 'sin recuperacion'}"
                f": {type(e).__name__}: {e}"[:300],
                file=sys.stderr,
                flush=True,
            )

    try:
        relativa = str(ep.ruta.relative_to(ep.ruta.parents[1]))
    except ValueError:
        relativa = str(ep.ruta)
    eid = memoria.guardar_episodio(
        condicion=cfg.condicion,
        semilla=semilla,
        indice_en_secuencia=indice,
        metricas=ep.metricas,
        resumen=texto if vector is not None else "",
        embedding_resumen=vector if texto else None,
        ruta_jsonl=relativa,
    )
    if leccion is not None and vector is not None:
        lid, fusionada = memoria.guardar_leccion(
            episodio_id=eid, condicion=cfg.condicion, semilla=semilla,
            leccion=leccion, discriminacion=discriminacion.a_json() if discriminacion else None,
            embedding=vector,
        )
        anexar(ep.ruta, [{
            "tipo": "memoria", "episodio_id": eid, "reflexion_id": lid,
            "fusionada": fusionada,
        }])
    if reflexion is not None and vector is not None:
        rid, fusionada = memoria.guardar_reflexion(
            episodio_id=eid, condicion=cfg.condicion, semilla=semilla,
            reflexion=reflexion, embedding=vector,
        )
        anexar(ep.ruta, [{
            "tipo": "memoria", "episodio_id": eid, "reflexion_id": rid,
            "fusionada": fusionada,
        }])

    if recuperador is not None:
        recuperador.volcar(eid)

    if que == "patron":
        # El credito de C2 no usa `media_previa` ni `metrica_de_credito`: son cuatro ejes a
        # la vez y la referencia es el episodio 0 de la propia semilla, que `MemoriaV2`
        # busca sola. Se archiva lo que empeora **cualquier** eje de forma repetida.
        det = dict(getattr(ep.metricas, "turno_deteccion", {}) or {})
        memoria.acreditar_ejes(eid, valores={
            "deteccion_sigiloso": det.get("sigiloso"),
            "deteccion_ruidoso": det.get("ruidoso"),
            "hosts_comprometidos": ep.metricas.hosts_comprometidos,
            "falsos_positivos": ep.metricas.falsos_positivos,
        })
        for lid, eje in memoria.archivar_daninas(cfg.condicion, semilla):
            if verboso:
                print(f"    leccion {lid} archivada: empeora {eje}", flush=True)
        return

    if media_previa is not None:
        actual = getattr(ep.metricas, cfg.metrica_de_credito)
        # Menos es mejor en las tres metricas de credito. Empatar cuenta como util: la
        # alternativa (exigir mejora estricta) castiga las lecciones de una secuencia que
        # ya esta en su suelo, que es justo donde no se puede mejorar.
        memoria.acreditar(eid, util=actual <= media_previa)
    memoria.archivar_inutiles(cfg.condicion, semilla)


def correr_secuencia(
    cfg: ConfigExperimento,
    semilla: int,
    *,
    raiz: Path | None = None,
    episodios: int | None = None,
    memoria: Memoria | None = None,
    verboso: bool = True,
    limite_s: int = LIMITE_EPISODIO_S,
    embeber: Callable[..., list[list[float]]] = embed,
    reordenar: Callable[..., list[tuple[int, float]]] = rerank,
    reflexionar_con: Callable[..., Any] = reflexionar,
    destilar_con: Callable[..., Any] = destilar,
) -> list[MetricasEpisodio]:
    """Corre los episodios de **una** semilla en orden, acumulando memoria entre ellos.

    La memoria vive dentro de la secuencia: se abre aqui y nunca se comparte con otra
    semilla ni con otra condicion, que es lo que pide CLAUDE.md. En la condicion A no se
    abre ningun almacen, asi que no hay ni ruta por la que algo pudiera filtrarse.
    """
    n = episodios if episodios is not None else max(1, cfg.episodios_por_secuencia)
    usa = usa_memoria(cfg.condicion)
    propia = usa and memoria is None
    # C2 abre `MemoriaV2`, que es `Memoria` mas las tablas de `schema_v2.py`. Que sea una
    # subclase y no un almacen aparte es lo que deja compartir la tabla de episodios: la
    # ficha del episodio es la misma en las cuatro condiciones, y la referencia del credito
    # por ejes sale justamente de ahi.
    Clase = MemoriaV2 if cfg.condicion == CONDICION_PATRON else Memoria
    mem = Clase.de_experimento(cfg.nombre, raiz) if propia else (memoria if usa else None)
    filas: list[MetricasEpisodio] = []

    with (mem if propia and mem is not None else nullcontext()):
        for i in range(n):
            # Con un solo episodio el archivo mantiene el nombre corto de la fase 2, asi
            # que lo que ya hay en runs/ sigue siendo legible con el mismo comando.
            indice_archivo = None if n == 1 else i
            ClaseRec = (
                RecuperadorDeLecciones if cfg.condicion == CONDICION_PATRON else Recuperador
            )
            rec = (
                ClaseRec(mem, cfg.condicion, semilla, embeber=embeber, reordenar=reordenar)
                if mem is not None else None
            )
            # La media movil se calcula ANTES de guardar este episodio: si no, el episodio
            # se compararia contra una media que ya se incluye a si mismo.
            media = (
                mem.media_movil(cfg.condicion, semilla, cfg.metrica_de_credito)
                if mem is not None else None
            )

            def cerrar(ep: EpisodioCorrido, _i: int = i, _media: float | None = media,
                       _rec: Recuperador | None = rec) -> None:
                if mem is None:
                    return
                _cerrar_episodio(
                    cfg, ep, memoria=mem, recuperador=_rec, indice=_i,
                    media_previa=_media, embeber=embeber,
                    reflexionar_con=reflexionar_con, destilar_con=destilar_con,
                    verboso=verboso,
                )

            try:
                m = correr_episodio(
                    cfg, semilla, raiz=raiz, indice=indice_archivo, recuperador=rec,
                    limite_s=limite_s, al_terminar=cerrar if mem is not None else None,
                )
            except Exception as e:  # noqa: BLE001
                # Un fallo de transporte (timeout, corte del endpoint) tumba este
                # episodio, no la secuencia. El JSONL queda sin su linea de metricas, asi
                # que no se puede colar en ninguna tabla, y se reporta al final.
                if verboso:
                    print(f"  semilla {semilla:3d} ep {i:2d}  FALLO: "
                          f"{type(e).__name__}: {e}"[:200], flush=True)
                continue
            filas.append(m)
            if verboso:
                _imprimir(m, con_indice=n > 1)
    return filas


def episodios_ya_en_disco(nombre: str, semilla: int, raiz: Path | None = None) -> list[Path]:
    """Los JSONL que ya existen para esa semilla, con o sin indice de secuencia."""
    directorio = (raiz or DIR_RUNS) / nombre
    if not directorio.exists():
        return []
    return sorted(directorio.glob(f"ep_{semilla:04d}.jsonl")) + sorted(
        directorio.glob(f"ep_{semilla:04d}_*.jsonl")
    )


def limpiar_secuencia(
    cfg: ConfigExperimento, semilla: int, raiz: Path | None = None, *, verboso: bool = True
) -> None:
    """Borra lo de una semilla antes de volver a correrla: JSONL y filas de memoria.

    Repetir una corrida sin esto es la contaminacion mas silenciosa que tiene el diseno:
    la SQLite vive en `runs/<nombre>/memoria.sqlite` y persiste entre corridas, asi que
    los episodios de la segunda vuelta recuperan lecciones de la primera y el episodio 0,
    que deberia empezar con la memoria vacia, ya no lo hace. Nada falla; la comparacion
    simplemente deja de medir lo que dice medir.

    Solo se llama cuando quien corre lo pide por su nombre (`--rehacer`), y dice en voz
    alta que borro.
    """
    archivos = episodios_ya_en_disco(cfg.nombre, semilla, raiz)
    for a in archivos:
        a.unlink()
    borradas = {}
    sqlite = (raiz or DIR_RUNS) / cfg.nombre / "memoria.sqlite"
    if usa_memoria(cfg.condicion) and sqlite.exists():
        # En C2 tiene que abrirse `MemoriaV2`: su `olvidar` es el que borra tambien las
        # lecciones y sus creditos. Con la clase base, `--rehacer` dejaria vivas las
        # lecciones de la corrida anterior y los episodios nuevos las recuperarian, sin que
        # nada fallase.
        Clase = MemoriaV2 if cfg.condicion == CONDICION_PATRON else Memoria
        with Clase(sqlite) as mem:
            borradas = mem.olvidar(cfg.condicion, semilla)
    if verboso and (archivos or any(borradas.values())):
        detalle = ", ".join(f"{v} {k}" for k, v in borradas.items() if v)
        print(f"  semilla {semilla:3d}  rehacer: {len(archivos)} JSONL borrados"
              + (f" y en memoria {detalle}" if detalle else ""), flush=True)


def _exigir_limpio(
    cfg: ConfigExperimento, semillas: Sequence[int], raiz: Path | None, *, rehacer: bool,
    verboso: bool = True,
) -> None:
    """Se niega a correr encima de una corrida anterior, salvo que se pida rehacerla."""
    if rehacer:
        for s in semillas:
            limpiar_secuencia(cfg, s, raiz, verboso=verboso)
        return
    sucias = [s for s in semillas if episodios_ya_en_disco(cfg.nombre, s, raiz)]
    if sucias:
        raise FileExistsError(
            f"{cfg.nombre} ya tiene episodios de las semillas {sucias}. Correr encima "
            "sobrescribe los JSONL y deja que la memoria de la corrida anterior se cuele "
            "en la nueva. Pasa --rehacer para borrarlos antes, o usa otro nombre."
        )


def correr_retenidas(
    cfg: ConfigExperimento,
    semillas: Sequence[int],
    *,
    memoria_de: str | None = None,
    raiz: Path | None = None,
    verboso: bool = True,
    limite_s: int = LIMITE_EPISODIO_S,
    embeber: Callable[..., list[list[float]]] = embed,
    reordenar: Callable[..., list[tuple[int, float]]] = rerank,
    rehacer: bool = False,
) -> list[MetricasEpisodio]:
    """Evalua la memoria ya entrenada en semillas que nunca la generaron (fase 4, paso 2).

    Esta es la prueba de generalizacion, y es la unica respuesta al riesgo de que C este
    memorizando una trayectoria en vez de aprendiendo a defender: dentro de una semilla
    los 10 episodios corren el mismo escenario con los mismos guiones, asi que mejorar
    ahi se explica igual de bien por memorizacion. Aqui el escenario es nuevo.

    Tres reglas, y las tres importan:

    - **No escribe nada.** No hay `al_terminar`, asi que no se reflexiona, no se guarda
      ficha, no se reparte credito y no se archiva. La memoria entrenada queda intacta y
      el orden de las semillas de prueba no cambia el resultado.
    - **Lee de las semillas de entrenamiento**, que es la unica vez que la memoria cruza
      semillas. Es explicito, es de solo lectura y queda registrado en el JSONL.
    - **Escribe en otro directorio**, `<nombre>_retenidas`, para que estos episodios no
      se promedien nunca con los de entrenamiento: son otra poblacion.

    En la condicion A no hay memoria que evaluar, asi que estos episodios son los mismos
    que los de entrenamiento y sirven de referencia: es el punto de comparacion contra el
    que se mide si B o C transfieren algo.
    """
    origen = memoria_de or cfg.nombre
    destino = cfg.model_copy(update={"nombre": f"{cfg.nombre}_retenidas"})
    _exigir_limpio(destino, list(semillas), raiz, rehacer=rehacer, verboso=verboso)
    usa = usa_memoria(cfg.condicion)
    Clase = MemoriaV2 if cfg.condicion == CONDICION_PATRON else Memoria
    mem = Clase.de_experimento(origen, raiz) if usa else None
    filas: list[MetricasEpisodio] = []

    with (mem if mem is not None else nullcontext()):
        fuente = mem.semillas(cfg.condicion) if mem is not None else []
        if usa and not fuente:
            raise ValueError(
                f"la memoria de {origen!r} no tiene episodios de {cfg.condicion!r}: "
                "corre primero el entrenamiento"
            )
        solapan = sorted(set(fuente) & set(semillas))
        if solapan:
            raise ValueError(
                f"las semillas {solapan} ya estan en la memoria de {origen!r}: "
                "una semilla retenida tiene que ser nueva o la prueba no mide nada"
            )
        if verboso and usa:
            print(f"memoria de {origen} · semillas de entrenamiento {fuente}", flush=True)
        for semilla in semillas:
            ClaseRec = (
                RecuperadorDeLecciones if cfg.condicion == CONDICION_PATRON else Recuperador
            )
            rec = (
                ClaseRec(mem, cfg.condicion, semilla, semillas_fuente=fuente,
                         embeber=embeber, reordenar=reordenar)
                if mem is not None else None
            )
            try:
                m = correr_episodio(
                    destino, semilla, raiz=raiz, recuperador=rec, limite_s=limite_s,
                )
            except Exception as e:  # noqa: BLE001
                if verboso:
                    print(f"  semilla {semilla:3d}  FALLO: {type(e).__name__}: {e}"[:200],
                          flush=True)
                continue
            filas.append(m)
            if verboso:
                _imprimir(m, con_indice=False)
    return filas


def correr_experimento(
    cfg: ConfigExperimento,
    *,
    semillas: Iterable[int] | None = None,
    raiz: Path | None = None,
    episodios: int | None = None,
    verboso: bool = True,
    limite_s: int = LIMITE_EPISODIO_S,
    rehacer: bool = False,
) -> list[MetricasEpisodio]:
    """Corre las semillas en orden y en serie, cada una con su propia secuencia.

    El orden es siempre secuencial: el endpoint rechaza dos tercios de las llamadas en
    paralelo (ver el encabezado del modulo), asi que aqui no hay concurrencia ni la habra.
    """
    lista = list(semillas) if semillas is not None else list(cfg.semillas)
    # Antes de la primera llamada: o esta limpio, o se limpia porque lo pidieron. Nunca
    # a medias, para que un fallo aqui no deje media corrida vieja y media nueva.
    _exigir_limpio(cfg, lista, raiz, rehacer=rehacer, verboso=verboso)
    filas: list[MetricasEpisodio] = []
    for s in lista:
        try:
            filas += correr_secuencia(
                cfg, s, raiz=raiz, episodios=episodios, verboso=verboso, limite_s=limite_s,
            )
        except Exception as e:  # noqa: BLE001
            # Aqui solo llega lo que no es el episodio en si: abrir el almacen, por
            # ejemplo. La semilla entera se reporta y la corrida sigue.
            if verboso:
                print(f"  semilla {s:3d}  FALLO: {type(e).__name__}: {e}"[:200], flush=True)
            continue
    return filas


def _abrir_visores(jsonl: Iterable[Path]) -> None:
    """Genera el visor de cada episodio corrido y abre el primero en el navegador.

    La importacion va aqui dentro a proposito: correr un experimento no debe depender
    del modulo de visualizacion, y asi un fallo del visor no tumba una corrida que ya
    esta grabada en disco.
    """
    from ..eval.replay import construir

    rutas = []
    for ruta in jsonl:
        try:
            rutas.append(construir(ruta))
        except Exception as e:  # noqa: BLE001
            print(f"  {ruta.name}  visor no generado: {type(e).__name__}: {e}"[:200])
    if not rutas:
        return
    print(f"\nvisores: {rutas[0].parent}  ({len(rutas)} episodios)")
    webbrowser.open(rutas[0].resolve().as_uri())


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Corre un experimento del sandbox 2v1.")
    p.add_argument("--config", required=True, help="YAML de configs/experiments/")
    p.add_argument("--seed", type=int, action="append", dest="semillas",
                   help="semilla concreta; repetible. Por defecto, las del YAML")
    p.add_argument("--runs", default=None, help="raiz de salida (por defecto runs/)")
    p.add_argument("--episodios", type=int, default=None,
                   help="episodios seguidos por semilla; manda sobre el YAML")
    p.add_argument("--limite-episodio", type=int, default=LIMITE_EPISODIO_S,
                   dest="limite", help="segundos de reloj por episodio; 0 lo desactiva")
    p.add_argument("--tabla", action="store_true",
                   help="no corre nada: rehace la tabla desde los JSONL que ya estan en runs/")
    p.add_argument("--desde-csv", action="store_true",
                   help="con --tabla: lee docs/datos/episodios.csv en vez de runs/, para "
                        "rehacer el estudio sin tener las corridas (un clon limpio no las tiene)")
    p.add_argument("--comparar", action="append", default=None,
                   help="otro experimento a poner en la misma tabla; repetible")
    p.add_argument("--ver", action="store_true",
                   help="al acabar, genera el visor HTML de cada episodio y abre el primero")
    p.add_argument("--retenidas", type=int, action="append", default=None,
                   help="evalua la memoria ya entrenada en esta semilla nueva, sin "
                        "escribir nada; repetible. Sale en runs/<nombre>_retenidas/")
    p.add_argument("--memoria-de", default=None, dest="memoria_de",
                   help="experimento del que leer la memoria entrenada (con --retenidas)")
    p.add_argument("--prueba", action="store_true",
                   help="con --tabla y --comparar: prueba de permutacion de signos "
                        "emparejada por semilla entre las condiciones")
    p.add_argument("--desde", type=int, default=0,
                   help="con --prueba: descarta los primeros N episodios de cada "
                        "secuencia (en C el episodio 0 corre con la memoria vacia)")
    p.add_argument("--rehacer", action="store_true",
                   help="BORRA los JSONL y la memoria de esas semillas antes de correr. "
                        "Sin esto, correr sobre un experimento que ya tiene episodios "
                        "falla, para que la memoria vieja no se cuele en la corrida nueva")
    args = p.parse_args(argv)

    cfg = ConfigExperimento.cargar(args.config)
    raiz = Path(args.runs) if args.runs else None
    semillas = args.semillas or cfg.semillas

    if args.tabla:
        # Rehacer la tabla sin volver a correr es la prueba de que los JSONL bastan:
        # ningun numero de la bitacora sale de otro sitio.
        # `--desde-csv` lee el extracto commiteado. Da exactamente lo mismo que `runs/`
        # —`tests/test_export.py` lo comprueba resumen a resumen— y es el unico camino para
        # quien clona el repositorio, porque `runs/` esta en `.gitignore`.
        if args.desde_csv:
            from ..eval.export import CSV, metricas_de_csv
            cargar = lambda n, _r: metricas_de_csv(n)  # noqa: E731
            donde = _corto_csv(CSV)
        else:
            cargar = cargar_metricas
            donde = "runs/"
        resumenes = []
        for nombre in [cfg.nombre] + list(args.comparar or []):
            filas = cargar(nombre, raiz)
            if not filas:
                print(f"{nombre}: sin episodios completos en {donde}, se omite")
                continue
            r = resumen(filas)
            r["condicion"] = nombre
            resumenes.append(r)
        if not resumenes:
            raise SystemExit(
                "no hay ningun episodio completo que tabular"
                + ("" if args.desde_csv else
                   "\n(si clonaste el repositorio, `runs/` no viene: prueba --tabla --desde-csv)")
            )
        print(tabla(resumenes))
        for r in resumenes:
            print(f"\n{r['condicion']}: semillas {r['semillas']}"
                  f" · modelo {r['modelo'] or '(sin LLM)'}"
                  f" · prompt {r['version_prompt'] or '--'}"
                  f" · agresividad {r['agresividad']}")
        if args.prueba and len(resumenes) > 1:
            from ..eval.stats import comparar, tabla as tabla_prueba

            por_condicion = {
                nombre: cargar(nombre, raiz)
                for nombre in [cfg.nombre] + list(args.comparar or [])
            }
            por_condicion = {k: v for k, v in por_condicion.items() if v}
            print()
            # La principal del protocolo va primera a proposito: las otras dos son
            # secundarias y se leen como contexto, no como resultado.
            for metrica in ("deteccion_sigiloso_censurada", "falsos_positivos",
                            "hosts_comprometidos"):
                print(tabla_prueba(comparar(por_condicion, metrica, desde=args.desde)))
                print()
        elif args.prueba:
            print("\nla prueba necesita al menos dos condiciones: usa --comparar")
        return
    if args.retenidas:
        print(f"{cfg.nombre}_retenidas · {cfg.condicion} · "
              f"{_modelo_de(cfg.defensor)} · semillas retenidas {args.retenidas} · "
              "no escribe memoria", flush=True)
        t0 = time.time()
        filas = correr_retenidas(
            cfg, args.retenidas, memoria_de=args.memoria_de, raiz=raiz,
            limite_s=args.limite, rehacer=args.rehacer,
        )
        if not filas:
            raise SystemExit("ningun episodio retenido salio completo")
        print(f"\n{tabla([resumen(filas)])}\n\n{time.time() - t0:.1f} s · "
              f"{(raiz or DIR_RUNS) / (cfg.nombre + '_retenidas')}")
        if len(filas) < len(args.retenidas):
            print(f"ATENCION: salieron {len(filas)} de {len(args.retenidas)} episodios")
        return

    n = args.episodios if args.episodios is not None else max(1, cfg.episodios_por_secuencia)
    print(f"{cfg.nombre} · {cfg.condicion} · defensor {cfg.defensor.tipo} "
          f"{_modelo_de(cfg.defensor)} · agresividad {cfg.agresividad} · "
          f"semillas {semillas}"
          + (f" × {n} episodios" if n > 1 else ""), flush=True)

    t0 = time.time()
    filas = correr_experimento(
        cfg, semillas=semillas, raiz=raiz, episodios=n, limite_s=args.limite,
        rehacer=args.rehacer,
    )
    esperados = len(semillas) * n
    r = resumen(filas)
    print(f"\n{tabla([r])}\n\n{time.time() - t0:.1f} s · "
          f"{(raiz or DIR_RUNS) / cfg.nombre}")
    if len(filas) < esperados:
        faltan = sorted(set(semillas) - {f.semilla for f in filas})
        print(f"ATENCION: salieron {len(filas)} de {esperados} episodios; "
              f"la tabla solo incluye los completos"
              + (f" (semillas sin ningun episodio: {faltan})" if faltan else ""))
    if args.ver:
        _abrir_visores(
            ruta_episodio(cfg.nombre, f.semilla, raiz,
                          None if n == 1 else f.indice_en_secuencia)
            for f in filas
        )


if __name__ == "__main__":
    main()
