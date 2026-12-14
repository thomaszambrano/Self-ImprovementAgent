"""¿La vara de la fase 4b se puede cumplir? Enumera patrones sobre los episodios reales.

El riesgo de C2 no es que el modelo escriba patrones flojos: es que la vara sea imposible.
`schema_v2.validar` descarta la lección si el patrón no acierta sobre hosts realmente
comprometidos, no acierta más de lo que falla, y no supera por el doble la precisión
trivial. Si en un episodio **ningún** patrón de 1 a 3 eslabones pasa esa prueba, entonces
esa semilla llega al episodio 1 con la memoria vacía haga lo que haga el modelo, y C2
degenera en A por diseño del entorno, no por falta de habilidad del defensor.

Esto se puede medir sin gastar un token: los episodios de las fases 2 a 4 ya están en
`runs/`, y la vara es código. La sonda enumera un catálogo de patrones por episodio, los
evalúa con `patron.evaluar()` y cuenta cuántos pasan.

Lo que mide, por condición:

- qué fracción de episodios admite al menos un patrón que pasa la vara (el número que
  decide si vale la pena lanzar la corrida);
- cuántos pasan, de los que se probaron, separando los de un eslabón de las cadenas (la
  premisa del rediseño es que las cadenas seleccionan y los tipos sueltos no);
- qué patrón concreto pasa en más episodios, que es una cota superior de lo que el modelo
  tendría que encontrar.

No es una condición del estudio ni toca `runs/`: solo lee.

Uso:
    PYTHONPATH=src .venv/bin/python docs/sonda_vara.py [perfil] [--condicion NOMBRE]

`perfil` es "sigiloso" (el de la métrica principal, por defecto), "ruidoso" o "ambos".
"""

from __future__ import annotations

import json
import sys
from collections import Counter
from itertools import product
from pathlib import Path

from sandbox2v1.memory.patron import (
    CUALQUIERA,
    Eslabon,
    ErrorDePatron,
    Patron,
    evaluar,
)
from sandbox2v1.env.telemetry import TIPOS_ALERTA

RAIZ = Path(__file__).resolve().parents[1]
DIR_RUNS = RAIZ / "runs"
CONDICIONES = ("A_sin_memoria", "B_memoria_cruda", "C_reflexion")

#: Las ventanas que la sonda prueba. 6 es el valor por defecto del esquema; 2 y 4 están
#: para ver si cerrar la ventana es lo que hace pasar la vara o lo que la rompe.
SEPARACIONES = (2, 4, 6)


# --- leer un episodio ----------------------------------------------------------------


def _lineas(ruta: Path) -> list[dict]:
    return [
        json.loads(l)
        for l in ruta.read_text(encoding="utf-8").splitlines()
        if l.strip()
    ]


def alertas_y_verdad(ruta: Path) -> tuple[list[dict], dict[str, list[str]]]:
    """Las alertas que vio el defensor y la verdad acumulada del episodio.

    Las fotos de `estado` son **por turno, no acumuladas**: hay que unir las alertas de
    todas, y también los comprometidos, porque un host restaurado desaparece de las fotos
    siguientes y si solo se mirase la última se perderían los aciertos sobre él.
    """
    alertas: list[dict] = []
    comprometidos: dict[str, set[str]] = {}
    for d in _lineas(ruta):
        if d.get("tipo") != "estado":
            continue
        alertas.extend(d.get("defensor", {}).get("alertas", []))
        for host, quienes in (d.get("verdad", {}).get("comprometidos", {}) or {}).items():
            comprometidos.setdefault(host, set()).update(quienes)
    vistas = {
        (a.get("turno"), a.get("tipo"), a.get("host")): a
        for a in alertas
        if a.get("tipo") in TIPOS_ALERTA
    }
    return list(vistas.values()), {h: sorted(q) for h, q in comprometidos.items() if q}


# --- el catalogo de patrones -----------------------------------------------------------


