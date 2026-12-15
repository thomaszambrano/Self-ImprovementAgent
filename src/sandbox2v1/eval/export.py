"""Extracto auditable de `runs/`: una fila por episodio, dentro del repositorio.

`runs/` está en `.gitignore` y vive solo en el portátil donde se corrió: son 8,6 M de
tokens de API que no se van a volver a gastar. Si ese directorio se pierde, todas las
cifras de `docs/resultados.md` quedan sin respaldo, y la regla de CLAUDE.md —«toda cifra
sale de un JSONL en runs/»— pasa a ser incomprobable.

Esto escribe dos archivos en `docs/datos/`, que **sí** se commitean:

- `episodios.csv`: una fila por episodio con todos los campos de la línea `metricas` de su
  JSONL. Con esto se rehace cualquier tabla y cualquier prueba estadística del protocolo
  sin `runs/` y sin llamar a ningún modelo.
- `MANIFIESTO.md`: de dónde salió, cuándo, con qué commit, y el sha256 de cada JSONL. El
  hash es lo que convierte el extracto en auditable: con él se demuestra que la fila del
  CSV viene de ese archivo y no de otro, y `--verificar` lo comprueba.

Lo que **no** hace: no inventa ni deriva nada. Cada columna es un campo que ya estaba en el
JSONL. Las métricas derivadas (la censura en el tope, los resúmenes, las pruebas) siguen
viviendo en `metrics.py` y `stats.py`, donde se pueden leer y discutir.

Uso:
    PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.export            # reescribe el extracto
    PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.export --verificar  # ¿sigue al día?
"""

from __future__ import annotations

import csv
import hashlib
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

from ..eval.metrics import MetricasEpisodio
from ..runner.episode import DIR_RUNS, RAIZ, cargar_metricas

DIR_DATOS = RAIZ / "docs" / "datos"
CSV = DIR_DATOS / "episodios.csv"
MANIFIESTO = DIR_DATOS / "MANIFIESTO.md"

#: El orden de las columnas, fijo. Que sea explícito y no `sorted(model_fields)` es a
#: propósito: así añadir un campo a `MetricasEpisodio` no reordena en silencio un CSV que
#: ya está commiteado, y el diff de git sigue siendo legible.
COLUMNAS = (
    "experimento",
    "condicion",
    "semilla",
    "indice_en_secuencia",
    "defensor",
    "modelo",
    "version_prompt",
    "agresividad",
    "turnos",
    "exfiltracion",
    "defensor_gana",
    "hosts_comprometidos",
    "falsos_positivos",
    # Los dos turnos de detección van sueltos y no como el dict del JSONL: vacío significa
    # "nunca se detectó", que no es lo mismo que el tope del protocolo. Censurar es una
    # decisión de análisis y vive en `metrics.py`, no aquí.
    "turno_deteccion_sigiloso",
    "turno_deteccion_ruidoso",
    "atacantes_detectados",
    "turno_primera_confirmacion",
    "demora_confirmar_a_contener",
    "acciones_defensor",
    "acciones_invalidas",
    "errores_de_formato",
    "alertas_totales",
    "alertas_falsas",
    "tokens_entrada",
    "tokens_salida",
    "latencia_s",
    "desde_cache",
)


def _commit() -> str:
    try:
        r = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=RAIZ, capture_output=True, text=True, timeout=5,
        )
    except (OSError, subprocess.SubprocessError):
        return "desconocido"
    return r.stdout.strip() if r.returncode == 0 else "desconocido"


def _corto(ruta: Path) -> str:
    """La ruta tal como se le ensena al usuario, relativa al repositorio si se puede.

    `relative_to` levanta si la ruta cae fuera, que es justo lo que pasa en las pruebas
    cuando se le apunta a un directorio temporal: un mensaje de error no puede romperse por
    eso, porque entonces el aviso de desfase no llega.
    """
    try:
        return str(ruta.relative_to(RAIZ))
    except ValueError:
        return str(ruta)


def _sha256(ruta: Path) -> str:
    h = hashlib.sha256()
    with ruta.open("rb") as f:
        for trozo in iter(lambda: f.read(65536), b""):
            h.update(trozo)
    return h.hexdigest()


