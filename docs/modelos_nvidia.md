# Modelos de NVIDIA: qué se verificó y con qué evidencia

Medido el **7 de diciembre de 2026** con la clave del proyecto. Las cifras de este documento salen
de tres sondas reproducibles que viven en esta misma carpeta; ninguna se estimó.

| Sonda | Qué mide |
| --- | --- |
| `sonda_catalogo.py` | lista de modelos invocables y el interruptor de razonamiento |
| `sonda_limites.py` | embeddings, reranking y el límite con llamadas en paralelo |
| `sonda_secuencial.py` | ritmo sostenido llamando una tras otra |

Decisión del usuario: **solo endpoints gratuitos del catálogo de build.nvidia.com**, sin API de pago.

## 1. Qué se puede llamar de verdad

`GET https://integrate.api.nvidia.com/v1/models` con la clave del proyecto devuelve **32 modelos**.
Esa lista es la fuente autoritativa, no la página del catálogo: la página muestra modelos que solo
se pueden descargar y despliegan en tu propia GPU, y no distingue unos de otros.

Los 32, el 7 de diciembre de 2026:

```
bigcode/starcoder2-15b                          nvidia/llama-3.2-nv-embedqa-1b-v1
fastino/gliner2-pii                             nvidia/nemotron-3-nano-omni-30b-a3b-reasoning
google/gemma-3-12b-it                           nvidia/nemotron-3-ultra-550b-a55b
google/gemma-3-4b-it                            nvidia/nemotron-3.5-bolt-e4b
minimaxai/minimax-m3.1-flash                    nvidia/nemotron-3.5-content-safety
mistralai/mistral-large-4-1t-a52b               nvidia/nemotron-3.5-embed-1b
moonshotai/kimi-k3.1-pro                        nvidia/nemotron-3.5-embed-8b
nvidia/ai-synthetic-video-detector               nvidia/nemotron-3.5-lightning-30b-a3b
nvidia/cosmos-reason2-8b                        nvidia/nemotron-3.5-super-vl-120b-a12b
nvidia/embed-qa-4                               nvidia/nv-embedqa-mistral-7b-v2
nvidia/ising-calibration-1.5-31b                nvidia/nvclip
nvidia/llama-3.1-nemoguard-8b-topic-control     nvidia/riva-translate-4b-instruct-v2
nvidia/llama-3.1-nemotron-safety-guard-8b-v3    perplexity-ai/pplx-decider-v1.3
nvidia/llama-3.2-nemoretriever-1b-vlm-embed-v1  poolside/laguna-xs-2.1
snowflake/arctic-embed-l                        stepfun-ai/step-5-preview
thinkingmachines/inkling-2-small                z-ai/glm-5.3-flash
```

**Dos modelos que `PLAN.md` daba por disponibles no existen en esta lista:**
`nvidia/nemotron-3-super-120b-a12b` y `nvidia/nvidia-nemotron-nano-9b-v2`. Estaban puestos como
reservas del defensor y se reemplazaron por `nemotron-3-ultra-550b-a55b`, `minimax-m3.1-flash` y
`glm-5.3-flash`, los tres sí presentes.

**`minimaxai/minimax-m3.1-flash` sí está** y ahora se conoce su identificador exacto. Era la opción
que el plan mencionaba para el atacante LLM de la fase 5.

## 2. Los modelos elegidos

| Rol | Identificador | Comprobado |
| --- | --- | --- |
| Defensor | `nvidia/nemotron-3.5-lightning-30b-a3b` | responde JSON válido, 46 tokens de salida por decisión |
| Defensor pequeño (ablación) | `nvidia/nemotron-3.5-bolt-e4b` | en la lista de 32 |
| Atacante LLM (fase 5) | `nvidia/nemotron-3.5-lightning-30b-a3b` | responde JSON válido |
| Embeddings | `nvidia/nemotron-3.5-embed-8b` | HTTP 200, **4096 dimensiones** |
| Reranking | `nvidia/nemotron-3.5-rerank-8b` | HTTP 200, devuelve `logit` |

Se eligió `lightning-30b-a3b` como defensor y no `nemotron-3-ultra-550b-a55b` porque es una mezcla
de expertos con pocos parámetros activos y la mediana de latencia medida es de 0,87 s. Con ~10 000
llamadas previstas, la velocidad pesa más que el último punto de capacidad.

### Rutas: el reranker está en otro host

| Operación | Ruta |
| --- | --- |
| Chat | `POST https://integrate.api.nvidia.com/v1/chat/completions` |
| Embeddings | `POST https://integrate.api.nvidia.com/v1/embeddings` |
| Reranking | `POST https://ai.api.nvidia.com/v1/retrieval/nvidia/{modelo}/reranking` |

