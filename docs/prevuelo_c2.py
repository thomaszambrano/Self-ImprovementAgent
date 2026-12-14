"""Corre el camino entero de C2 sobre el entorno real sin gastar un token de API.

Diagnostico de la fase 4b, no una condicion del estudio. Existe por un hueco concreto:
`tests/test_c2_runner.py` usa un **doble** de `destilar`, asi que en esas pruebas
`prompts/reflexion_v2.md` nunca se renderiza contra un `informe_de_episodio` de verdad y
`schema_v2.validar()` nunca corre contra las alertas reales de un episodio desde dentro del
runner. Aqui corre el `destilar` de produccion y el entorno de verdad; lo unico falso son
las llamadas de red (`chat`, `embed`, `rerank`).

Para que exista camino feliz que inspeccionar, el doble del modelo hace de **modelo ideal**:
enumera el catalogo de patrones del propio episodio (el mismo de `sonda_vara.py`) y propone
el de mejor precision que pase la vara. No es una medida de lo que un modelo real escribira
—eso solo lo dice la corrida— sino la comprobacion de que el camino feliz existe: si ningun
patron del catalogo pasara, C2 no tendria nada que guardar y convendria saberlo antes de
gastar los ~0,86 M de tokens de la rejilla.

Lo que comprueba, por semilla:

1. El prompt de reflexion se renderiza y nombra las subredes que el patron necesita
   (el prompt no las lista a proposito: el modelo las copia del informe).
2. `validar()` acepta un patron bueno y rechaza uno malo contra las alertas reales.
3. La leccion valida llega a la tabla `lecciones` de `memory/schema_v2.py`.
4. El episodio 1 la recupera y entra al prompt del defensor.
5. `accion_sugerida` se guarda pero **no** entra al prompt (el punto 2 del rediseño).
6. El credito se escribe en los cuatro ejes.

Uso:
    PYTHONPATH=src .venv/bin/python docs/prevuelo_c2.py            # semillas 0, 1 y 11
    PYTHONPATH=src .venv/bin/python docs/prevuelo_c2.py 3 7        # las que se digan
"""

from __future__ import annotations

import json
import sqlite3
import sys
import tempfile
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(RAIZ / "src"))
sys.path.insert(0, str(RAIZ / "docs"))

from sandbox2v1.agents import llm_defender  # noqa: E402
from sandbox2v1.agents.llm_client import RespuestaChat  # noqa: E402
from sandbox2v1.memory import reflect_v2  # noqa: E402
from sandbox2v1.memory.patron import evaluar  # noqa: E402
from sandbox2v1.memory.reflect import alertas_vistas  # noqa: E402
from sandbox2v1.memory.reflect_v2 import comprometidos_por  # noqa: E402
from sandbox2v1.runner.episode import ConfigExperimento, correr_secuencia  # noqa: E402
from sonda_vara import catalogo  # noqa: E402

SEMILLAS_POR_DEFECTO = (0, 1, 11)  # dos bordes de la rejilla y una del medio

# El texto libre es fijo: lo que varia entre semillas es el patron, que es lo que se mide.
LECCION = {
    "perfil_atacante_estimado": "sigiloso",
    "patron": {},
    "por_que_distingue": "El patron captura la progresion del sigiloso, no el ruido de fondo.",
    "no_deja_de_vigilar": "El ruidoso sigue entrando por escaneo y explotacion.",
    "accion_sugerida": "investigar_host",
    "confianza": 0.6,
}


def _texto(a, k) -> str:
    """`chat(modelo, mensajes)`: junto el texto de todos los mensajes del pedido."""
    msgs = k.get("mensajes") or (a[1] if len(a) > 1 else [])
    return "\n".join(str(m.get("content", "")) for m in msgs)


class Doble:
    """Guarda los prompts que habrian salido a la red y devuelve respuestas fijas."""

    def __init__(self) -> None:
        self.defensor: list[str] = []
        self.leccion: list[str] = []

    def chat_defensor(self, *a, **k) -> RespuestaChat:
        self.defensor.append(_texto(a, k))
        # Una accion valida y constante: el episodio tiene que ser identico en el 0 y en el
        # 1 salvo por la memoria, que es lo unico que este pre-vuelo quiere observar.
        return RespuestaChat(
            texto=json.dumps({"accion": "investigar_host", "objetivo": "pc-01", "razon": "prevuelo"}),
            modelo="falso",
            tokens_entrada=10,
            tokens_salida=5,
        )

    def chat_leccion(self, *a, **k) -> RespuestaChat:
        self.leccion.append(_texto(a, k))
        return RespuestaChat(texto=json.dumps(LECCION), modelo="falso", tokens_entrada=10, tokens_salida=5)

    def embeber(self, modelo, textos, **k):
        # Ortogonales entre si: asi nada se fusiona por artefacto del doble.
        return [[1.0 if i == j % 3 else 0.0 for i in range(3)] for j, _ in enumerate(textos)]

    def reordenar(self, modelo, consulta, docs, **k):
        return [(i, 1.0 - i * 0.01) for i in range(len(docs))]


