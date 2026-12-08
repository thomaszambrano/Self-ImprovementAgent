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
import time
import webbrowser
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable

import yaml
from pydantic import BaseModel, Field

from ..agents.baseline_defenders import DefensorAislaTodo, DefensorPasivo, DefensorPorReglas
from ..agents.llm_client import modelo_de_rol
from ..agents.llm_defender import DefensorLLM
from ..agents.scripted_attackers import preparar
from ..env.engine import Motor
from ..env.network import Escenario, cargar_escenario
from ..eval.metrics import MetricasEpisodio, medir, resumen, tabla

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
CONDICIONES = ("sin_memoria", "memoria_sin_reflexion", "memoria_con_reflexion")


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


def ruta_episodio(nombre: str, semilla: int, raiz: Path | None = None) -> Path:
    return (raiz or DIR_RUNS) / nombre / f"ep_{semilla:04d}.jsonl"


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


def correr_episodio(
    cfg: ConfigExperimento,
    semilla: int,
    *,
    raiz: Path | None = None,
    bloque_memoria: str = "",
    limite_s: int = LIMITE_EPISODIO_S,
) -> MetricasEpisodio:
    """Corre una semilla y escribe su JSONL. Devuelve las metricas ya calculadas.

    `bloque_memoria` es lo unico que cambiara entre A, B y C en la fase 3: entra aqui y
    va directo al defensor, sin tocar el prompt ni el escenario ni los atacantes.
    """
    base = cargar_escenario(RAIZ / cfg.escenario if cfg.escenario else None)
    esc, atacantes = preparar(base, semilla, cfg.agresividad)
    defensor = construir_defensor(cfg.defensor, esc, semilla)
    if bloque_memoria:
        if not hasattr(defensor, "bloque_memoria"):
            raise ValueError(f"el defensor {cfg.defensor.tipo!r} no acepta memoria")
        defensor.bloque_memoria = bloque_memoria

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
        condicion=cfg.condicion,
        defensor=getattr(defensor, "nombre", cfg.defensor.tipo),
        modelo=_modelo_de(cfg.defensor),
        version_prompt=cfg.defensor.version_prompt if cfg.defensor.tipo == "llm" else "",
        agresividad=cfg.agresividad if cfg.agresividad is not None else -1,
        telemetria_llm=telemetria,
    )

    ruta = ruta_episodio(cfg.nombre, semilla, raiz)
    ruta.parent.mkdir(parents=True, exist_ok=True)
    cabecera = {
        "tipo": "cabecera",
        "experimento": cfg.nombre,
        "condicion": cfg.condicion,
        "semilla": semilla,
        "escenario": cfg.escenario or "configs/scenarios/red_10_hosts.yaml",
        "agresividad": cfg.agresividad,
        "defensor": cfg.defensor.model_dump(),
        "modelo": _modelo_de(cfg.defensor),
        "memoria": bool(bloque_memoria),
        "caracteres_memoria": len(bloque_memoria),
        "commit": _commit(),
        "creado": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "segundos": round(segundos, 2),
        "motivo_fin": resultado.motivo_fin,
    }
    lineas = [cabecera]
    lineas += [{"tipo": "turno", **e} for e in resultado.registro]
    lineas += [{"tipo": "llm", **t} for t in turnos_llm]
    lineas += [{"tipo": "estado", **i} for i in resultado.instantaneas]
    lineas.append({"tipo": "metricas", **metricas.model_dump(mode="json")})
    with ruta.open("w", encoding="utf-8") as f:
        for linea in lineas:
            f.write(json.dumps(linea, ensure_ascii=False) + "\n")
    return metricas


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


