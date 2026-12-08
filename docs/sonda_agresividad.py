"""Mide los tres defensores de referencia en cada nivel de agresividad del atacante.

Para que la agresividad sea un eje de dificultad y no un cambio a ciegas, hay que saber
que le hace a la banda de calibracion de la fase 1 (el defensor por reglas entre 30 % y
60 %). Esta sonda corre el producto niveles x defensores y escribe el resultado crudo en
`runs/agresividad_<n>.json`, que es de donde leen las graficas.

Reproducir con:  PYTHONPATH=src .venv/bin/python docs/sonda_agresividad.py [semillas]
"""

from __future__ import annotations

import json
import pathlib
import statistics
import sys
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from sandbox2v1.agents.baseline_defenders import (  # noqa: E402
    DefensorAislaTodo,
    DefensorPasivo,
    DefensorPorReglas,
)
from sandbox2v1.agents.scripted_attackers import NIVELES, preparar  # noqa: E402
from sandbox2v1.env.engine import Motor  # noqa: E402
from sandbox2v1.env.network import cargar_escenario  # noqa: E402

RAIZ = pathlib.Path(__file__).resolve().parents[1]
FABRICAS = {
    "pasivo": lambda e: DefensorPasivo(),
    "reglas": DefensorPorReglas,
    "aisla_todo": DefensorAislaTodo,
}


def medir(nivel: int, defensor: str, semillas: range) -> dict:
    base = cargar_escenario()
    fabrica = FABRICAS[defensor]
    filas = []
    for s in semillas:
        # El defensor recibe el mismo escenario ajustado que el motor: la topologia no
        # cambia con el nivel, pero no conviene que vean dos objetos distintos.
        esc, atacantes = preparar(base, s, nivel)
        filas.append(Motor(esc, s, atacantes, fabrica(esc)).correr())
    det = [
        r.turno_deteccion[a]
        for r in filas
        for a in ("sigiloso", "ruidoso")
        if r.turno_deteccion.get(a) is not None
    ]
    return {
        "nivel": nivel,
        "nombre_nivel": NIVELES[nivel].nombre,
        "defensor": defensor,
        "semillas": len(filas),
        "victorias": sum(1 for r in filas if r.defensor_gana) / len(filas),
        "turnos": statistics.mean(r.turnos for r in filas),
        "comprometidos": statistics.mean(r.hosts_comprometidos for r in filas),
        "falsos_pos": statistics.mean(r.falsos_positivos for r in filas),
        "deteccion": statistics.mean(det) if det else None,
        "detectados": len(det) / (2 * len(filas)),
        "alertas": statistics.mean(r.alertas_totales for r in filas),
        "falsas": statistics.mean(r.alertas_falsas for r in filas),
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    semillas = range(n)
    inicio = time.time()
    filas = [medir(niv, d, semillas) for niv in range(len(NIVELES)) for d in FABRICAS]

    cab = (
        f"{'nivel':12s} {'defensor':11s} {'gana':>6s} {'turnos':>7s} {'compr':>6s} "
        f"{'falsosP':>8s} {'detecc':>7s} {'%det':>6s} {'alertas':>8s}"
    )
    print(f"{n} semillas por celda\n\n{cab}\n{'-' * len(cab)}")
    for f in filas:
        det = f"{f['deteccion']:7.1f}" if f["deteccion"] is not None else f"{'--':>7s}"
        print(
            f"{f['nombre_nivel']:12s} {f['defensor']:11s} {f['victorias']:6.0%} "
            f"{f['turnos']:7.1f} {f['comprometidos']:6.1f} {f['falsos_pos']:8.1f} "
            f"{det} {f['detectados']:6.0%} {f['alertas']:8.1f}"
        )

    salida = RAIZ / "runs"
    salida.mkdir(exist_ok=True)
    ruta = salida / f"agresividad_{n}.json"
    ruta.write_text(
        json.dumps(
            {
                "semillas": n,
                "escenario": "red_10_hosts",
                "niveles": [niv.model_dump() for niv in NIVELES],
                "filas": filas,
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print(f"\n{time.time() - inicio:.1f} s · datos crudos en {ruta.relative_to(RAIZ)}")
    print("Banda de la fase 1: el defensor por reglas tiene que quedar entre 30 % y 60 %.")


if __name__ == "__main__":
    main()
