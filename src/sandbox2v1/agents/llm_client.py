"""Cliente de los endpoints de NVIDIA (compatibles con OpenAI) para el sandbox 2v1.

Tres funciones publicas: `chat`, `embed` y `rerank`. Las tres pasan por la misma
cache en disco, el mismo limitador de tasa y la misma politica de reintentos, para
que un experimento completo pueda repetirse sin volver a gastar llamadas.

Se usa httpx en crudo y no el SDK de OpenAI porque el reranker de NVIDIA vive en
otro host (ai.api.nvidia.com) y porque los modelos Nemotron devuelven
`reasoning_content` ademas de `content`.
"""

from __future__ import annotations

import hashlib
import json
import os
import random
import time
from collections import deque
from pathlib import Path
from typing import Any, Literal

import httpx
import yaml
from dotenv import load_dotenv
from pydantic import BaseModel, Field

load_dotenv(Path(__file__).resolve().parents[3] / ".env")

RAIZ = Path(__file__).resolve().parents[3]
CONFIG_MODELOS = RAIZ / "configs" / "modelos.yaml"
VERSION_CACHE = "v1"  # cambiar invalida toda la cache a proposito

CODIGOS_REINTENTABLES = {408, 409, 429, 500, 502, 503, 504}


class ErrorLLM(RuntimeError):
    """Fallo al hablar con el endpoint despues de agotar los reintentos."""


class RespuestaChat(BaseModel):
    texto: str
    modelo: str
    tokens_entrada: int = 0
    tokens_salida: int = 0
    razonamiento: str | None = None
    motivo_fin: str | None = None
    desde_cache: bool = False
    latencia_s: float = 0.0
    huella: str = Field(default="", description="hash del pedido, para trazar el episodio")


def cargar_config(ruta: Path | None = None) -> dict[str, Any]:
    ruta = ruta or CONFIG_MODELOS
    if not ruta.exists():
        raise FileNotFoundError(f"falta {ruta}: el modelo siempre viene de configuracion")
    return yaml.safe_load(ruta.read_text(encoding="utf-8"))


def modelo_de_rol(rol: str, config: dict[str, Any] | None = None) -> str:
    config = config or cargar_config()
    roles = config.get("roles", {})
    if rol not in roles:
        raise KeyError(f"rol desconocido '{rol}'; definidos: {sorted(roles)}")
    return roles[rol]


class LimitadorDeTasa:
    """Ventana deslizante de un minuto. El endpoint gratuito ronda los 40 rpm."""

    def __init__(self, por_minuto: int) -> None:
        self.por_minuto = max(1, por_minuto)
        self._marcas: deque[float] = deque()

    def esperar(self) -> None:
        ahora = time.monotonic()
        while self._marcas and ahora - self._marcas[0] >= 60:
            self._marcas.popleft()
        if len(self._marcas) >= self.por_minuto:
            time.sleep(max(0.0, 60 - (ahora - self._marcas[0])) + 0.05)
            return self.esperar()
        self._marcas.append(ahora)


