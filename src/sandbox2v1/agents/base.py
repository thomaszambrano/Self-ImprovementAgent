"""Interfaz comun de los agentes: reciben una observacion y devuelven una accion."""

from __future__ import annotations

from typing import Protocol, runtime_checkable


@runtime_checkable
class Agente(Protocol):
    nombre: str

    def actuar(self, observacion):  # -> AccionAtaque | AccionDefensa
        ...

    def reiniciar(self) -> None:
        ...