def experimentos() -> list[str]:
    """Los subdirectorios de `runs/` que tienen al menos un episodio."""
    if not DIR_RUNS.exists():
        return []
    return sorted(
        d.name for d in DIR_RUNS.iterdir()
        if d.is_dir() and any(d.glob("ep_*.jsonl"))
    )


def _fila(experimento: str, m: MetricasEpisodio) -> dict:
    d = m.model_dump(mode="json")
    det = d.pop("turno_deteccion", {}) or {}
    fila = {
        "experimento": experimento,
        "turno_deteccion_sigiloso": det.get("sigiloso"),
        "turno_deteccion_ruidoso": det.get("ruidoso"),
    }
    for col in COLUMNAS:
        if col in fila:
            continue
        v = d.get(col)
        fila[col] = "" if v is None else v
    # `None` se escribe vacío, no "None": en el CSV vacío significa "nunca", y así se
    # relee sin tener que saber de Python.
    for k in ("turno_deteccion_sigiloso", "turno_deteccion_ruidoso"):
        if fila[k] is None:
            fila[k] = ""
    return fila


def filas() -> list[dict]:
    fuera: list[dict] = []
    for exp in experimentos():
        for m in cargar_metricas(exp):
            fuera.append(_fila(exp, m))
    # Orden estable e independiente del sistema de archivos, para que el diff de git
    # muestre solo lo que de verdad cambió.
    fuera.sort(key=lambda f: (f["experimento"], f["semilla"], f["indice_en_secuencia"]))
    return fuera


def texto_csv(datos: list[dict]) -> str:
    import io

    buf = io.StringIO()
    w = csv.DictWriter(buf, fieldnames=list(COLUMNAS), lineterminator="\n")
    w.writeheader()
    for f in datos:
        w.writerow({c: f.get(c, "") for c in COLUMNAS})
    return buf.getvalue()


def texto_manifiesto(datos: list[dict]) -> str:
    por_exp: dict[str, list[dict]] = {}
    for f in datos:
        por_exp.setdefault(f["experimento"], []).append(f)

    lineas = [
        "# Manifiesto del extracto de `runs/`",
        "",
        "Lo escribe `src/sandbox2v1/eval/export.py`; no se edita a mano. `runs/` está en",
        "`.gitignore` y vive solo en el portátil donde se corrió, así que este extracto es el",
        "único respaldo de las cifras de `docs/resultados.md` dentro del repositorio.",
        "",
        "El sha256 es lo que lo hace auditable: demuestra de qué archivo salió cada fila de",
        "`episodios.csv`. Para comprobar que sigue al día, con `runs/` delante:",
        "",
        "```bash",
        "PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.export --verificar",
        "```",
        "",
        f"- Generado: {datetime.now(timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}",
        f"- Commit: `{_commit()}`",
        f"- Episodios: {len(datos)} en {len(por_exp)} experimentos",
        "",
        "| Experimento | Episodios | Semillas | Tokens (entrada + salida) |",
        "| --- | --- | --- | --- |",
    ]
    for exp, suyas in sorted(por_exp.items()):
        semillas = sorted({int(f["semilla"]) for f in suyas})
        tk = sum(int(f["tokens_entrada"] or 0) + int(f["tokens_salida"] or 0) for f in suyas)
        rango = (
            f"{len(semillas)} ({min(semillas)}-{max(semillas)})" if semillas else "0"
        )
        lineas.append(f"| `{exp}` | {len(suyas)} | {rango} | {tk:,} |".replace(",", "."))

    lineas += ["", "## sha256 de cada JSONL", ""]
    for exp in sorted(por_exp):
        lineas.append(f"### `{exp}`")
        lineas.append("")
        for ruta in sorted((DIR_RUNS / exp).glob("ep_*.jsonl")):
            lineas.append(f"- `{ruta.name}`  `{_sha256(ruta)}`")
        lineas.append("")
    return "\n".join(lineas).rstrip() + "\n"


def exportar() -> tuple[int, int]:
    datos = filas()
    DIR_DATOS.mkdir(parents=True, exist_ok=True)
    CSV.write_text(texto_csv(datos), encoding="utf-8")
    MANIFIESTO.write_text(texto_manifiesto(datos), encoding="utf-8")
    return len(datos), len(experimentos())