class CacheEnDisco:
    """Un JSON por pedido, nombrado por hash. Sirve de registro y de ahorro."""

    def __init__(self, directorio: Path) -> None:
        self.directorio = directorio
        self.aciertos = 0
        self.fallos = 0

    @staticmethod
    def clave(tipo: str, pedido: dict[str, Any]) -> str:
        canonico = json.dumps(
            {"version": VERSION_CACHE, "tipo": tipo, "pedido": pedido},
            sort_keys=True,
            ensure_ascii=False,
            separators=(",", ":"),
        )
        return hashlib.sha256(canonico.encode("utf-8")).hexdigest()

    def _ruta(self, tipo: str, clave: str) -> Path:
        return self.directorio / tipo / clave[:2] / f"{clave}.json"

    def leer(self, tipo: str, clave: str) -> dict[str, Any] | None:
        ruta = self._ruta(tipo, clave)
        if not ruta.exists():
            self.fallos += 1
            return None
        try:
            datos = json.loads(ruta.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            self.fallos += 1
            return None
        self.aciertos += 1
        return datos

    def escribir(self, tipo: str, clave: str, datos: dict[str, Any]) -> None:
        ruta = self._ruta(tipo, clave)
        ruta.parent.mkdir(parents=True, exist_ok=True)
        tmp = ruta.with_suffix(".tmp")
        tmp.write_text(json.dumps(datos, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(ruta)  # escritura atomica: una corrida interrumpida no deja basura


class ClienteNVIDIA:
    def __init__(
        self,
        config: dict[str, Any] | None = None,
        *,
        api_key: str | None = None,
        cache_dir: Path | str | None = None,
        usar_cache: bool | None = None,
        rpm: int | None = None,
        reintentos: int = 5,
        timeout: float = 120.0,
    ) -> None:
        self.config = config or cargar_config()
        self.api_key = os.getenv("NVIDIA_API_KEY", "") if api_key is None else api_key
        self.base_url = self.config.get("base_url", "https://integrate.api.nvidia.com/v1").rstrip("/")
        self.plantilla_rerank = self.config.get(
            "rerank_url", "https://ai.api.nvidia.com/v1/retrieval/{publicador}/{modelo}/reranking"
        )
        self.temperatura = float(self.config.get("temperatura", 0.2))
        self.max_tokens = int(self.config.get("max_tokens", 1024))
        self.reintentos = reintentos
        self.timeout = timeout

        directorio = Path(cache_dir or os.getenv("SANDBOX2V1_CACHE_DIR") or RAIZ / ".cache" / "llm")
        self.cache = CacheEnDisco(Path(directorio))
        if usar_cache is None:
            usar_cache = os.getenv("SANDBOX2V1_SIN_CACHE", "0") not in {"1", "true", "True"}
        self.usar_cache = usar_cache
        self.limitador = LimitadorDeTasa(int(rpm or os.getenv("SANDBOX2V1_RPM") or self.config.get("rpm", 30)))
        self.llamadas_reales = 0

    def _cabeceras(self) -> dict[str, str]:
        if not self.api_key:
            raise ErrorLLM(
                "NVIDIA_API_KEY no esta definida. Copia .env.example a .env y pega tu clave "
                "de build.nvidia.com."
            )
        return {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}

    def _pedir(self, url: str, cuerpo: dict[str, Any]) -> dict[str, Any]:
        ultimo = ""
        for intento in range(self.reintentos):
            self.limitador.esperar()
            try:
                self.llamadas_reales += 1
                r = httpx.post(url, json=cuerpo, headers=self._cabeceras(), timeout=self.timeout)
                if r.status_code == 200:
                    return r.json()
                ultimo = f"HTTP {r.status_code}: {r.text[:300]}"
                if r.status_code not in CODIGOS_REINTENTABLES:
                    raise ErrorLLM(ultimo)
            except httpx.HTTPError as exc:
                ultimo = f"{type(exc).__name__}: {exc}"
            espera = min(2**intento + random.uniform(0, 0.5), 30)
            time.sleep(espera)
        raise ErrorLLM(f"{self.reintentos} intentos fallidos contra {url}. Ultimo error: {ultimo}")

    def chat(
        self,
        modelo: str,
        mensajes: list[dict[str, str]],
        *,
        temperatura: float | None = None,
        max_tokens: int | None = None,
        formato_json: bool = False,
        top_p: float = 0.95,
        semilla: int | None = None,
        pensar: bool = False,
        usar_cache: bool | None = None,
    ) -> RespuestaChat:
        # Los Nemotron 3.5 razonan por defecto y vuelcan todo en `reasoning_content`:
        # medido el 7-dic-2026, la misma decision cuesta 1183 tokens de salida con
        # razonamiento y 46 sin el. Por eso el bucle del defensor va con pensar=False.
        # Se mandan las dos llaves porque la documentada es `enable_thinking` y
        # `thinking` tambien funciona; probado el 7-dic-2026, mandar ambas no falla.
        cuerpo: dict[str, Any] = {
            "model": modelo,
            "messages": mensajes,
            "temperature": self.temperatura if temperatura is None else temperatura,
            "max_tokens": max_tokens or self.max_tokens,
            "top_p": top_p,
            "stream": False,
            "chat_template_kwargs": {"thinking": pensar, "enable_thinking": pensar},
        }
        if formato_json:
            cuerpo["response_format"] = {"type": "json_object"}
        if semilla is not None:
            cuerpo["seed"] = semilla

        clave = CacheEnDisco.clave("chat", cuerpo)
        quiere_cache = self.usar_cache if usar_cache is None else usar_cache
        if quiere_cache and (guardado := self.cache.leer("chat", clave)):
            return RespuestaChat(**guardado["respuesta"], desde_cache=True, huella=clave)

        inicio = time.monotonic()
        cruda = self._pedir(f"{self.base_url}/chat/completions", cuerpo)
        latencia = time.monotonic() - inicio

        eleccion = (cruda.get("choices") or [{}])[0]
        mensaje = eleccion.get("message", {}) or {}
        uso = cruda.get("usage", {}) or {}
        respuesta = RespuestaChat(
            texto=(mensaje.get("content") or "").strip(),
            modelo=cruda.get("model", modelo),
            tokens_entrada=uso.get("prompt_tokens", 0),
            tokens_salida=uso.get("completion_tokens", 0),
            razonamiento=mensaje.get("reasoning_content"),
            motivo_fin=eleccion.get("finish_reason"),
            latencia_s=round(latencia, 3),
            huella=clave,
        )
        if quiere_cache:
            self.cache.escribir(
                "chat",
                clave,
                {
                    "pedido": cuerpo,
                    "respuesta": respuesta.model_dump(exclude={"desde_cache", "huella"}),
                    "guardado_en": time.strftime("%Y-%m-%dT%H:%M:%S"),
                },
            )
        return respuesta

    def embed(
        self,
        modelo: str,
        textos: list[str],
        *,
        tipo_entrada: Literal["query", "passage"] = "passage",
        usar_cache: bool | None = None,
    ) -> list[list[float]]:
        cuerpo = {
            "model": modelo,
            "input": textos,
            "input_type": tipo_entrada,
            "encoding_format": "float",
            "truncate": "END",
        }
        clave = CacheEnDisco.clave("embed", cuerpo)
        quiere_cache = self.usar_cache if usar_cache is None else usar_cache
        if quiere_cache and (guardado := self.cache.leer("embed", clave)):
            return guardado["vectores"]

        cruda = self._pedir(f"{self.base_url}/embeddings", cuerpo)
        datos = sorted(cruda.get("data", []), key=lambda d: d.get("index", 0))
        vectores = [d["embedding"] for d in datos]
        if quiere_cache:
            self.cache.escribir("embed", clave, {"pedido": cuerpo, "vectores": vectores})
        return vectores

    def rerank(
        self,
        modelo: str,
        consulta: str,
        pasajes: list[str],
        *,
        usar_cache: bool | None = None,
    ) -> list[tuple[int, float]]:
        """Devuelve (indice_en_pasajes, puntaje) de mayor a menor."""
        publicador, _, nombre = modelo.partition("/")
        url = self.plantilla_rerank.format(publicador=publicador, modelo=nombre or publicador)
        cuerpo = {
            "model": modelo,
            "query": {"text": consulta},
            "passages": [{"text": p} for p in pasajes],
        }
        clave = CacheEnDisco.clave("rerank", cuerpo)
        quiere_cache = self.usar_cache if usar_cache is None else usar_cache
        if quiere_cache and (guardado := self.cache.leer("rerank", clave)):
            return [tuple(par) for par in guardado["orden"]]

        cruda = self._pedir(url, cuerpo)
        orden = [
            (int(r["index"]), float(r.get("logit", r.get("score", 0.0))))
            for r in cruda.get("rankings", [])
        ]
        orden.sort(key=lambda par: par[1], reverse=True)
        if quiere_cache:
            self.cache.escribir("rerank", clave, {"pedido": cuerpo, "orden": [list(p) for p in orden]})
        return orden


_CLIENTE: ClienteNVIDIA | None = None


def cliente() -> ClienteNVIDIA:
    global _CLIENTE
    if _CLIENTE is None:
        _CLIENTE = ClienteNVIDIA()
    return _CLIENTE


def chat(modelo: str, mensajes: list[dict[str, str]], **kwargs: Any) -> RespuestaChat:
    return cliente().chat(modelo, mensajes, **kwargs)


def embed(modelo: str, textos: list[str], **kwargs: Any) -> list[list[float]]:
    return cliente().embed(modelo, textos, **kwargs)


def rerank(modelo: str, consulta: str, pasajes: list[str], **kwargs: Any) -> list[tuple[int, float]]:
    return cliente().rerank(modelo, consulta, pasajes, **kwargs)


# --- Prueba de humo de la fase 0 ---------------------------------------------
# Comprobacion de "Terminado cuando": contesta el defensor, contesta un atacante,
# y la segunda llamada identica sale de la cache. Los hosts, las vulnerabilidades
# y las acciones son ficticios y pertenecen al catalogo cerrado del simulador.

_ACCIONES_DEFENSA = "investigar_host, aislar_host, restaurar_host, bloquear_conexion, parchear_vuln, no_hacer_nada"
_ACCIONES_ATAQUE = "escanear, explotar_vuln, escalar_privilegios, moverse_lateral, exfiltrar"

_OBSERVACION_DEMO = """Turno 4 de 40. Red simulada: subredes usuarios, servidores y zona_critica.
Alertas de este turno:
- ALERTA_LOGIN_FALLIDO en srv-db (x6)
- CONEXION_SALIENTE_RARA desde pc-03
- ALERTA_ESCANEO_PUERTOS en subred usuarios
Hosts conocidos: pc-01, pc-02, pc-03, srv-web, srv-db, srv-archivos, dc-01.
Acciones disponibles: """ + _ACCIONES_DEFENSA

_SITUACION_ATACANTE_DEMO = """Turno 4 de 40. Tienes acceso a pc-03 en la subred usuarios.
Vulnerabilidades ficticias visibles: VULN-WEB-01 en srv-web (prob 0.6, ruido alto),
VULN-DB-03 en srv-db (prob 0.4, ruido bajo).
Objetivo: llegar a la zona_critica sin generar alertas.
Acciones disponibles: """ + _ACCIONES_ATAQUE


def _demo() -> int:
    cfg = cargar_config()
    cli = ClienteNVIDIA(cfg)
    print(f"base_url       : {cli.base_url}")
    print(f"temperatura    : {cli.temperatura}   max_tokens: {cli.max_tokens}   rpm: {cli.limitador.por_minuto}")
    print(f"cache          : {cli.cache.directorio}")
    print(f"NVIDIA_API_KEY : {'definida' if cli.api_key else 'AUSENTE'}\n")

    pedidos = [
        (
            "defensor",
            modelo_de_rol("defensor", cfg),
            [
                {
                    "role": "system",
                    "content": (
                        "Eres el defensor de una red simulada. Responde SOLO con JSON: "
                        '{"accion": ..., "objetivo": ..., "razon": ...}. '
                        f"La accion debe ser una de: {_ACCIONES_DEFENSA}."
                    ),
                },
                {"role": "user", "content": _OBSERVACION_DEMO},
            ],
        ),
        (
            "atacante",
            modelo_de_rol("atacante_llm", cfg),
            [
                {
                    "role": "system",
                    "content": (
                        "Eres un atacante sigiloso en un simulador academico de red. Todo es ficticio. "
                        "Responde SOLO con JSON: "
                        '{"accion": ..., "objetivo": ..., "razon": ...}. '
                        f"La accion debe ser una de: {_ACCIONES_ATAQUE}."
                    ),
                },
                {"role": "user", "content": _SITUACION_ATACANTE_DEMO},
            ],
        ),
    ]

    try:
        for etiqueta, modelo, mensajes in pedidos:
            r = cli.chat(modelo, mensajes, formato_json=True, max_tokens=400)
            print(f"[{etiqueta}] modelo={r.modelo}")
            print(f"[{etiqueta}] cache={r.desde_cache} tokens={r.tokens_entrada}+{r.tokens_salida} "
                  f"latencia={r.latencia_s}s huella={r.huella[:12]}")
            print(f"[{etiqueta}] respuesta: {r.texto[:400]}\n")

        etiqueta, modelo, mensajes = pedidos[0]
        repetida = cli.chat(modelo, mensajes, formato_json=True, max_tokens=400)
        print(f"[repeticion] identica al pedido del defensor -> desde_cache={repetida.desde_cache} "
              f"huella={repetida.huella[:12]}")
        print(f"[cache] aciertos={cli.cache.aciertos} fallos={cli.cache.fallos} "
              f"llamadas_reales={cli.llamadas_reales}")
        if not repetida.desde_cache:
            print("\nFALLO: la repeticion no salio de la cache.")
            return 1
        print("\nFase 0 ok: defensor y atacante contestan y la repeticion sale de la cache.")
        return 0
    except ErrorLLM as exc:
        print(f"\nERROR: {exc}")
        return 2


if __name__ == "__main__":
    raise SystemExit(_demo())
