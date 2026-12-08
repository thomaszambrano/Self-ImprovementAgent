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

## Semana 2 · 7 de diciembre de 2026 · Fase 1 terminada

**Hecho**

- `env/network.py` y `configs/scenarios/red_10_hosts.yaml`: 3 subredes, 10 hosts, 8 vulnerabilidades
  ficticias. El escenario se valida al cargar: una vulnerabilidad que no existe, un host en una
  subred inexistente o una vuln cuyo servicio el host no expone fallan con un mensaje claro en vez
  de producir un escenario silenciosamente imposible de ganar.
- `env/actions.py`: catálogo cerrado. Los validadores de Pydantic hacen **imposible construir** una
  acción mal formada, así que el motor no reparte comprobaciones por todas partes.
- `env/telemetry.py`, `env/engine.py`, `env/observation.py`, `agents/base.py`,
  `agents/scripted_attackers.py` y `agents/baseline_defenders.py`.
- 22 pruebas nuevas (33 en total), incluidas las tres de la puerta de salida y cinco de no-fuga.

**Medido** (`docs/sonda_calibracion.py`, 200 semillas)

| Defensor | Gana | Turnos | Comprometidos | Falsos pos. | Detección |
| --- | --- | --- | --- | --- | --- |
| pasivo | 0 % | 24,1 | 7,8 | 0,0 | — |
| reglas | **54 %** | 29,5 | 2,4 | 0,0 | 9,8 |
| aisla_todo | 100 % | 9,0 | 0,0 | 5,2 | 6,6 |

El 54 % está dentro de la banda 30-60 % que pide el plan: **la fase 1 cierra por este número**, no
por tener el código escrito.

**Decidido**

- **Flujos de azar separados por subsistema** (`semilla:nombre`). Así las tiradas del sigiloso no se
  desplazan porque el ruidoso actuó antes, ni el ruido de la telemetría se mueve porque hubo un
  exploit más. Lo que esto *no* promete: que dos defensores distintos vean las mismas tiradas, porque
  el número de tiradas depende de cuántas acciones se intenten. La independencia alcanzable es entre
  subsistemas, y es la que importa para comparar condiciones.
- **Las alertas falsas son indistinguibles de las verdaderas**: mismos tipos, mismas severidades, y
  pueden caer sobre cualquier host. Si sólo cayeran sobre hosts limpios, cualquier alerta probaría
  compromiso.
- **Una sola política de atacante guiada por perfil de datos** (`configs/agents/atacante_*.yaml`) en
  vez de dos clases. Lo que los separa —ritmo, cómo ordenan las vulnerabilidades candidatas, si
  escanean hosts o subredes— es configuración.
- Se agregó `esperar` al catálogo de ataque, que no está en `PLAN.md`. Es la ausencia de acción, no
  una capacidad nueva: el sigiloso la necesita para avanzar lento y queda registrada en el JSONL.

**Sorpresas y correcciones**

- **El primer episodio duró 9 turnos y los dos atacantes se portaban casi igual.** `moverse_lateral`
  permitía pivotar a un host nunca visto, así que el atacante saltaba de subred en subred sin
  reconocimiento. Ahora usar credenciales exige haber descubierto el destino. Eso fuerza el escaneo,
  que es precisamente lo que distingue a los dos perfiles.
- **El defensor por reglas terminaba con 0,0 falsos positivos y ganaba el 70 %.** Ese cero delató un
  defecto de fondo: `investigar_host` devolvía la verdad con certeza, así que «investigar y aislar
  sólo lo confirmado» era infalible — y el atacante sigiloso no era sigiloso en absoluto. Se agregó
  `evasion` por atacante (sigiloso 0,55, ruidoso 0,15). Sin esto la métrica de falsos positivos no
  medía nada.
- **Subir el ruido de fondo casi no debilita al defensor** (61 % → 47 % al duplicarlo). Las alertas
  falsas se reparten uniformes entre 10 hosts mientras el ataque concentra las suyas, así que el
  máximo de sospecha sigue destacando. Ahogar en ruido no es una perilla de dificultad útil aquí.
- El defensor por reglas sigue en 0,0 falsos positivos porque sólo aísla lo confirmado. Ahora eso es
  una elección conservadora suya y no un defecto del entorno: con investigación falible, aislar por
  sospecha ya puede equivocarse. El defensor LLM de la fase 2 probablemente lo haga.

**Pendiente para la fase 2**

- `agents/llm_defender.py` y `prompts/defensor_v1.md`: JSON con `accion`, `objetivo` y `razon`,
  validado con Pydantic; un reintento y luego `no_hacer_nada` contado como error.
- `eval/metrics.py` y `runner/episode.py` con el JSONL por episodio.
- Decidir si una detección cuenta sólo por contención (aislar o restaurar) o también por investigar.
  El motor ya registra lo necesario para calcularlo de las dos formas, así que la decisión no está
  clavada en el código.

## Semana 2 · 7 de diciembre de 2026 · Eje de agresividad e informe gráfico

**Hecho.** La fase 1 quedó subida al repositorio (`aea3d7a`). Encima se añadió un eje de
agresividad configurable para los atacantes (`agresividad: 0..3` en el perfil), la sonda
`docs/sonda_agresividad.py` que lo mide, y `src/sandbox2v1/eval/report.py`, que genera un
informe gráfico en HTML con SVG escrito a mano. 45 pruebas pasan.

**Medido.** 200 semillas por celda, defensor por reglas:

| nivel | factor de evasión | el defensor por reglas gana | hosts comprometidos | primera detección |
| --- | --- | --- | --- | --- |
| 0 contenida | ×0,7 | 78 % | 1,7 | turno 11,8 |
| 1 normal | ×1,0 | 53 % | 2,4 | turno 9,8 |
| 2 alta | ×1,5 | 38 % | 3,1 | turno 10,3 |
| 3 máxima | ×2,2 | 32 % | 3,6 | turno 10,9 |

**Sorpresa.** Las perillas evidentes de agresividad hacen al atacante *peor*. Escalar
privilegios apenas tiene acceso le regala 7 puntos al defensor, porque gasta turnos y
enciende alertas; ignorar el ruido al elegir vulnerabilidad le regala 2 más; filtrar
objetivos por cercanía a los datos no hace absolutamente nada, porque la política ya
ordenaba por distancia. El cuello de botella no es la velocidad del atacante sino el
turno en que lo detectan, clavado en ~9,7 con casi cualquier política. Las tres perillas
se borraron del código: el resultado está aquí y en `docs/diseno.md`, y el código en el
historial de git.

**Decidido.** La agresividad se implementa sobre la evasión, que es un parámetro del
escenario, no de la política. `preparar()` es el punto de entrada único para que escenario
y política no puedan quedar en niveles distintos. El nivel 1 sigue siendo el valor por
defecto, así que la calibración de la fase 1 no se movió.

**Decidido.** Las gráficas se escriben en SVG a mano en vez de matplotlib: añadir una
dependencia pide confirmación, y de esta forma el informe se abre sin entorno y se
versiona como texto. `curva_aprendizaje()` levanta una excepción si una condición viene
sin episodios, para que ninguna versión del informe muestre una curva que no salió de
episodios corridos.

**Pendiente.** Fase 2: el defensor LLM sin memoria, `prompts/defensor_v1.md`,
`eval/metrics.py` y el runner con salida JSONL. La curva A/B/C no se puede dibujar hasta
que existan la fase 2 y la fase 3.
