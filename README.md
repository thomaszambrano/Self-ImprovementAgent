# Sandbox 2v1 con defensor que se automejora

Sandbox académico y defensivo: **2 atacantes guionizados** (sigiloso y ruidoso) contra
**1 defensor LLM** en una red simulada de ~10 hosts. Tras cada episodio el defensor escribe una
reflexión, la guarda en memoria y la recupera en el siguiente.

**Pregunta:** ¿la reflexión (condición C) mejora la defensa frente a no tener memoria (A) y a
tener memoria cruda (B)?

Todo es simulado. Las vulnerabilidades son ficticias (un identificador, una probabilidad y un
efecto) y los agentes eligen de un catálogo cerrado de acciones. No hay exploits, payloads,
comandos reales ni tráfico fuera del simulador.

## Documentos

| Archivo | Qué contiene |
| --- | --- |
| [`PLAN.md`](PLAN.md) | Fuente de verdad: las 6 fases, la estructura y el esquema de memoria |
| [`docs/protocolo.md`](docs/protocolo.md) | Protocolo experimental: pregunta, condiciones, métricas (borrador para el profesor) |
| [`docs/modelos_nvidia.md`](docs/modelos_nvidia.md) | Qué se verificó del catálogo de NVIDIA y qué sigue pendiente |
| [`CLAUDE.md`](CLAUDE.md) | Convenciones de trabajo |

## Instalar

Requiere Python 3.11 y una clave de [build.nvidia.com](https://build.nvidia.com/models).

```bash
uv venv --python 3.11
uv pip install -e ".[dev]"
cp .env.example .env     # y pega tu NVIDIA_API_KEY
```

Con pip en vez de uv: `python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"`.

## Comprobar que funciona

```bash
.venv/bin/python -m pytest                                          # pruebas sin red
PYTHONPATH=src .venv/bin/python -m sandbox2v1.agents.llm_client     # llama al endpoint real
```

La prueba de humo pide una decisión al defensor y una a un atacante, y luego repite el pedido del
defensor para comprobar que la segunda llamada idéntica sale de la caché.

El `PYTHONPATH=src` está ahí porque en algunos entornos Python no procesa los archivos `.pth` y la
instalación editable no surte efecto. Si en tu terminal `.venv/bin/python -c "import sandbox2v1"`
funciona sin él, puedes omitirlo.

## Estado

| Fase | Qué | Estado |
| --- | --- | --- |
| 0 | Esqueleto, cliente LLM con caché, protocolo | **terminada** (7-dic-2026): prueba de humo en verde, 11 pruebas pasan |
| 1 | Entorno simulado: motor, red, telemetría, atacantes | pendiente |
| 2 | Línea base: defensor LLM sin memoria y métricas | pendiente |
| 3 | Bucle de reflexión y memoria (A/B/C) | pendiente |
| 4 | Evaluación: 3 condiciones × 5 semillas × 15 episodios | pendiente |
| 5 | Extensión: atacante LLM que también reflexiona (opcional) | pendiente |

## Configuración

El modelo nunca está escrito en el código: sale de [`configs/modelos.yaml`](configs/modelos.yaml).
Temperatura fija en 0.2 y se registra el nombre exacto del modelo que devuelve el endpoint.

| Variable de entorno | Para qué |
| --- | --- |
| `NVIDIA_API_KEY` | clave de build.nvidia.com (obligatoria) |
| `SANDBOX2V1_RPM` | llamadas por minuto que el cliente se permite (30 por defecto) |
| `SANDBOX2V1_CACHE_DIR` | dónde vive la caché (`.cache/llm` por defecto) |
| `SANDBOX2V1_SIN_CACHE` | `1` para ignorar la caché al depurar |
