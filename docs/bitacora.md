# Bitácora

Registro de lo hecho, lo decidido y lo que se rompió. Una entrada por sesión de trabajo. Lo más
reciente arriba. Las cifras salen de mediciones, no de estimaciones.

## Semana 1 · 7 de diciembre de 2026 · Fase 0 terminada

**Hecho**

- Esqueleto del repositorio con la estructura de `PLAN.md`, `pyproject.toml` (Python 3.11, Pydantic,
  pytest), `.gitignore` y `.env.example`.
- `agents/llm_client.py`: `chat`, `embed` y `rerank` contra los endpoints de NVIDIA, con caché en
  disco por hash del pedido, limitador de ventana deslizante y reintentos con espera exponencial.
- `configs/modelos.yaml`: el modelo nunca va escrito en el código.
- `docs/protocolo.md` (v2), `docs/diseno.md`, `docs/modelos_nvidia.md` y las tres sondas de medición.
- 11 pruebas sin red. Prueba de humo en verde: el defensor y el atacante devuelven JSON válido y la
  repetición idéntica sale de la caché.
- Primer commit y repositorio publicado.

**Medido** (todo en `docs/modelos_nvidia.md`, reproducible con `docs/sonda_*.py`)

| Qué | Resultado |
| --- | --- |
| Modelos invocables con la clave | 32, vía `GET /v1/models` |
| Dimensión de `nemotron-3.5-embed-8b` | 4096 |
| Decisión del defensor sin razonar | 46 tokens de salida, 0,87 s de mediana |
| Decisión del defensor razonando | 1183 tokens de salida, y en otra corrida ni 1500 alcanzaron |
| 45 llamadas secuenciales seguidas | 45 éxitos, 0 rechazos, 54,8 por minuto |
| 90 llamadas en paralelo | 28 éxitos, 62 rechazos, primer 429 tras 1 éxito |
| Proyección de la fase 4 | ~3,0 horas de reloj para 10 000 llamadas |

**Decidido**

- `httpx` en crudo en vez del SDK de OpenAI: el reranker está en otro host y los Nemotron devuelven
  `reasoning_content` aparte.
- Defensor con `pensar=False`. Razonar cuesta ~14× más tokens de salida y el costo no está acotado.
  Se mandan las dos llaves (`thinking` y `enable_thinking`) porque ambas funcionan y la documentada
  es la segunda.
- **Los episodios corren en secuencia, nunca en paralelo.** El cuello del endpoint es la concurrencia.
- Limitador subido de 30 a 60 llamadas por minuto, por encima de lo medido.
- Defensor principal `nemotron-3.5-lightning-30b-a3b` y no el modelo mayor: con ~10 000 llamadas,
  la latencia pesa más que el último punto de capacidad.
- Métrica principal: turnos hasta detectar al atacante **sigiloso**. El ruidoso se detecta por
  volumen de alertas y ahí la memoria no puede cambiar nada.

**Sorpresas y correcciones**

- La primera prueba de humo devolvió **respuesta vacía**. El defensor es un modelo de razonamiento,
  gastó los 300 tokens pensando y nunca escribió el JSON (`finish_reason: length`). Sin apagar el
  razonamiento, el proyecto no funciona: no es una optimización.
- `/no_think` en el prompt **no funciona** en este modelo. Hay que usar el cuerpo del pedido.
- **Dos modelos que `PLAN.md` daba por disponibles no existen**: `nemotron-3-super-120b-a12b` y
  `nvidia-nemotron-nano-9b-v2`. Estaban como reservas del defensor; se reemplazaron por tres
  verificados contra la lista de 32.
- **Los modelos de reranking no aparecen en `/v1/models`** porque viven en otro host. Buscar
  "rerank" en los 32 da cero resultados y aun así responden HTTP 200. Quien se guíe solo por la
  lista concluirá por error que no hay reranker.
- `llama-3_2-nv-rerankqa-1b-v2` devuelve **HTTP 410 Gone**: fin de vida el 18 de mayo de 2026.
  Precedente concreto de que estos endpoints se retiran.
- **Ninguna página oficial de NVIDIA dice que estos modelos sean gratuitos** ni publica un límite de
  llamadas. Hablan de un *trial service* bajo los *API Trial Terms of Service*. De ahí que los
  límites se midieran en vez de citarlos.
- El entorno de desarrollo **no procesa archivos `.pth`**, así que la instalación editable no surte
  efecto y `import sandbox2v1` falla de forma intermitente. Los comandos documentados llevan
  `PYTHONPATH=src`. Costó un rato de diagnóstico; la pista fue que `_virtualenv` tampoco estaba en
  `sys.modules`.

**Pendiente para la fase 1**

- `network.py` y `red_10_hosts.yaml`: 3 subredes, 10 hosts, ~8 vulnerabilidades ficticias.
- `actions.py`, `telemetry.py`, `engine.py`, `observation.py`.
- Los dos atacantes guionizados.
- **La puerta de salida de la fase 1 es la calibración**: un defensor por reglas simples tiene que
  ganar entre 30 % y 60 % de las semillas. Antes de eso la fase no termina, por mucho código que haya.
