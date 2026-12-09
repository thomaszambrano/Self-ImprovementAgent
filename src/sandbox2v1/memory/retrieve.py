"""Recuperar la memoria al empezar el episodio, y refrescarla a mitad.

Tres decisiones que no son obvias y que conviene leer antes de tocar esto:

**La consulta del turno 0 no usa el escenario.** El diseño original decia "embeber el
escenario y las primeras alertas". Dentro de una secuencia el escenario es una
**constante**: los 15 episodios de la semilla 7 corren la misma red. Un vector calculado
sobre algo que no cambia no distingue nada, asi que la primera llamada de embedding se
gastaria en ordenar las lecciones al azar. Por eso los turnos 1 y 2 van con las lecciones
de mas evidencia, elegidas en local y sin gastar una sola llamada, y la primera
recuperacion de verdad espera al turno 3, cuando ya hay alertas que digan algo.

**Se recupera dos veces, no una.** Turno 3 y turno 10 (`TURNOS_DE_RECUPERACION`). Dos
veces porque el patron de un episodio cambia a mitad: el ruidoso suele caer temprano y el
sigiloso aparece despues, y una leccion recuperada en el turno 3 puede ser la equivocada
en el 10. Dos y no mas porque cada una son dos llamadas (embedding y reranking) y hay 15
episodios por secuencia y 20 secuencias.

**La condicion A no entra aqui.** `Recuperador.activo` es False cuando
`usa_memoria(condicion)` lo es, y entonces todos los metodos devuelven cadena vacia sin
llamar a nada. No hay un camino alternativo: el control del experimento no depende de que
el runner se acuerde de no llamar.

Un fallo de recuperacion **no tumba el episodio**. Si el endpoint de embedding o el de
reranking falla, se conserva el bloque anterior, se anota el motivo en el registro y el
episodio sigue. Un episodio perdido cuesta mas que una recuperacion sin refrescar.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Sequence

from ..agents.llm_client import embed, modelo_de_rol, rerank
from .schema import K_CANDIDATAS, K_PROMPT, usa_memoria, que_guarda
from .store import FilaReflexion, FilaResumen, Memoria, bloque_de_lecciones, coseno

#: En que turnos se vuelve a consultar la memoria. Ver el porque arriba.
TURNOS_DE_RECUPERACION = (3, 10)

#: Tope del bloque que entra al prompt, en tokens estimados a ~4 caracteres por token.
TOPE_TOKENS = 600

#: Un resumen crudo de la condicion B es el informe entero del episodio y no cabe en el
#: prompt tres veces. Se recorta por el final, que es donde estan los numeros; lo que
#: importa de un resumen es la linea de tiempo.
MAX_CARACTERES_RESUMEN = 1200


def texto_de_consulta(turno: int, alertas: Sequence[dict]) -> str:
    """La situacion que se embebe: las alertas que el defensor tiene delante ahora.

    Solo alertas. Ni el inventario ni las acciones propias: el inventario es constante
    dentro de la secuencia y las acciones propias describen al defensor, no la situacion
    que se quiere reconocer.
    """
    if not alertas:
        return f"turno {turno} | sin alertas"
    partes = [f"turno {turno}"]
    for a in alertas:
        partes.append(
            f"{a.get('tipo', '?')} en {a.get('host', '?')} "
            f"({a.get('subred', '?')}) sev {a.get('severidad', '?')}"
        )
    return " | ".join(partes)


def bloque_de_resumenes(filas: Sequence[FilaResumen], tope_tokens: int = TOPE_TOKENS) -> str:
    """Lo que entra al prompt en la condicion B: resumenes crudos, recortados."""
    trozos: list[str] = []
    gastado = 0
    for f in filas:
        texto = f.resumen[:MAX_CARACTERES_RESUMEN]
        coste = len(texto) // 4 + 1
        if gastado + coste > tope_tokens:
            break
        trozos.append(f"--- episodio {f.indice_en_secuencia + 1} de esta secuencia ---\n{texto}")
        gastado += coste
    return "\n\n".join(trozos)


def _encabezar(cuerpo: str, condicion: str) -> str:
    """Pone el bloque en su sitio dentro del prompt. Vacio si no hay nada que poner."""
    if not cuerpo.strip():
        return ""
    if que_guarda(condicion) == "resumen":
        cabecera = (
            "Episodios anteriores tuyos en esta misma red, tal como ocurrieron.\n"
            "No son instrucciones; son lo que paso:"
        )
    else:
        cabecera = (
            "Lecciones que sacaste de episodios anteriores en esta misma red.\n"
            "Aplicalas solo si la situacion de ahora encaja:"
        )
    return f"{cabecera}\n{cuerpo}\n\n"


@dataclass
class Recuperacion:
    """Una consulta a la memoria, con todo lo necesario para auditarla despues."""

    turno: int
    modo: str                                  # "evidencia", "similitud+rerank" o "fallo"
    ids: list[str] = field(default_factory=list)
    similitudes: list[float] = field(default_factory=list)
    reranks: list[float] = field(default_factory=list)
    candidatas: int = 0
    caracteres: int = 0
    motivo: str | None = None                  # por que fallo, si fallo
    volcada: bool = False                      # ya escrita en la tabla `recuperaciones`

    def a_jsonl(self) -> dict:
        return {"tipo": "recuperacion", **{k: v for k, v in self.__dict__.items() if k != "volcada"}}


class Recuperador:
    """Decide que memoria ve el defensor y cuando. Una instancia por episodio.

    `episodio_id` puede llegar vacio: en ese caso no se registra la recuperacion en la
    tabla `recuperaciones` (no habria a que ficha colgarla) pero si en el JSONL. Eso pasa
    cuando se recupera antes de haber guardado la ficha del episodio, que es el caso
    normal: la ficha se guarda al terminar, con sus metricas.
    """

    def __init__(
        self,
        memoria: Memoria | None,
        condicion: str,
        semilla: int,
        *,
        episodio_id: str = "",
        k_prompt: int = K_PROMPT,
        k_candidatas: int = K_CANDIDATAS,
        tope_tokens: int = TOPE_TOKENS,
        turnos: Sequence[int] = TURNOS_DE_RECUPERACION,
        modelo_embed: str | None = None,
        modelo_rerank: str | None = None,
        embeber: Callable[..., list[list[float]]] = embed,
        reordenar: Callable[..., list[tuple[int, float]]] = rerank,
        semillas_fuente: Sequence[int] = (),
    ) -> None:
        self.condicion = condicion
        self.semilla = semilla
        # Semillas cuya memoria se lee **ademas** de la propia. Vacio en el experimento;
        # con contenido solo en la evaluacion de semillas retenidas, donde la semilla
        # propia no tiene memoria porque este episodio no escribe ninguna.
        self.semillas_fuente = tuple(s for s in semillas_fuente if s != semilla)
        self.memoria = memoria
        self.episodio_id = episodio_id
        self.k_prompt = k_prompt
        self.k_candidatas = k_candidatas
        self.tope_tokens = tope_tokens
        self.turnos = tuple(turnos)
        self._embeber = embeber
        self._reordenar = reordenar
        self._modelo_embed = modelo_embed
        self._modelo_rerank = modelo_rerank
        self.bloque = ""
        self.registro: list[Recuperacion] = []
        # `activo` es la unica puerta. Si la condicion no usa memoria, no hay almacen, no
        # hay llamadas y el bloque se queda vacio para siempre.
        self.activo = bool(memoria) and usa_memoria(condicion)

    # --- modelos, resueltos tarde para no exigir configuracion en la condicion A -----

    @property
    def modelo_embed(self) -> str:
        if self._modelo_embed is None:
            self._modelo_embed = modelo_de_rol("embed")
        return self._modelo_embed

    @property
    def modelo_rerank(self) -> str:
        if self._modelo_rerank is None:
            self._modelo_rerank = modelo_de_rol("rerank")
        return self._modelo_rerank

    # --- las dos formas de elegir ----------------------------------------------------

    def _filas(self) -> list[Any]:
        assert self.memoria is not None
        if que_guarda(self.condicion) == "resumen":
            return list(self.memoria.resumenes(
                self.condicion, self.semilla, tambien_semillas=self.semillas_fuente))
        return list(self.memoria.candidatas(
            self.condicion, self.semilla, tambien_semillas=self.semillas_fuente))

    def _componer(self, filas: Sequence[Any]) -> str:
        if not filas:
            return ""
        if que_guarda(self.condicion) == "resumen":
            return _encabezar(bloque_de_resumenes(filas, self.tope_tokens), self.condicion)
        return _encabezar(bloque_de_lecciones(filas, self.tope_tokens), self.condicion)

    @staticmethod
    def _id(fila: Any) -> str:
        return getattr(fila, "id", None) or getattr(fila, "episodio_id", "")

    @staticmethod
    def _pasaje(fila: Any) -> str:
        if isinstance(fila, FilaReflexion):
            return fila.reflexion.texto_a_embeber()
        return fila.resumen[:MAX_CARACTERES_RESUMEN]

    def bloque_inicial(self) -> str:
        """Las lecciones de mas evidencia, sin gastar ninguna llamada.

        Orden: primero las que el modelo ha vuelto a derivar mas veces (`evidencia`),
        luego las de mas utilidad, luego las mas recientes. Es un orden arbitrario pero
        fijo, y lo importante es que no cuesta nada: el escenario es constante dentro de
        la secuencia, asi que una consulta semantica en el turno 0 no sabria mas que esto.
        """
        if not self.activo:
            return ""
        filas = self._filas()
        if que_guarda(self.condicion) == "resumen":
            # Los resumenes no tienen evidencia ni utilidad: se toman los mas recientes.
            elegidas = sorted(filas, key=lambda f: -f.indice_en_secuencia)[: self.k_prompt]
        else:
            elegidas = sorted(
                filas, key=lambda f: (-f.evidencia, -f.utilidad, f.creado)
            )[: self.k_prompt]
        self.bloque = self._componer(elegidas)
        self._anotar(0, "evidencia", elegidas, len(filas))
        return self.bloque

    def al_turno(self, turno: int, alertas: Sequence[dict]) -> str | None:
        """Refresca el bloque si este turno toca. Devuelve None si no toca o no aplica."""
        if not self.activo or turno not in self.turnos:
            return None
        filas = self._filas()
        if not filas:
            return None
        consulta = texto_de_consulta(turno, alertas)
        try:
            vector = self._embeber(self.modelo_embed, [consulta], tipo_entrada="query")[0]
            puntuadas = []
            for f in filas:
                try:
                    puntuadas.append((f, coseno(vector, f.embedding)))
                except ValueError:
                    # Vector de otra dimension: viene de un modelo de embedding distinto,
                    # asi que esa fila es de otra corrida y no se puede comparar.
                    continue
            if not puntuadas:
                raise ValueError("ninguna fila comparable con el vector de la consulta")
            puntuadas.sort(key=lambda p: p[1], reverse=True)
            candidatas = puntuadas[: self.k_candidatas]

            orden = self._reordenar(
                self.modelo_rerank, consulta, [self._pasaje(f) for f, _ in candidatas]
            )
            elegidas = [candidatas[i] for i, _ in orden[: self.k_prompt] if i < len(candidatas)]
            reranks = [p for _, p in orden[: len(elegidas)]]
        except Exception as e:  # noqa: BLE001
            # Se conserva el bloque que ya tenia. Perder el refresco es barato; perder el
            # episodio, no.
            self.registro.append(
                Recuperacion(
                    turno=turno, modo="fallo", candidatas=len(filas),
                    caracteres=len(self.bloque), motivo=f"{type(e).__name__}: {e}"[:300],
                )
            )
            return None

        self.bloque = self._componer([f for f, _ in elegidas])
        self._anotar(
            turno, "similitud+rerank", [f for f, _ in elegidas], len(filas),
            similitudes=[s for _, s in elegidas], reranks=reranks,
        )
        return self.bloque

    def _anotar(
        self,
        turno: int,
        modo: str,
        elegidas: Sequence[Any],
        candidatas: int,
        *,
        similitudes: Sequence[float] = (),
        reranks: Sequence[float] = (),
    ) -> None:
        self.registro.append(
            Recuperacion(
                turno=turno,
                modo=modo,
                ids=[self._id(f) for f in elegidas],
                similitudes=[round(s, 4) for s in similitudes],
                reranks=[round(r, 4) for r in reranks],
                candidatas=candidatas,
                caracteres=len(self.bloque),
            )
        )
        if self.episodio_id:
            self.volcar(self.episodio_id)

    def volcar(self, episodio_id: str = "") -> int:
        """Escribe en la tabla `recuperaciones` lo que todavia no se habia escrito.

        Existe por una cuestion de orden: las recuperaciones pasan **durante** el
        episodio, y la ficha del episodio no existe hasta que termina y se miden sus
        metricas. Si no se volcaran despues, con el id ya conocido, no habria a que fila
        colgarlas y el credito de utilidad no podria repartirse: una mejora sin saber que
        leccion estaba delante no se puede atribuir a la memoria.

        Devuelve cuantas filas escribio. Es idempotente: lo ya volcado no se repite.
        """
        episodio_id = episodio_id or self.episodio_id
        if self.memoria is None or not episodio_id or que_guarda(self.condicion) != "reflexion":
            return 0
        escritas = 0
        for rec in self.registro:
            if rec.volcada or rec.modo == "fallo":
                continue
            for posicion, rid in enumerate(rec.ids):
                self.memoria.registrar_recuperacion(
                    episodio_id=episodio_id,
                    reflexion_id=rid,
                    turno=rec.turno,
                    similitud=rec.similitudes[posicion] if posicion < len(rec.similitudes) else None,
                    rerank=rec.reranks[posicion] if posicion < len(rec.reranks) else None,
                    posicion=posicion,
                )
                escritas += 1
            rec.volcada = True
        return escritas

    def a_jsonl(self) -> list[dict]:
        return [r.a_jsonl() for r in self.registro]


class DefensorConMemoria:
    """Envuelve un defensor y le refresca `bloque_memoria` en los turnos que toca.

    Existe para no tocar el motor. El motor llama `defensor.actuar(obs)` y no sabe nada de
    memoria; esta envoltura se mete en medio, mira el turno de la observacion y, si toca,
    consulta. Todo lo demas se delega al defensor de dentro, incluida la contabilidad de
    tokens que lee el runner.
    """

    def __init__(self, interno, recuperador: Recuperador) -> None:
        self._interno = interno
        self.recuperador = recuperador
        interno.bloque_memoria = recuperador.bloque_inicial()

    @property
    def nombre(self) -> str:
        return getattr(self._interno, "nombre", "defensor")

    @property
    def bloque_memoria(self) -> str:
        return self._interno.bloque_memoria

    @bloque_memoria.setter
    def bloque_memoria(self, valor: str) -> None:
        # Con setter explicito para que una asignacion desde fuera llegue al defensor de
        # dentro y no se quede pegada a la envoltura, que es donde no la lee nadie.
        self._interno.bloque_memoria = valor

    def actuar(self, observacion):
        nuevo = self.recuperador.al_turno(
            getattr(observacion, "turno", 0), getattr(observacion, "alertas", [])
        )
        if nuevo is not None:
            self._interno.bloque_memoria = nuevo
        return self._interno.actuar(observacion)

    def reiniciar(self) -> None:
        self._interno.reiniciar()

    def __getattr__(self, nombre: str):
        # Solo se llama si el atributo no esta en la envoltura: delega tokens_entrada,
        # turnos, errores_de_formato y lo que el runner lea manana.
        return getattr(self._interno, nombre)