def catalogo(alertas: list[dict]) -> list[Patron]:
    """Los patrones que se prueban en un episodio.

    No es el espacio entero —sería enorme y la mayoría no se cumpliría en ningún host—
    sino lo que el modelo podría razonablemente escribir leyendo el informe: tipos y
    subredes que de verdad aparecieron en este episodio.
    """
    tipos = sorted({a["tipo"] for a in alertas})
    subredes = sorted({a.get("subred") for a in alertas if a.get("subred")})
    fuera: list[Patron] = []

    # Un eslabón, con subred y sin ella. Es la forma que dominó la fase 4.
    for t, s in product(tipos, [CUALQUIERA, *subredes]):
        try:
            fuera.append(Patron(eslabones=(Eslabon(tipo=t, subred=s),), separacion_max=0))
        except ErrorDePatron:
            pass

    # Dos eslabones en el mismo host. El par ordenado importa: "sondeo y luego escalada"
    # no es lo mismo que al revés.
    for (a, b), sep in product(product(tipos, repeat=2), SEPARACIONES):
        try:
            fuera.append(
                Patron(
                    eslabones=(Eslabon(tipo=a), Eslabon(tipo=b)),
                    mismo_host=True,
                    separacion_max=sep,
                )
            )
        except ErrorDePatron:
            pass

    # Tres eslabones, solo con la ventana por defecto: triplicar también las separaciones
    # multiplicaría el catálogo por tres sin cambiar la pregunta.
    for a, b, c in product(tipos, repeat=3):
        try:
            fuera.append(
                Patron(
                    eslabones=(Eslabon(tipo=a), Eslabon(tipo=b), Eslabon(tipo=c)),
                    mismo_host=True,
                    separacion_max=6,
                )
            )
        except ErrorDePatron:
            pass
    return fuera


# --- la medida -------------------------------------------------------------------------


def sondear(condicion: str, perfil: str) -> dict | None:
    carpeta = DIR_RUNS / condicion
    rutas = sorted(carpeta.glob("ep_*.jsonl"))
    if not rutas:
        return None

    episodios = 0
    con_alguno = 0
    pasan_por_largo: Counter[int] = Counter()
    probados_por_largo: Counter[int] = Counter()
    veces_que_pasa: Counter[str] = Counter()
    mejores: list[int] = []

    for ruta in rutas:
        alertas, verdad = alertas_y_verdad(ruta)
        if not alertas or not verdad:
            continue
        episodios += 1
        pasaron = 0
        for p in catalogo(alertas):
            largo = len(p.eslabones)
            probados_por_largo[largo] += 1
            d = evaluar(p, alertas, verdad, perfil=perfil)
            if d.discrimina:
                pasaron += 1
                pasan_por_largo[largo] += 1
                veces_que_pasa[p.como_texto()] += 1
        mejores.append(pasaron)
        con_alguno += 1 if pasaron else 0

    if not episodios:
        return None
    return {
        "condicion": condicion,
        "episodios": episodios,
        "con_alguno": con_alguno,
        "pasan_por_largo": pasan_por_largo,
        "probados_por_largo": probados_por_largo,
        "veces_que_pasa": veces_que_pasa,
        "mejores": mejores,
    }