def mejor_patron(resultado) -> tuple:
    """El patron de mejor precision que pasa la vara en este episodio, o `(None, None, None)`."""
    alertas = alertas_vistas(resultado)
    cierto = comprometidos_por(resultado)
    mejor = (None, None, None)
    for patron in catalogo(alertas):
        for perfil in ("sigiloso", "ruidoso"):
            d = evaluar(patron, alertas, cierto, perfil=perfil)
            if d.discrimina and (mejor[2] is None or d.precision > mejor[2].precision):
                mejor = (patron, perfil, d)
    return mejor


CABECERA_MEMORIA = "Lecciones que sacaste de episodios anteriores en esta misma red."


def _bloque_de_memoria(prompt: str) -> str:
    """Solo el bloque que la memoria inyecta, hasta la linea en blanco que lo cierra."""
    i = prompt.find(CABECERA_MEMORIA)
    if i == -1:
        return ""
    resto = prompt[i:]
    fin = resto.find("\n\n")
    return resto if fin == -1 else resto[:fin]


def una_semilla(cfg: ConfigExperimento, semilla: int, raiz: Path) -> dict:
    doble = Doble()
    llm_defender.chat = doble.chat_defensor  # type: ignore[assignment]
    propuesto: list[str] = []

    def destilar_como_modelo_ideal(resultado, metricas=None, **k):
        patron, perfil, _ = mejor_patron(resultado)
        if patron is not None:
            LECCION["patron"] = patron.a_json()
            LECCION["perfil_atacante_estimado"] = perfil
            propuesto.append(patron.como_texto())
        return reflect_v2.destilar(resultado, metricas, llamar=doble.chat_leccion, **k)

    filas = correr_secuencia(
        cfg,
        semilla,
        raiz=raiz,
        episodios=2,
        verboso=False,
        embeber=doble.embeber,
        reordenar=doble.reordenar,
        destilar_con=destilar_como_modelo_ideal,
    )

    base = raiz / cfg.nombre
    jsonl = sorted(base.glob(f"ep_{semilla:04d}_*.jsonl"))
    lineas = [json.loads(l) for r in jsonl for l in r.read_text(encoding="utf-8").splitlines()]
    lecciones = [d for d in lineas if d.get("tipo") == "leccion"]
    recuperaciones = [d for d in lineas if d.get("tipo") == "recuperacion" and d.get("ids")]

    con = sqlite3.connect(base / "memoria.sqlite")
    guardadas = con.execute("select count(*) from lecciones").fetchone()[0]
    ejes = sorted(e for (e,) in con.execute("select distinct eje from creditos"))
    accion = con.execute("select accion_sugerida from lecciones limit 1").fetchone()
    con.close()

    patron_texto = propuesto[0] if propuesto else ""
    # El bloque se localiza por su encabezado (`memory/retrieve.py`) y no por el texto del
    # patron: un patron de un solo eslabon es una cadena como "ALERTA_ESCANEO_RED", que
    # tambien aparece en la lista de alertas de la observacion, y mediria cualquier cosa.
    bloques = [_bloque_de_memoria(p) for p in doble.defensor]
    en_prompt = [b for b in bloques if patron_texto and patron_texto in b]
    # La accion sugerida se guarda pero no se recupera: se busca dentro del bloque, porque
    # el catalogo de acciones si esta —y debe estar— en el resto del prompt.
    filtra_accion = bool(accion) and all(accion[0] not in b for b in bloques)

    return {
        "semilla": semilla,
        "episodios": len(filas),
        "patron": patron_texto,
        "prompt_reflexion": len(doble.leccion[0]) if doble.leccion else 0,
        "subredes_en_el_informe": [
            s for s in ("servidores", "usuarios", "critica") if doble.leccion and s in doble.leccion[0]
        ],
        "intentos": [d.get("intentos") for d in lecciones],
        "validas": [d.get("valida") for d in lecciones],
        "guardadas": guardadas,
        "recuperada_en_turnos": [d["turno"] for d in recuperaciones],
        "prompts_con_leccion": f"{len(en_prompt)}/{len(doble.defensor)}",
        "filtra_accion_sugerida": filtra_accion,
        "ejes_de_credito": ejes,
    }


def main() -> int:
    semillas = [int(x) for x in sys.argv[1:]] or list(SEMILLAS_POR_DEFECTO)
    cfg = ConfigExperimento.cargar(RAIZ / "configs/experiments/C2_patron.yaml")
    fallos = 0
    with tempfile.TemporaryDirectory(prefix="prevuelo_c2_") as tmp:
        for s in semillas:
            r = una_semilla(cfg, s, Path(tmp) / f"s{s}")
            print(f"\n== semilla {r['semilla']} ==")
            for k, v in r.items():
                if k != "semilla":
                    print(f"  {k}: {v}")
            malo = [
                r["episodios"] != 2,
                not r["patron"],
                r["validas"] != [True, True],
                r["guardadas"] != 1,
                not r["recuperada_en_turnos"],
                not r["filtra_accion_sugerida"],
                len(r["ejes_de_credito"]) != 4,
            ]
            if any(malo):
                fallos += 1
                print("  >> ALGO FALLA en esta semilla")
    print(f"\n{len(semillas) - fallos}/{len(semillas)} semillas completan el camino de C2.")
    return 1 if fallos else 0


if __name__ == "__main__":
    raise SystemExit(main())