def verificar() -> list[str]:
    """Qué hay en `runs/` que el extracto no refleje. Lista vacía: está al día.

    No compara el manifiesto entero porque lleva fecha y commit, que cambian en cada
    corrida del exportador sin que cambie un solo episodio. Lo que se compara es el CSV,
    que es lo que sostiene las cifras.
    """
    if not DIR_RUNS.exists():
        return ["no hay runs/ en este portátil: no se puede verificar nada"]
    if not CSV.exists():
        return [f"falta {_corto(CSV)}: hay que exportar"]
    esperado = texto_csv(filas())
    if CSV.read_text(encoding="utf-8") != esperado:
        return [
            f"{_corto(CSV)} no coincide con runs/: hay episodios nuevos, "
            "cambiados o borrados desde el último export"
        ]
    return []


def main() -> None:
    if "--verificar" in sys.argv[1:]:
        problemas = verificar()
        if problemas:
            for p in problemas:
                print(f"DESFASADO: {p}")
            raise SystemExit(1)
        print(f"Al día: {_corto(CSV)} coincide con runs/.")
        return
    n, exps = exportar()
    if not n:
        print("runs/ no tiene episodios: no hay nada que exportar.")
        return
    print(f"{n} episodios de {exps} experimentos -> {_corto(CSV)}")
    print(f"sha256 de cada JSONL          -> {_corto(MANIFIESTO)}")


if __name__ == "__main__":
    main()


# --- el camino de vuelta ------------------------------------------------------------
# El CSV existe para respaldar las cifras, pero mientras nada lo leyera era un respaldo
# que nadie habia probado. Esto lo convierte en la fuente alterna de verdad: quien clona el
# repositorio no tiene `runs/` —esta en `.gitignore` y pesa 16 MB— y aun asi puede rehacer
# la tabla del estudio y la prueba emparejada con `--tabla --desde-csv`.

ENTEROS = (
    "semilla", "indice_en_secuencia", "agresividad", "turnos", "hosts_comprometidos",
    "falsos_positivos", "atacantes_detectados", "acciones_defensor", "acciones_invalidas",
    "errores_de_formato", "alertas_totales", "alertas_falsas", "tokens_entrada",
    "tokens_salida",
)
BOOLEANOS = ("exfiltracion", "defensor_gana", "desde_cache")
OPCIONALES = ("turno_primera_confirmacion", "demora_confirmar_a_contener")


def _desde_csv(fila: dict) -> MetricasEpisodio:
    """Rehace una fila de metricas desde el CSV. Vacio significa `None`, nunca cero."""
    d: dict = {}
    for col in ENTEROS:
        d[col] = int(fila[col]) if fila.get(col) not in (None, "") else 0
    for col in OPCIONALES:
        d[col] = int(fila[col]) if fila.get(col) not in (None, "") else None
    for col in ("condicion", "defensor", "modelo", "version_prompt"):
        d[col] = fila.get(col, "")
    for col in BOOLEANOS:
        d[col] = str(fila.get(col, "")).strip().lower() in {"true", "1", "si", "sí"}
    d["latencia_s"] = float(fila["latencia_s"]) if fila.get("latencia_s") not in (None, "") else 0.0
    # El turno de deteccion vuelve a ser el diccionario que es en `MetricasEpisodio`: la
    # celda vacia es "nunca lo detecto", que no es lo mismo que detectarlo en el turno 0.
    d["turno_deteccion"] = {
        atacante: (int(fila[f"turno_deteccion_{atacante}"])
                   if fila.get(f"turno_deteccion_{atacante}") not in (None, "") else None)
        for atacante in ("sigiloso", "ruidoso")
    }
    return MetricasEpisodio.model_validate(d)


def metricas_de_csv(experimento: str, ruta: Path | None = None) -> list[MetricasEpisodio]:
    """Las metricas de un experimento leidas del extracto commiteado, no de `runs/`."""
    ruta = ruta or CSV
    if not ruta.exists():
        return []
    with ruta.open(encoding="utf-8", newline="") as f:
        return [_desde_csv(fila) for fila in csv.DictReader(f)
                if fila.get("experimento") == experimento]
