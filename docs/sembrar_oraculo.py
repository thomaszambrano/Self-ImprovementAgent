"""Siembra en la memoria la mejor leccion posible, escrita a mano, antes de correr.

Diagnostico de la fase 4, no una condicion del estudio. Ver el comentario de cabecera de
`configs/experiments/techo_oraculo.yaml` para el porque.

La leccion NO sale de ningun modelo: la escribio el experimentador leyendo los 60
episodios de `runs/C_reflexion/`, donde el sigiloso hace casi lo mismo en las seis
semillas. Es trampa deliberada y fija una cota superior: si el defensor no mejora ni con
la respuesta en el prompt, el problema no es la calidad de las reflexiones.

Uso:
    PYTHONPATH=src .venv/bin/python docs/sembrar_oraculo.py            # siembra
    PYTHONPATH=src .venv/bin/python docs/sembrar_oraculo.py --ver      # solo la imprime

Despues:
    PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
        --config configs/experiments/techo_oraculo.yaml
"""

from __future__ import annotations

import sys
from pathlib import Path

from sandbox2v1.agents.llm_client import embed, modelo_de_rol
from sandbox2v1.eval.metrics import MetricasEpisodio
from sandbox2v1.memory.schema import Reflexion
from sandbox2v1.memory.store import Memoria

CONDICION = "memoria_con_reflexion"
SEMILLAS = (0, 1, 2, 3, 4, 5)
RUTA = Path("runs/techo_oraculo/memoria.sqlite")

# La misma leccion en las seis semillas, porque el entorno es el mismo: medido sobre los
# 60 episodios de C, el sigiloso arranca siempre en pc-03 y va a srv-db-01, y entre
# semillas solo cambia el turno en que empieza. Nombra el host, el orden y lo que lo
# separa del ruido, que es justo lo que el esquema `si <tipo de alerta> entonces <accion>`
# no puede expresar: los 6 tipos de alerta aparecen en 59 de los 60 episodios.
ORACULO = Reflexion(
    perfil_atacante_estimado="sigiloso",
    senales_clave=[
        "ALERTA_PRIVILEGIO_INUSUAL en pc-03 es el primer paso real del sigiloso",
        "ALERTA_ESCANEO_RED desde pc-03 hacia srv-db-01 encadena con la anterior",
        "las alertas falsas se reparten por casi todos los hosts y no encadenan entre si",
    ],
    error_principal=(
        "Investigar hosts con alertas sueltas y tratar los 6 tipos de alerta como igual de "
        "informativos. Aparecen todos en casi todos los episodios, asi que el tipo de alerta "
        "no distingue nada; lo que distingue es la cadena pc-03 -> srv-db-01 en el mismo host "
        "de origen."
    ),
    leccion=(
        "El sigiloso empieza en pc-03 y escala privilegios ahi, luego escanea y explota "
        "srv-db-01 y despues sigue a srv-file-01; puede esperar varios turnos entre pasos. "
        "Investigar pc-03 en los primeros turnos aunque su alerta parezca de severidad baja, "
        "y si se confirma, aislar pc-03 antes de que toque srv-db-01. Una alerta aislada en "
        "cualquier otro host, sin una segunda alerta encadenada en el mismo host o en su "
        "vecino, es casi siempre falsa: no gastar turnos ahi."
    ),
    accion_recomendada="investigar_host",
    confianza=0.9,
)


def _metricas_ficticias(semilla: int) -> MetricasEpisodio:
    """Una ficha de episodio minima, solo para que la leccion tenga de donde colgar.

    No se usa en ninguna tabla: `cargar_metricas` lee los JSONL de `runs/`, no la memoria.
    El indice -1 la marca como sembrada y la deja fuera de cualquier curva por episodio.
    """
    return MetricasEpisodio(
        semilla=semilla,
        indice_en_secuencia=-1,
        condicion=CONDICION,
        defensor="oraculo_a_mano",
        modelo="(escrita por el experimentador)",
        version_prompt="oraculo_v1",
        turnos=0,
        exfiltracion=False,
        defensor_gana=True,
        hosts_comprometidos=0,
        falsos_positivos=0,
    )


def main() -> int:
    if "--ver" in sys.argv:
        print(ORACULO.model_dump_json(indent=2))
        return 0

    if RUTA.exists():
        print(f"{RUTA} ya existe. Borralo antes de volver a sembrar.", file=sys.stderr)
        return 1

    RUTA.parent.mkdir(parents=True, exist_ok=True)
    texto = ORACULO.leccion + " " + " ".join(ORACULO.senales_clave)
    vector = embed(modelo_de_rol("embed"), [texto])[0]

    with Memoria(RUTA) as mem:
        for semilla in SEMILLAS:
            eid = mem.guardar_episodio(
                condicion=CONDICION,
                semilla=semilla,
                indice_en_secuencia=-1,
                metricas=_metricas_ficticias(semilla),
            )
            rid, fusionada = mem.guardar_reflexion(
                episodio_id=eid,
                condicion=CONDICION,
                semilla=semilla,
                reflexion=ORACULO,
                embedding=vector,
            )
            print(f"semilla {semilla}: {rid} (fusionada={fusionada})")

    print(f"\nsembrado en {RUTA} · 1 leccion por semilla, 1 llamada de embedding en total")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
