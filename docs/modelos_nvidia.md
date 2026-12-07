# Modelos de NVIDIA: qué se verificó y qué queda pendiente

Verificado el **7 de diciembre de 2026** leyendo las páginas de build.nvidia.com y la referencia
de la API. Fuentes al final.

## Decisión del usuario

Solo endpoints gratuitos del catálogo de build.nvidia.com. Nada de API de pago.

## Lo confirmado en páginas oficiales

| Qué | Valor | Dónde |
| --- | --- | --- |
| Base URL compatible con OpenAI | `https://integrate.api.nvidia.com/v1` | referencia de LLM APIs (actualizada 2026-10-23) y código de ejemplo del catálogo |
| Chat | `POST /v1/chat/completions` | misma referencia |
| Embeddings | `POST /v1/embeddings` | ejemplos de la página de `nemotron-3.5-embed-8b` |
| Reranking | `POST https://ai.api.nvidia.com/v1/retrieval/{publicador}/{modelo}/reranking` | página de `nemotron-3.5-rerank-8b` |

**El reranker está en otro host.** No es `integrate.api.nvidia.com`. Cada modelo de reranking tiene
su propia ruta y el campo `model` del cuerpo debe coincidir con la ruta. Por eso `llm_client.py`
construye esa URL desde una plantilla en `configs/modelos.yaml`.

## Los cinco modelos del plan existen

Todos los nombres que `PLAN.md` propuso aparecen en el catálogo:

| Rol en el proyecto | Identificador de API | Estado |
| --- | --- | --- |
| Defensor principal | `nvidia/nemotron-3.5-lightning-30b-a3b` | confirmado en la referencia de LLM APIs |
| Defensor pequeño (ablación) | `nvidia/nemotron-3.5-bolt-e4b` | confirmado |
| Embeddings | `nvidia/nemotron-3.5-embed-8b` | confirmado en el código de ejemplo |
| Reranking | `nvidia/nemotron-3.5-rerank-8b` | confirmado en el código de ejemplo |
| Atacante LLM (fase 5) | `nvidia/nemotron-3.5-lightning-30b-a3b` | confirmado |

Se eligió `lightning-30b-a3b` como defensor principal y no un modelo mayor porque es una mezcla de
expertos con pocos parámetros activos: con ~10 000 llamadas previstas, la velocidad importa más
que el último punto de capacidad. `nemotron-3-super-120b-a12b` y `nvidia-nemotron-nano-9b-v2`
quedan como reservas en `configs/modelos.yaml`.

**`minimax-m3.1-flash`** aparece en el catálogo, pero su identificador de API no estaba visible
en las páginas leídas, y la referencia de LLM APIs lista `minimaxai/minimax-m2.5` y
`minimaxai/minimax-m2.7` en su lugar. Por eso no se usa todavía; `PLAN.md` lo mencionaba como
opción para el atacante LLM de la fase 5, que es opcional.

## Razonamiento: el hallazgo que cambia el presupuesto

`nemotron-3.5-lightning-30b-a3b` es un **modelo de razonamiento** y razona por defecto. Vuelca el
razonamiento en `reasoning_content` y solo despues escribe `content`. En la primera prueba de humo
gasto los 300 tokens de salida pensando y devolvio `content` vacio con `finish_reason: length`.

Medido el 7 de diciembre de 2026 con el mismo prompt del defensor (`scratchpad/sonda_pensar.py`):

| Variante | `finish_reason` | Tokens de salida | `content` |
| --- | --- | --- | --- |
| Sin cambios, `max_tokens=400` | `length` | 400 | vacio |
| **`chat_template_kwargs: {"thinking": false}`** | `stop` | **84** | JSON valido |
| `/no_think` en el mensaje de sistema | `length` | 400 | vacio |
| Sin cambios, `max_tokens=1500` | `stop` | 1183 | JSON valido |

**Conclusiones:**

1. El interruptor que funciona es `chat_template_kwargs: {"thinking": false}` en el cuerpo del pedido.
   La directiva `/no_think` **no** funciona en este modelo.
2. Razonar cuesta **~14 veces mas tokens de salida** para la misma decision (1183 contra 84), y la
   latencia pasa de ~1 s a 4-13 s. Con ~9 000 decisiones del defensor eso decide si la fase 4 cabe
   o no en el endpoint gratuito.
3. Por eso `chat()` acepta `pensar: bool = False` y el bucle del defensor va sin razonamiento.
   Queda disponible por llamada para la reflexion de fin de episodio (fase 3), donde hay una sola
   llamada por episodio y pensar quizas si valga la pena. Eso se mide cuando llegue la fase 3.
4. El valor de `pensar` entra en la clave de la cache, asi que las respuestas con y sin razonamiento
   nunca se confunden entre si.

## Lo que NO se pudo confirmar

Esto es importante para el presupuesto de la fase 4:

1. **Ninguna página oficial marca un modelo como "gratuito" ni publica precios.** Las páginas de
   modelo describen el servicio como un *trial service* bajo los *NVIDIA API Trial Terms of Service*.
   Esa redacción no declara una cuota gratuita.
2. **Ningún límite de llamadas por minuto aparece en las páginas oficiales.** El número de ~40 rpm
   que se repite en blogs de terceros no se pudo verificar en una fuente de NVIDIA. También se
   reporta que el sistema de créditos se eliminó en 2025 y que los límites varían por modelo.
3. Un blog de terceros contó 38 de 97 modelos del catálogo con endpoint gratuito en octubre de 2026,
   y menciona que el endpoint gratuito de Llama 3.1 8B se marcó para retiro en agosto de 2026.
   No se tomó ningún número de esas fuentes como dato del proyecto.

**Cómo se maneja esa incertidumbre:** el cliente se limita a **30 llamadas por minuto** por defecto
(configurable con `SANDBOX2V1_RPM`), reintenta con espera exponencial ante HTTP 429, y cachea cada
respuesta en disco. Si un modelo desaparece del catálogo, basta cambiar `configs/modelos.yaml`.

## Pendiente: medir los límites reales

No se puede verificar desde fuera de la cuenta. Con la clave puesta en `.env`:

1. Mirar el menú de la cuenta, arriba a la derecha en build.nvidia.com, que según terceros muestra
   el límite de la cuenta.
2. Correr `python -m sandbox2v1.agents.llm_client` y anotar la latencia por llamada.
3. Antes de la fase 4, medir cuántas llamadas seguidas acepta el endpoint antes del primer 429,
   y anotar aquí el número real con la fecha.

| Fecha | Modelo | Límite observado | Nota |
| --- | --- | --- | --- |
| _pendiente_ | | | |

## Fuentes

- [Catálogo de modelos de NVIDIA](https://build.nvidia.com/models)
- [Referencia de LLM APIs de NIM](https://docs.api.nvidia.com/nim/reference/llm-apis)
- [nemotron-3.5-embed-8b](https://build.nvidia.com/qc69jvmznzxy/nemotron-3_5-embed-8b)
- [nemotron-3.5-rerank-8b](https://build.nvidia.com/qc69jvmznzxy/nemotron-3_5-rerank-8b)
- [nvidia-nemotron-nano-9b-v2](https://build.nvidia.com/nvidia/nvidia-nemotron-nano-9b-v2)
- Límites del nivel gratuito: solo fuentes de terceros, sin confirmar. Ver
  [freellmapi.co](https://freellmapi.co/nvidia-nim-rate-limit) y
  [klymentiev.com](https://klymentiev.com/blog/nvidia-nim-free-credits).