Por eso **los modelos de reranking no aparecen en `/v1/models`**: la búsqueda de "rerank" en los 32
da cero resultados y aun así `nemotron-3.5-rerank-8b` responde HTTP 200. Si alguien se guía solo por
la lista, concluirá por error que no hay reranker. Cada modelo tiene su propia ruta y el campo
`model` del cuerpo debe coincidir con ella; `llm_client.py` arma esa URL desde una plantilla en
`configs/modelos.yaml`.

Dos detalles del reranker:

- Devuelve `logit`, no un puntaje de 0 a 1, y los valores son **negativos** (se midió −2,76 y −3,51).
  Sirven para ordenar, no como probabilidad. `retrieve.py` solo debe usarlos para ordenar.
- `nvidia/llama-3_2-nv-rerankqa-1b-v2` devuelve **HTTP 410 Gone**: su endpoint llegó al fin de vida
  el 18 de mayo de 2026. Es la prueba de que estos endpoints se retiran, y de por qué el modelo va
  en configuración y no en el código.

## 3. Razonamiento: el hallazgo que más cambia el presupuesto

`nemotron-3.5-lightning-30b-a3b` es un **modelo de razonamiento y razona por defecto**. Vuelca el
razonamiento en `reasoning_content` y solo después escribe `content`. En la primera prueba de humo
gastó los 300 tokens de salida pensando y devolvió `content` vacío con `finish_reason: length`:
un defensor que nunca decide nada.

Las cinco variantes, mismo prompt, `max_tokens=400`:

| Variante | `finish_reason` | Tokens salida | `reasoning_content` | `content` |
| --- | --- | --- | --- | --- |
| Sin parámetro (control) | `length` | 400 | 1638 ch | **vacío** |
| `chat_template_kwargs: {"thinking": false}` | `stop` | 11 | 0 | JSON válido |
| `chat_template_kwargs: {"enable_thinking": false}` | `stop` | 11 | 0 | JSON válido |
| Ambas llaves en `false` | `stop` | 11 | 0 | JSON válido |
| `{"enable_thinking": true}` | `stop` | 386 | 1332 ch | JSON válido |
| `/no_think` en el mensaje de sistema | `length` | 400 | 1476 ch | **vacío** |

**Conclusiones:**

1. Las dos llaves funcionan: `thinking` y `enable_thinking`. La documentada en la página del modelo
   es `enable_thinking`. `llm_client.py` **manda las dos**, porque mandar ambas no falla y así da
   igual cuál honre cada modelo del catálogo.
2. La directiva `/no_think` en el prompt **no funciona** en este modelo. Hay que usar el cuerpo del pedido.
   En una segunda corrida de la misma sonda, el control con razonamiento y `max_tokens=1500`
   tampoco alcanzó a escribir nada: 5893 caracteres de razonamiento y `content` vacío. Con el
   razonamiento activo, **el costo por decisión no está acotado**, así que no basta con subir
   `max_tokens`: hay que apagarlo.
3. Razonar cuesta **~14 veces más tokens de salida** para la misma decisión (1183 contra 46) y la
   latencia pasa de ~0,9 s a entre 4 y 13 s. Con ~9 000 decisiones del defensor, eso decide si la
   fase 4 cabe o no en el endpoint.
4. `chat()` acepta `pensar: bool = False` y el bucle del defensor va sin razonamiento. Queda
   disponible por llamada para la reflexión de fin de episodio (fase 3), donde hay una sola llamada
   por episodio y pensar quizá sí valga la pena. Eso se mide cuando llegue la fase 3, no se asume.
5. El valor de `pensar` entra en la clave de la caché, así que las respuestas con y sin razonamiento
   nunca se confunden.

## 4. Límites reales: el cuello es la concurrencia

Esto es lo que ninguna página de NVIDIA publica y que hubo que medir.

**En paralelo (12 hilos, 90 llamadas, `max_tokens=1`):**

| Resultado | Valor |
| --- | --- |
| Éxitos | 28 de 90 |
| Rechazos HTTP 429 | 62 |
| Primer 429 | a los 0,51 s, **después de 1 solo éxito** |
| Cabecera `retry-after` | ausente |

**En secuencia (45 llamadas seguidas, sin pausas, sin limitador):**

| Resultado | Valor |
| --- | --- |
| Éxitos | **45 de 45** |
| Rechazos | **0** |
| Ritmo logrado | **54,8 llamadas por minuto** |
| Latencia mediana | 0,87 s (p90 1,18 s; máxima 7,26 s) |
| Tokens de salida | 46,4 por decisión |

**Conclusión operativa:** el límite no es un cupo por minuto, es un tope de peticiones
simultáneas, y es muy bajo. A 55 llamadas por minuto en secuencia no aparece un solo 429.

