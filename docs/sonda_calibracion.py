"""Calibracion de la fase 1: mide los tres defensores de referencia sobre N semillas.

La fase 1 no termina hasta que el defensor por reglas gane entre el 30 % y el 60 %.
Reproducir con:  PYTHONPATH=src .venv/bin/python docs/sonda_calibracion.py [semillas]
"""

from __future__ import annotations

import pathlib
import statistics
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from sandbox2v1.agents.baseline_defenders import (  # noqa: E402
    DefensorAislaTodo,
    DefensorPasivo,
    DefensorPorReglas,
)
from sandbox2v1.agents.scripted_attackers import construir_atacantes  # noqa: E402
from sandbox2v1.env.engine import Motor  # noqa: E402
from sandbox2v1.env.network import cargar_escenario  # noqa: E402


def corrida(nombre: str, fabrica, semillas: range) -> dict:
    esc = cargar_escenario()
    filas = []
    for s in semillas:
        motor = Motor(esc, s, construir_atacantes(esc, s), fabrica(esc))
        filas.append(motor.correr())
    gana = sum(1 for r in filas if r.defensor_gana)
    det = [
        r.turno_deteccion[a]
        for r in filas
        for a in ("sigiloso", "ruidoso")
        if r.turno_deteccion.get(a) is not None
    ]
    return {
        "defensor": nombre,
        "victorias": gana / len(filas),
        "turnos": statistics.mean(r.turnos for r in filas),
        "comprometidos": statistics.mean(r.hosts_comprometidos for r in filas),
        "falsos_pos": statistics.mean(r.falsos_positivos for r in filas),
        "deteccion": statistics.mean(det) if det else float("nan"),
        "detectados": len(det) / (2 * len(filas)),
        "alertas": statistics.mean(r.alertas_totales for r in filas),
        "falsas": statistics.mean(r.alertas_falsas for r in filas),
    }


def main() -> None:
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    semillas = range(n)
    fabricas = {
        "pasivo": lambda e: DefensorPasivo(),
        "reglas": DefensorPorReglas,
        "aisla_todo": DefensorAislaTodo,
    }
    print(f"{n} semillas por defensor\n")
    cab = f"{'defensor':11s} {'gana':>6s} {'turnos':>7s} {'compr':>6s} {'falsosP':>8s} {'detecc':>7s} {'%det':>6s} {'alertas':>8s} {'falsas':>7s}"
    print(cab)
    print("-" * len(cab))
    for nombre, fab in fabricas.items():
        r = corrida(nombre, fab, semillas)
        print(
            f"{r['defensor']:11s} {r['victorias']:6.0%} {r['turnos']:7.1f} "
            f"{r['comprometidos']:6.1f} {r['falsos_pos']:8.1f} {r['deteccion']:7.1f} "
            f"{r['detectados']:6.0%} {r['alertas']:8.1f} {r['falsas']:7.1f}"
        )
    print("\nMeta de la fase 1: pasivo gana poco, aisla_todo gana casi siempre,")
    print("y reglas queda entre 30 % y 60 %.")


if __name__ == "__main__":
    main()