def informar(r: dict) -> None:
    n = r["episodios"]
    print(f"\n{r['condicion']}  ({n} episodios con alertas y con algún host comprometido)")
    print(
        f"  episodios donde ALGÚN patrón pasa la vara: {r['con_alguno']}/{n} "
        f"({r['con_alguno'] / n:.0%})"
    )
    med = sorted(r["mejores"])[n // 2]
    print(f"  patrones que pasan por episodio: mediana {med}, mínimo {min(r['mejores'])}, "
          f"máximo {max(r['mejores'])}")
    for largo in (1, 2, 3):
        probados = r["probados_por_largo"][largo]
        if not probados:
            continue
        pasan = r["pasan_por_largo"][largo]
        print(f"  de {largo} eslabón(es): pasan {pasan}/{probados} ({pasan / probados:.1%})")
    print("  los que pasan en más episodios:")
    for texto, veces in r["veces_que_pasa"].most_common(5):
        print(f"    {veces:3d}/{n}  {texto}")


# --- la pregunta de verdad: ¿el patron sirve en el episodio siguiente? ----------------


def transferencia(condicion: str, perfil: str) -> None:
    """Un patron que paso la vara en el episodio i, ¿sigue discriminando en el i+1?

    Es la cota superior de lo que C2 puede conseguir, y no cuesta un token. Si lo que pasa
    la vara en un episodio no vuelve a cumplirse en el siguiente, la leccion es una
    descripcion del pasado y no una regla, por muy bien medida que este: el defensor del
    episodio 1 leeria algo que ya no describe su pelea.

    La vara de comparacion es la tasa base: que fraccion del catalogo entero pasa en el
    episodio i+1. Si transferir no supera a la tasa base, el patron no esta llevando
    informacion de un episodio al otro, solo repitiendo lo facil.
    """
    rutas = sorted((DIR_RUNS / condicion).glob("ep_*_*.jsonl"))
    por_semilla: dict[str, list[Path]] = {}
    for r in rutas:
        por_semilla.setdefault(r.stem.split("_")[1], []).append(r)

    pares = sobreviven = pasaron_antes = 0
    base_num = base_den = 0
    for semilla, suyas in sorted(por_semilla.items()):
        for antes, despues in zip(sorted(suyas), sorted(suyas)[1:]):
            al_a, ver_a = alertas_y_verdad(antes)
            al_d, ver_d = alertas_y_verdad(despues)
            if not (al_a and ver_a and al_d and ver_d):
                continue
            pares += 1
            # El catalogo del episodio de DESPUES, para que la tasa base y la
            # transferencia se midan sobre el mismo conjunto de patrones.
            cat = {p.como_texto(): p for p in catalogo(al_a)}
            for texto, p in cat.items():
                paso_antes = evaluar(p, al_a, ver_a, perfil=perfil).discrimina
                paso_despues = evaluar(p, al_d, ver_d, perfil=perfil).discrimina
                base_num += int(paso_despues)
                base_den += 1
                if paso_antes:
                    pasaron_antes += 1
                    sobreviven += int(paso_despues)

    if not pares or not pasaron_antes:
        print(f"\n{condicion}: no hay pares de episodios consecutivos que medir")
        return
    tasa = sobreviven / pasaron_antes
    base = base_num / base_den
    print(f"\n{condicion}  transferencia sobre {pares} pares de episodios consecutivos")
    print(f"  patrones que pasaron la vara en el episodio i: {pasaron_antes}")
    print(f"  de esos, siguen discriminando en el i+1: {sobreviven} ({tasa:.1%})")
    print(f"  tasa base (cualquier patron del catalogo en el i+1): {base:.1%}")
    print(f"  factor sobre la tasa base: {tasa / base:.2f}x" if base else "")


def main() -> None:
    args = [a for a in sys.argv[1:]]
    condiciones = list(CONDICIONES)
    if "--condicion" in args:
        i = args.index("--condicion")
        condiciones = [args[i + 1]]
        del args[i : i + 2]
    perfil = args[0] if args else "sigiloso"

    salto = "--solo-transferencia" in args
    if salto:
        args.remove("--solo-transferencia")
        perfil = args[0] if args else "sigiloso"
        for c in condiciones:
            transferencia(c, perfil)
        return

    print(f"Vara de la fase 4b sobre los episodios ya corridos. Perfil: {perfil}.")
    print("Pregunta: ¿hay algún patrón que pase la prueba de discriminación?")
    hubo = False
    for c in condiciones:
        r = sondear(c, perfil)
        if r is None:
            print(f"\n{c}: sin episodios en runs/, me lo salto")
            continue
        hubo = True
        informar(r)
    if not hubo:
        print("\nNo hay nada que medir: runs/ está vacío en esas condiciones.")


if __name__ == "__main__":
    main()
