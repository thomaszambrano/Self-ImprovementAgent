"""El recuperador de la condicion C2: mismo mecanismo, lecciones con patron.

Es una subclase de `Recuperador` y no una copia, y eso es deliberado: lo que tiene que
cambiar entre C y C2 es **que** se recupera, no **como**. Los mismos turnos (0, 3 y 10), el
mismo k, el mismo presupuesto de tokens, el mismo reranker. Si cambiara tambien el
mecanismo, una diferencia en los resultados no se podria atribuir a la leccion.

Lo que se sobrescribe es solo lo que no puede funcionar sobre una tabla distinta:

- `_filas` y `volcar`, porque las lecciones viven en `lecciones` y no en `reflexiones`.
- `_componer` y `_pasaje`, porque una `FilaLeccion` no es una `FilaReflexion`.
- `bloque_inicial`, porque `FilaLeccion` no tiene `utilidad`: la contabilidad de la fase 4b
  es por ejes y no se resume en un numero. En su lugar ordena por evidencia, luego por el
  peor dano medido, luego por antiguedad.

Una advertencia que vale la pena dejar escrita: en la rejilla de la fase 4b (2 episodios por
semilla) el episodio 1 encuentra **una sola leccion** en memoria, asi que todo este
mecanismo de orden y rerank no ordena nada. Esta aqui porque la condicion tiene que ser
comparable con C episodio a episodio, no porque en esta rejilla haga trabajo.
"""

from __future__ import annotations

from typing import Any, Sequence

from .retrieve import MAX_CARACTERES_RESUMEN, Recuperador, _encabezar
from .store_v2 import FilaLeccion, MemoriaV2, bloque_de_lecciones_v2

CONDICION = "memoria_con_patron"


class RecuperadorDeLecciones(Recuperador):
    """`Recuperador` que lee la tabla `lecciones` de `store_v2.py`."""

    memoria: MemoriaV2 | None

    def _filas(self) -> list[Any]:
        assert self.memoria is not None
        return list(
            self.memoria.lecciones(
                self.condicion, self.semilla, tambien_semillas=self.semillas_fuente
            )
        )

    def _componer(self, filas: Sequence[Any]) -> str:
        if not filas:
            return ""
        return _encabezar(bloque_de_lecciones_v2(filas, self.tope_tokens), self.condicion)

    @staticmethod
    def _pasaje(fila: Any) -> str:
        if isinstance(fila, FilaLeccion):
            return fila.leccion.texto_a_embeber()
        return str(getattr(fila, "resumen", ""))[:MAX_CARACTERES_RESUMEN]

    def bloque_inicial(self) -> str:
        """Las lecciones de mas evidencia y menos dano, sin gastar ninguna llamada.

        Mismo criterio que en C —no cuesta nada y el escenario es constante dentro de la
        secuencia, asi que una consulta semantica en el turno 0 no sabria mas— cambiando
        `utilidad` por el peor dano medido, que es lo que la contabilidad por ejes tiene en
        su lugar.
        """
        if not self.activo:
            return ""
        filas: list[FilaLeccion] = self._filas()

        def peor(f: FilaLeccion) -> float:
            eje = f.peor_eje
            return f.dano(eje) if eje else 0.0

        elegidas = sorted(filas, key=lambda f: (-f.evidencia, peor(f), f.creado))[
            : self.k_prompt
        ]
        self.bloque = self._componer(elegidas)
        self._anotar(0, "evidencia", elegidas, len(filas))
        return self.bloque

    def volcar(self, episodio_id: str = "") -> int:
        """Lo mismo que en C, pero contra `lecciones`.

        La version de la clase base se corta si `que_guarda(condicion) != "reflexion"`, que
        en C2 es exactamente el caso: sin este metodo no se escribiria ni una recuperacion y
        el credito por ejes no tendria a quien repartirse, en silencio.
        """
        episodio_id = episodio_id or self.episodio_id
        if self.memoria is None or not episodio_id:
            return 0
        escritas = 0
        for rec in self.registro:
            if rec.volcada or rec.modo == "fallo":
                continue
            for posicion, lid in enumerate(rec.ids):
                self.memoria.registrar_recuperacion(
                    episodio_id=episodio_id,
                    reflexion_id=lid,
                    turno=rec.turno,
                    similitud=(
                        rec.similitudes[posicion] if posicion < len(rec.similitudes) else None
                    ),
                    rerank=rec.reranks[posicion] if posicion < len(rec.reranks) else None,
                    posicion=posicion,
                )
                escritas += 1
            rec.volcada = True
        return escritas