Por eso:

- Los episodios corren **en secuencia, nunca en paralelo**. No se paralelizan semillas ni condiciones.
- El limitador del cliente se subió de 30 a **60 llamadas por minuto**: queda como red de seguridad
  por encima de lo medido, no como freno.
- Los reintentos con espera exponencial siguen siendo necesarios, porque el endpoint no manda
  `retry-after` y hay que adivinar la espera.
- Proyección de la fase 4: **~3,0 horas** de reloj para 10 000 llamadas secuenciales. Cabe de sobra.

## 5. Lo que NO dice ninguna página oficial

Se leyeron la página del catálogo, las de `lightning-30b-a3b`, `bolt-e4b`, `embed-8b` y
`rerank-8b`, la referencia de LLM APIs y la documentación de NIM:

1. **Ninguna página dice que estos modelos sean gratuitos**, ni declara una cuota, ni menciona
   créditos. Lo que sí dicen, literal en la página de Lightning: *"The trial service is governed by
   the NVIDIA API Trial Terms of Service"*. En la de Bolt: *"Use of the API is governed by the NVIDIA
   API Trial Terms of Service"*. Es un servicio de prueba, no un nivel gratuito documentado.
2. **Ninguna publica un límite de llamadas.** De ahí la sección 4.
3. **El catálogo no distingue** los modelos con endpoint invocable de los que solo se descargan,
   ni da un total. Por eso la fuente de verdad es `/v1/models`.
4. El texto de los *Trial Terms* no se leyó, así que **si el uso en producción está permitido es un
   dato que no tenemos**. Para este proyecto no importa: es investigación académica.

**Consecuencia para el proyecto:** el acceso puede cambiar o cortarse sin aviso, y ya hay precedente
(el 410 del reranker viejo). Las mitigaciones son las que ya están en el código: el modelo sale de
configuración, hay reservas verificadas, cada respuesta se cachea en disco y toda tabla del informe
se reconstruye desde los JSONL sin volver a llamar al endpoint.

## 6. Datos de los modelos elegidos

De las páginas del catálogo, no medidos:

| Modelo | Contexto | Notas de la página |
| --- | --- | --- |
| `nemotron-3.5-lightning-30b-a3b` | hasta 1 M de tokens | NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4, publicado 11-ago-2026, licencia OpenMDW 1.1, razonamiento soportado |
| `nemotron-3.5-bolt-e4b` | hasta 64 K tokens | Nemotron-3.5-Bolt-E4B-BF16, post-entrenamiento de Gemma-4-E4B, Apache 2.0, razonamiento soportado. La página lo describe pensado "primarily for customization and post-training rather than direct production inference": como ablación de defensor pequeño sirve, pero conviene no sacar conclusiones fuertes de él |
| `nemotron-3.5-embed-8b` | — | 4096 dimensiones, medido |

El límite de tokens de salida no aparece documentado en ninguna de las páginas leídas.

## 7. Cómo repetir estas mediciones

```bash
PYTHONPATH=src .venv/bin/python docs/sonda_catalogo.py     # lista de 32 + interruptor de razonamiento
PYTHONPATH=src .venv/bin/python docs/sonda_limites.py      # embed, rerank y rafaga en paralelo
PYTHONPATH=src .venv/bin/python docs/sonda_secuencial.py   # ritmo secuencial sostenido
```

`sonda_limites.py` manda 90 llamadas en paralelo a propósito para provocar los 429. Son llamadas de
un token: cuestan poco, pero no la corras sin motivo.

Si una cifra de este documento cambia, anótala aquí con la fecha en vez de sobreescribir la vieja:
saber que el acceso cambió es un dato del proyecto.

| Fecha | Qué cambió |
| --- | --- |
| 7-dic-2026 | primera medición completa (secciones 1 a 6) |

## 8. Fuentes

- [Catálogo de modelos de NVIDIA](https://build.nvidia.com/models)
- [Referencia de LLM APIs de NIM](https://docs.api.nvidia.com/nim/reference/llm-apis)
- [nemotron-3.5-lightning-30b-a3b](https://build.nvidia.com/nvidia/nemotron-3.5-lightning-30b-a3b)
- [nemotron-3.5-bolt-e4b](https://build.nvidia.com/nvidia/nemotron-3.5-bolt-e4b)
- [nemotron-3.5-embed-8b](https://build.nvidia.com/qc69jvmznzxy/nemotron-3_5-embed-8b)
- [nemotron-3.5-rerank-8b](https://build.nvidia.com/qc69jvmznzxy/nemotron-3_5-rerank-8b)
- `GET /v1/models` del propio endpoint, que es la fuente autoritativa de qué se puede llamar