def correr_experimento(
    cfg: ConfigExperimento,
    *,
    semillas: Iterable[int] | None = None,
    raiz: Path | None = None,
    memoria: Callable[[int], str] | None = None,
    verboso: bool = True,
    limite_s: int = LIMITE_EPISODIO_S,
) -> list[MetricasEpisodio]:
    """Corre las semillas en orden y en serie. `memoria` la usara la fase 3."""
    lista = list(semillas) if semillas is not None else list(cfg.semillas)
    filas: list[MetricasEpisodio] = []
    for s in lista:
        try:
            m = correr_episodio(
                cfg, s, raiz=raiz, bloque_memoria=memoria(s) if memoria else "",
                limite_s=limite_s,
            )
        except Exception as e:  # noqa: BLE001
            # Un fallo de transporte (timeout, corte del endpoint) tumba este episodio,
            # no la corrida entera. El JSONL queda sin su linea de metricas, asi que la
            # semilla no se puede colar en ninguna tabla, y se reporta al final.
            if verboso:
                print(f"  semilla {s:3d}  FALLO: {type(e).__name__}: {e}"[:200], flush=True)
            continue
        filas.append(m)
        if verboso:
            det = "/".join(
                str(m.turno_deteccion.get(a) or "--") for a in ("sigiloso", "ruidoso")
            )
            print(
                f"  semilla {s:3d}  {'gana' if m.defensor_gana else 'PIERDE':6s}  "
                f"t={m.turnos:2d}  compr={m.hosts_comprometidos}  fp={m.falsos_positivos}  "
                f"det={det}  errJSON={m.errores_de_formato}  "
                f"tok={m.tokens_entrada}/{m.tokens_salida}",
                flush=True,
            )
    return filas


def _abrir_visores(nombre: str, semillas: list[int], raiz: Path | None) -> None:
    """Genera el visor de cada episodio corrido y abre el primero en el navegador.

    La importacion va aqui dentro a proposito: correr un experimento no debe depender
    del modulo de visualizacion, y asi un fallo del visor no tumba una corrida que ya
    esta grabada en disco.
    """
    from ..eval.replay import construir

    rutas = []
    for s in semillas:
        try:
            rutas.append(construir(ruta_episodio(nombre, s, raiz)))
        except Exception as e:  # noqa: BLE001
            print(f"  semilla {s:3d}  visor no generado: {type(e).__name__}: {e}"[:200])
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
    p.add_argument("--limite-episodio", type=int, default=LIMITE_EPISODIO_S,
                   dest="limite", help="segundos de reloj por episodio; 0 lo desactiva")
    p.add_argument("--tabla", action="store_true",
                   help="no corre nada: rehace la tabla desde los JSONL que ya estan en runs/")
    p.add_argument("--comparar", action="append", default=None,
                   help="otro experimento a poner en la misma tabla; repetible")
    p.add_argument("--ver", action="store_true",
                   help="al acabar, genera el visor HTML de cada episodio y abre el primero")
    args = p.parse_args(argv)

    cfg = ConfigExperimento.cargar(args.config)
    raiz = Path(args.runs) if args.runs else None
    semillas = args.semillas or cfg.semillas

    if args.tabla:
        # Rehacer la tabla sin volver a correr es la prueba de que los JSONL bastan:
        # ningun numero de la bitacora sale de otro sitio.
        resumenes = []
        for nombre in [cfg.nombre] + list(args.comparar or []):
            filas = cargar_metricas(nombre, raiz)
            if not filas:
                print(f"{nombre}: sin episodios completos en runs/, se omite")
                continue
            r = resumen(filas)
            r["condicion"] = nombre
            resumenes.append(r)
        if not resumenes:
            raise SystemExit("no hay ningun episodio completo que tabular")
        print(tabla(resumenes))
        for r in resumenes:
            print(f"\n{r['condicion']}: semillas {r['semillas']}"
                  f" · modelo {r['modelo'] or '(sin LLM)'}"
                  f" · prompt {r['version_prompt'] or '--'}"
                  f" · agresividad {r['agresividad']}")
        return
    print(f"{cfg.nombre} · {cfg.condicion} · defensor {cfg.defensor.tipo} "
          f"{_modelo_de(cfg.defensor)} · agresividad {cfg.agresividad} · "
          f"semillas {semillas}", flush=True)

    t0 = time.time()
    filas = correr_experimento(cfg, semillas=semillas, raiz=raiz, limite_s=args.limite)
    faltan = sorted(set(semillas) - {f.semilla for f in filas})
    r = resumen(filas)
    print(f"\n{tabla([r])}\n\n{time.time() - t0:.1f} s · "
          f"{(raiz or DIR_RUNS) / cfg.nombre}")
    if faltan:
        print(f"ATENCION: faltan las semillas {faltan}; la tabla no las incluye")
    if args.ver:
        _abrir_visores(cfg.nombre, [f.semilla for f in filas], raiz)


if __name__ == "__main__":
    main()
