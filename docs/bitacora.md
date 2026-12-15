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

## Semana 2 · 8 de diciembre de 2026 · Fase 2: el defensor LLM y las métricas

**Hecho.** Existe el defensor LLM (`agents/llm_defender.py`), el prompt versionado
(`prompts/defensor_v1.md` y `v2.md`), las métricas (`eval/metrics.py`) y el runner con
salida JSONL (`runner/episode.py`). Las dos líneas base están corridas sobre las mismas
20 semillas, el mismo escenario y el mismo nivel de agresividad. 91 pruebas pasan.

**Medido.** Semillas 0-19, escenario `red_10_hosts`, agresividad 1, prompt `defensor_v2`,
modelo `nvidia/nemotron-3.5-lightning-30b-a3b`:

| experimento | n | gana | hosts comprometidos | falsos positivos | turno 1.ª detección | % atacantes detectados | errores JSON | tokens in / out |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| base_reglas | 20 | 60% | 2.0 ± 1.9 | 0.0 ± 0.0 | 10.1 ± 6.3 | 92% | 0 | 0 / 0 |
| A_sin_memoria | 20 | 90% | 1.6 ± 1.8 | 7.5 ± 5.8 | 8.2 ± 6.4 | 98% | 0 | 867.608 / 37.747 |

La tabla se rehace sin volver a correr nada:

```
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/base_reglas.yaml --tabla --comparar A_sin_memoria
```

**Lo que dice la tabla.** El defensor LLM gana 90% contra el
60% del defensor por reglas, detecta más atacantes
(98% contra 92%) y los detecta
antes (8.2 contra 10.1).
Y lo paga con **7.5 falsos positivos por episodio contra
0,0**. No es que sea mejor defensor: es un defensor con otro umbral. El de reglas solo
aísla lo que la investigación confirmó, así que nunca se equivoca y por eso llega tarde; el
LLM aísla por sospecha, así que llega antes y se equivoca mucho. Con la desviación que hay
en falsos positivos (5.8 sobre 20 semillas), la diferencia
en victorias es la única que se sostiene sola; las demás van en la dirección esperada pero
con las bandas solapadas. **Esto es la línea base, no un resultado**: la pregunta de la
fase 3 es si la reflexión baja los falsos positivos sin devolver la detección al turno
10.

**Decidido: qué cuenta como detección.** Solo contener (aislar o restaurar) un host
realmente comprometido. Investigar es mirar, y un defensor que investigue todo y no actúe
nunca saldría con detecciones perfectas y cero falsos positivos — el comportamiento que no
queremos premiar. Hay una prueba que lo fija.

**Corregido: `demora_confirmar_a_contener` no sirve como métrica de la fase 3.** Se añadió
pensando que la distancia entre confirmar por investigación y contener de verdad era justo
lo que una reflexión útil debería acortar. Los datos dicen que no hay nada que acortar: en
**14 de los 16** episodios con dato la demora es de **exactamente 1 turno**
—confirma y contiene al turno siguiente, que es el mínimo posible—, en 2 es negativa
porque contuvo por sospecha antes de confirmar, y en 4 episodios nunca
confirmó y aun así detectó. La media de esas dos poblaciones juntas sale cerca de cero y no
describe ninguna de las dos, así que la métrica se queda registrada en el JSONL pero no es
la que se va a mirar. La que tiene recorrido es falsos positivos, que va de 0 a
18 según la semilla.

**Sorpresa: el prompt v1 medía lo que no era.** Con v1, semilla 0, el defensor acumuló 14
falsos positivos en 40 turnos. Al abrir el JSONL, **11 de los 14 fueron volver a aislar un
host que él mismo ya había aislado**, marcado `[AISLADO]` en su propia observación. Solo 3
fueron errores de juicio. Eso no es razonamiento defensivo malo: es no saber qué significa
una marca que tiene delante. De haberlo dejado así, la comparación A/B/C de la fase 3
habría dicho sobre todo si la memoria le enseña a leer su propia observación.

**Decidido: v2 añade mecánica, no táctica.** `defensor_v2.md` explica qué es un host
aislado y por qué volver a tocarlo gasta el turno. No dice a quién aislar, en qué orden, ni
cuándo investigar en vez de contener. Si el prompt trajera la estrategia, el experimento
mediría el prompt y no al defensor. Efecto en la misma semilla: 14 → 5 falsos positivos,
3 → 0 hosts comprometidos, episodio cerrado en el turno 22 por quedarse los atacantes sin
acceso en vez de agotar los 40. `defensor_v1.md` queda intacto en el repositorio: es el
registro de qué vieron las corridas hechas con v1.

**Decidido: 20 semillas, no 5.** `PLAN.md` pide 5 como mínimo. Con las semillas 0-4 el
defensor por reglas gana 5 de 5, cuando su tasa sobre 200 semillas es 53 %: un bloque fácil
por azar (0,53⁵ ≈ 4 %), y con la línea base en el techo ninguna diferencia es medible. Las
0-19 están fijadas a priori —las primeras veinte, no elegidas por su resultado— y ahí la
línea base gana 60%, dentro de la banda 30-60 %. Esa lista se reusa en
B y C.

**Decidido: un JSON malo no rompe el episodio.** Pydantic es la única puerta de entrada; si
falla hay un reintento con el error delante, y si vuelve a fallar la acción es
`no_hacer_nada` contada como error de formato. El fallback es pasar turno a propósito: un
defensor que no sabe responder no debería parecer mejor de lo que es. En los
20 episodios corridos hubo **0 errores de formato**.

**Cambio en el motor.** Se añadió `datos` al registro de cada acción. Sin él, el hallazgo
de una investigación —la única información real que recibe el defensor— no quedaba en el
JSONL y el episodio no se podía auditar sin volver a correrlo. Es aditivo: ningún campo
existente cambia de significado.

**Coste.** 45.268 tokens por episodio de media en la condición A
(905.355 en total por las 20 semillas), con `pensar=False`. Las llamadas van en
serie: el endpoint aguanta ~55 por minuto así y rechaza dos tercios de 90 en paralelo.

**Error de diagnóstico, anotado porque costó horas.** La corrida de la condición A dejó dos
huecos enormes en las marcas de tiempo de `runs/`: 3,5 h entre `ep_0010` y `ep_0011`, y
9,5 h entre `ep_0016` y `ep_0017`. Se diagnosticó como una conexión colgada contra el
endpoint —la hipótesis encajaba, porque una sonda directa respondía en 0,6 s— y se añadió
un tope de reloj por episodio. Era falso. `pmset -g log` dice que el Mac entró en *Idle
Sleep* a las 20:06:40, nueve segundos después de escribir `ep_0010`, y que despertó a las
23:32; el segundo hueco es la noche entera, con el despertar a las 09:39:57 por actividad
del usuario y el episodio siguiente escrito a las 09:41:27. El endpoint nunca se colgó: el
proceso simplemente no corrió. **Lección metodológica:** un hueco en las marcas de tiempo
de un JSONL no dice nada sobre el servicio remoto hasta haber descartado que la máquina
estuvo suspendida, y una corrida larga va con `caffeinate -i`. El tope de reloj
(`--limite-episodio`, 900 s) se queda como red de seguridad —un episodio que lo cruce muere
sin línea de métricas, así que no puede entrar en ninguna tabla—, pero **no se le ha visto
dispararse nunca** y no protege contra esto: `signal.alarm` no avanza mientras el sistema
está suspendido.

**Pendiente.** Fase 3: reflexión, memoria y recuperación. La curva de aprendizaje A/B/C
sigue sin poder dibujarse hasta que existan B y C; `curva_aprendizaje()` levanta una
excepción si una condición viene vacía.

## Semana 2 · 8 de diciembre de 2026 · El visor de episodios y la foto por turno

**Hecho.** El JSONL guarda una foto por turno (línea `estado`) y `eval/replay.py` la
convierte en una página que reproduce el episodio: las subredes como capas en el sentido
en que avanza el atacante, los hosts como nodos y cada acción como un pulso. `--ver` en el
runner genera el visor al acabar una corrida. 103 pruebas pasan.

**Pedido.** «Una simulación gráfica, del tipo de las de redes neuronales, manteniendo la
información importante y no sólo lo gráfico.» El informe de la fase 1 ya dibujaba medias
por condición; lo que faltaba era poder mirar **un** episodio y entender qué pasó dentro.

**Decidido: la frontera de información va en el archivo, no en el dibujo.** Cada línea
`estado` tiene dos ramas que no se mezclan: `verdad` y `defensor`. Si el visor tuviera que
reconstruir qué sabía el defensor a partir de la verdad, el primer error de reconstrucción
sería invisible. Así la separación es verificable: hay una prueba que recorre todas las
fotos y falla si un host comprometido aparece en la rama del defensor sin que éste lo haya
investigado, aislado o recibido una alerta suya.

**Medido: la foto no cambia el motor.** Las 20 semillas de `base_reglas` se volvieron a
correr con la foto puesta y dan exactamente lo mismo que antes: 60 % de victorias, 2,0 ±
1,9 hosts comprometidos, primera detección en 10,1 ± 6,3, 92 % de atacantes detectados.
20 de 20 episodios llevan ya la foto, 562 turnos en total.

**Error, corregido: la red se dibujaba al revés.** La primera versión ordenaba las capas
por «quién alcanza a quién», y salía crítica → servidores → usuarios: el movimiento
lateral se leía de derecha a izquierda. El motivo es que el alcance entre subredes es casi
simétrico (servidores alcanza usuarios y usuarios alcanza servidores), así que mirarlo sin
un origen no distingue la ida de la vuelta. Ahora la profundidad de una capa es su
distancia en saltos desde donde los atacantes entran de verdad,
`escenario.atacantes[*].host`, que es un dato del escenario y no una suposición del visor.

**Error, corregido: el halo de alerta no se olvidaba.** Acumulaba la severidad máxima vista
por host y nunca bajaba, así que a los pocos turnos toda la red estaba encendida y el halo
dejaba de informar. Ahora decae un 28 % por turno: lo que se ve es dónde está la atención
del defensor **ahora**, no dónde estuvo alguna vez.

**Lo que la vista enseña y la tabla no.** En la semilla 7 de `base_reglas`, hacia el
turno 17, el defensor tiene cuatro hosts aislados y cero falsos positivos —en la tabla es
un defensor impecable— mientras `pc-03` y `srv-web-01` siguen comprometidos sin que él lo
sepa. Ese es el punto ciego, y es la variable que la fase 3 quiere mover.

**Pendiente, y cuesta.** Los 20 episodios de la condición A se grabaron antes de que
existiera la foto, así que el visor los abre con un aviso y sin estado. Rehacerlos son
~905.355 tokens de API; no se hace sin decidirlo a propósito.

## Semana 3 · 8 de diciembre de 2026 · El almacén de memoria, antes de gastar un token

La fase 3 tiene cuatro pasos y solo dos de ellos llaman al modelo. Se hicieron primero los
otros dos: el esquema de la memoria y las tres configuraciones. Así, cuando llegue el
momento de pagar las llamadas de reflexión y recuperación, lo que se paga es solo eso y no
el descubrimiento de que la tabla estaba mal.

**La condición A no lee la memoria, y es una prueba.** El «Terminado cuando» de la fase lo
pide literalmente. Para que sea comprobable de un vistazo, qué guarda cada condición vive
en un diccionario (`CONTENIDO_MEMORIA`) y no en condicionales repartidos por el runner:
A → nada, B → el resumen crudo, C → la reflexión validada. Hay además una prueba de que ese
mapa cubre exactamente las tres condiciones de `CONDICIONES`, así que una cuarta condición
futura no puede colarse sin decir qué hace con la memoria.

**La validación de la reflexión es código.** Tres filtros, los tres duros: citar un tipo de
alerta que ocurrió **en ese episodio**, recomendar una acción del catálogo cerrado y no
pasar de 120 palabras. El primero es el que importa: «hay que investigar antes de aislar»
no cita ninguna señal, así que no se guarda. El riesgo número uno del proyecto no es que la
memoria falle, es que se llene de frases que suenan bien y no cambian ninguna decisión; si
eso pasa, la fase 4 mide la verbosidad del modelo.

**Decisión: una reflexión nueva nace con utilidad 1,0.** La utilidad es
`veces_util / veces_recuperada`, y con cero recuperaciones la fracción no existe. Si se
tomara como 0,0 quedaría por debajo del umbral de archivo (0,3) sin haber tenido ocasión de
servir, y la memoria se vaciaría sola antes de la primera recuperación. Archivar, además,
pone una bandera: la fila sigue ahí para el análisis, solo deja de entrar al prompt.

**Una sola puerta de lectura.** `candidatas(condicion, semilla)` es la única forma de sacar
reflexiones del almacén, y lleva la clave siempre. No hay una función que devuelva «todas»,
así que contaminar una secuencia con otra exigiría salirse de la API del módulo. Dos
pruebas lo fijan, una por semilla y otra por condición.

**B existe para que C signifique algo.** Las tres configuraciones comparten escenario,
agresividad, semillas (0 a 19, en el mismo orden), versión de prompt, modelo y temperatura;
una prueba parametrizada las carga y las compara campo por campo. Sin B, si C gana no se
sabría si la mejora viene de reflexionar o solo de tener más contexto delante.

**Estado.** 52 pruebas nuevas, 155 en total, todas pasan. Falta la mitad que cuesta:
`prompts/reflexion_v1.md` y `memory/reflect.py` (la llamada de reflexión, con un reintento)
y `memory/retrieve.py` (embeber, 20 candidatas por coseno, reordenar, 3 al prompt). El
criterio de la fase son 10 episodios de C: unos 450.000 tokens contando lo medido en A
(45.268 por episodio), más las reflexiones.

## Semana 3 · 8 de diciembre de 2026 · El bucle cerrado, sin gastar un token todavía

Los dos pasos que faltaban de la fase 3: la llamada de reflexión y la recuperación. Y el cableado
en el runner, que es lo que convierte tres módulos en un experimento. Todo probado con dobles: 53
pruebas nuevas, 208 en total, y ni una llamada al endpoint.

**El cuello de botella es el experimento.** Al cerrar un episodio se le revela la verdad al
defensor —quién estaba comprometido, por qué atacante, cuáles de sus contenciones fueron falsos
positivos— y de ahí sale una lección de 120 palabras como mucho, que solo se guarda si cita un
tipo de alerta que de verdad ocurrió. Eso es lo único que viaja al episodio siguiente. Si viajara
el informe entero, C ganaría por tener más contexto delante y no por reflexionar, que es
exactamente lo que B está puesto a descartar. Por eso el resumen crudo de B es la misma función,
sin pedir lección.

**Un error del informe que habría envenenado las lecciones.** Una acción que el motor rechazó
—aislar un host que no existe— se marcaba como «falso positivo, el host estaba limpio». El informe
le contaba al defensor un error que no había cometido. Lo encontró una prueba del informe, no una
del motor, y ahora el fallo se comprueba antes que el veredicto.

**La primera recuperación no gasta llamada.** Dentro de una secuencia el escenario es constante, así
que un vector sobre el escenario no distingue entre lecciones. El bloque del turno 0 son las
lecciones de más evidencia, elegidas localmente; la primera recuperación de verdad espera al turno
3, cuando ya hay alertas. Se repite en el turno 10 porque el patrón cambia a mitad: el ruidoso cae
pronto y el sigiloso aparece después.

**Un problema de orden que no dio ningún fallo.** Las recuperaciones pasan durante el episodio,
pero la ficha del episodio solo existe después, cuando ya hay métricas. Registrarlas en el momento
no tenía de qué colgar, y sin eso no se puede repartir crédito a ninguna lección ni atribuir nada
en el análisis. Ahora se acumulan y se vuelcan cuando la ficha existe.

**El orden del cierre, que tampoco es intercambiable.** La media móvil se calcula antes de guardar
la ficha: si no, el episodio entra en la media contra la que se juzga a sí mismo. Y la reflexión va
después de escribir el JSONL completo, en un gancho: un fallo del endpoint de reflexión no puede
dejar a medias un episodio que ya está medido. Tres pruebas comprueban que una lección inválida, un
embedding caído o un episodio cortado no tumban la secuencia.

**Lo que esta fase no va a poder afirmar.** Dentro de una semilla, los 10 episodios corren el mismo
escenario con los mismos guiones. Si C mejora, la explicación honesta puede ser memorización de esa
trayectoria y no habilidad transferible. La prueba de generalización es evaluar la memoria de una
secuencia en una semilla que no vio nunca; es una decisión de la fase 4 y está anotada como riesgo
de diseño.

**Estado.** El código del bucle está completo y probado en seco. Falta lo que cuesta: la corrida de
10 episodios de C que pide el criterio de la fase, unos 450.000 tokens según lo medido en A (45.268
por episodio) más las reflexiones. Antes de eso hay dos decisiones de rejilla: A se queda en 1
episodio por semilla y el control de la fase 4 tendrá que correrse con otro nombre, porque mezclar
`ep_0000.jsonl` con `ep_0000_00.jsonl` en la misma tabla sería mezclar dos rejillas distintas.

## Semana 3 · 9 de diciembre de 2026 · La primera corrida real de C: el bucle cierra, el crédito no

Diez episodios de la condición C en la semilla 3, en serie, 560 segundos, 432.827 tokens de entrada
y 20.146 de salida. Es la primera vez que el bucle corre de verdad contra el endpoint.

| ep | turnos | compr | falsos+ | det (sig/ruid) | lecciones en el bloque | reflexión |
|----|--------|-------|---------|----------------|------------------------|-----------|
| 0 | 21 | 5 | 12 | 2/8 | 0 | nueva |
| 1 | 40 | 1 | 29 | 20/4 | 1 | nueva |
| 2 | 40 | 1 | 32 | 13/4 | 2 | nueva |
| 3 | 12 | 0 | 6 | 11/4 | 2 | nueva |
| 4 | 14 | 0 | 7 | 13/4 | 2 | nueva |
| 5 | 21 | 0 | 12 | 14/5 | 3 | nueva |
| 6 | 18 | 0 | 5 | 14/5 | 3 | fusionada |
| 7 | 18 | 0 | 5 | 14/5 | 3 | fusionada |
| 8 | 34 | 0 | 20 | 5/8 | 3 | fusionada |
| 9 | 28 | 0 | 14 | 2/4 | 2 | fusionada |

**El criterio de la fase se cumple en los tres puntos.** Diez reflexiones válidas, todas al primer
intento, cada una citando un tipo de alerta real y un host real (1.585 a 2.173 tokens de entrada,
155 a 176 de salida por reflexión). Cada episodio deja en el JSONL sus tres eventos de recuperación
—turno 0 por evidencia, turnos 3 y 10 por similitud más rerank— y las 70 filas correspondientes en
la tabla `recuperaciones`. La prueba de que A no abre la memoria sigue pasando, con dobles que
explotan si alguien los llama: 208 pruebas en verde.

**La deduplicación funciona.** Seis lecciones distintas de diez reflexiones: a partir del episodio 6
el defensor repite lo que ya había aprendido y la fusión lo detecta en vez de acumular copias. El
bloque se queda en tres lecciones y 880 caracteres, no crece sin control.

**Los comprometidos caen, los falsos positivos no.** `hosts_comprometidos` va 5, 1, 1 y luego cero
en los últimos siete episodios. Pero `falsos_positivos` oscila hacia arriba: 12, 29, 32, 6, 7, 12,
5, 5, 20, 14. Y es un conteo absoluto, confundido con la longitud del episodio: por turno queda
0,57 0,73 0,80 0,50 0,50 0,57 0,28 0,28 0,59 0,50, que es casi plano. La lectura honesta es que el
defensor con memoria aísla más y más pronto; eso le salva los hosts y le cuesta precisión. Con una
sola semilla y sin el B correspondiente, no hay nada que afirmar: esto es evidencia de que el bucle
funciona, no de que la reflexión sirva.

**El crédito está mal medido, y la corrida lo dejó ver.** Al final de la secuencia las seis lecciones
están archivadas, con utilidades de 0,00 a 0,29. No es que todas fueran malas: `veces_recuperada`
sube una vez por cada evento de recuperación (hasta tres por episodio) y `veces_util` sube como
máximo una vez por episodio, así que el techo de `utilidad` es 1/3 ≈ 0,33 y el umbral de archivo es
0,30. Una lección tendría que acertar en nueve de cada diez episodios en que aparece solo para
sobrevivir. El arreglo es comparar episodios con episodios —episodios distintos en que se recuperó
contra episodios en que recibió crédito— y no eventos contra episodios. Es un cambio en la
contabilidad de utilidad, así que queda anotado para decidirlo antes de la fase 4; archivar no borra
nada, de modo que la corrida sigue siendo analizable tal como está.

## Semana 3 · 9 de diciembre de 2026 · Cinco defectos encontrados en revisión, y la métrica principal que el código no estaba calculando

Una revisión del repositorio encontró cinco defectos. Los cinco eran reales. Uno es más
grave de lo que parecía, porque el código llevaba desde la fase 2 calculando algo distinto
de lo que `docs/protocolo.md` tiene preregistrado desde la fase 0.

**La métrica principal no se estaba midiendo.** El protocolo dice, en su §4: la métrica
principal son los turnos hasta la primera detección correcta del atacante **sigiloso**, y
«si nunca ocurre, se registra 40 (censurado) y se reporta aparte el porcentaje de censura».
`resumen()` hacía otras dos cosas: promediaba los dos atacantes juntos, y descartaba los
episodios sin detección en vez de censurarlos. Las dos sesgan en la misma dirección: un
defensor que detecta al sigiloso dos veces de diez, pero rápido, salía con mejor media que
uno que lo detecta siempre. Con los datos que ya hay el sesgo era moderado (5 % de censura
en A, 15 % en el defensor por reglas), pero era un sesgo a favor de fallar. Ahora la tabla
tiene una columna por atacante, el sigiloso censurado en el tope de turnos, y su porcentaje
de censura al lado, porque sin ese porcentaje la media no se puede leer.

De paso corrige algo que yo mismo había escrito mal en las notas de la fase 2 y repetí al
cerrar la fase 3: que la métrica con la que mediríamos era `falsos_positivos`, porque es la
que tiene más rango. Tener más rango no la convierte en la métrica de la hipótesis, y
elegirla después de ver los datos es exactamente lo que un preregistro existe para impedir.
La principal sigue siendo la que está escrita, con su vía de escape también escrita: si el
sigiloso resultara indetectable en todas las condiciones, pasaría a ser hosts
comprometidos. Los datos dicen que no es el caso.

**La desviación estaba calculada sobre episodios dependientes.** En secuencias de 10
episodios, `resumen()` mezclaba los episodios como si fueran observaciones independientes,
pero la memoria se acumula dentro de cada semilla y eso los correlaciona. La desviación que
salía medía variación interna de una secuencia, no variabilidad entre corridas. Ahora
`compr` y `falsos+` se reportan con la desviación **entre semillas**, y la tabla lo dice.
El efecto se ve de inmediato en la única secuencia que existe: C en la semilla 3 pasó de
«falsos+ 14,2±9,8» a «14,2±0,0». El cero es la lectura honesta: con una sola semilla no hay
información sobre variabilidad, y el ±9,8 anterior parecía precisión donde no había ninguna.

**Repetir una corrida contaminaba la siguiente.** La SQLite vive en
`runs/<nombre>/memoria.sqlite` y persiste entre corridas. Volver a correr la misma
condición y semilla sobrescribía los JSONL y dejaba que el episodio 0 de la segunda vuelta
—que por diseño debe empezar con la memoria vacía— recuperara lecciones de la primera. Nada
fallaba; la comparación simplemente dejaba de medir lo que decía medir. Yo mismo había
corrido `rm -rf runs/C_reflexion` a mano antes de la corrida real, que es la prueba de que
el problema existía y de que dependía de que alguien se acordara. Ahora correr encima de un
experimento con episodios **falla** con un mensaje que dice qué semillas están sucias, y
`--rehacer` borra JSONL y filas de memoria de esas semillas antes de empezar, diciendo en
voz alta cuántas filas cayó.

**El JSONL guardaba el modelo pedido, no el devuelto.** `RespuestaChat` ya capturaba el
identificador que contesta el endpoint, pero se perdía antes de llegar al archivo. Si un
alias se resuelve a una variante concreta, la corrida no era reproducible pidiendo lo que
la cabecera decía. Ahora cada línea `llm` lleva `modelo_devuelto` y la cabecera lleva el
conjunto de modelos que realmente contestaron.

**La contabilidad de utilidad sigue mal, y sigue sin tocarse.** `veces_recuperada` cuenta
eventos (tres por episodio) y `veces_util` cuenta episodios, así que el techo de utilidad
es 1/3 contra un umbral de archivo de 0,30, y además `minimo_recuperada=5` se alcanza en
dos episodios en vez de en cinco exposiciones. Está documentado en `docs/diseno.md` y en la
entrada anterior. No se arregla aquí porque cambiarlo contradice los números literales del
paso 8 de `PLAN.md`, y eso se decide antes, no durante.

**Lo que se construyó, además de arreglar.** `eval/stats.py`: comparación emparejada por
semilla con permutación de signos exacta, sin dependencias nuevas. Emparejar es lo que hace
valioso el diseño, porque la variabilidad entre semillas es enorme y al restar se cancela.
Trae un número que había que conocer antes de gastar tokens: con n semillas la p bilateral
más pequeña que la prueba puede dar es 2/2^n, así que **con 5 semillas el mínimo es 0,0625 y
ninguna cantidad de episodios baja de 0,05**. El techo lo pone el número de semillas, no el
de episodios. Hacen falta 6 para poder cruzar el umbral y 7 u 8 para tener margen. La rejilla
de 5 semillas que propone `PLAN.md` no es solo de poco poder: es incapaz por construcción.

Y `correr_retenidas`: el paso 2 de la fase 4, evaluar la memoria entrenada en semillas que
nunca la generaron. Es la única respuesta al riesgo de que C esté memorizando una
trayectoria, porque dentro de una semilla los 10 episodios corren el mismo escenario. No
escribe nada —ni reflexión, ni ficha, ni crédito, ni archivado—, lee de las semillas de
entrenamiento (la única vez que la memoria cruza semillas, explícita y registrada en la
cabecera del JSONL) y escribe en `runs/<nombre>_retenidas/` para que estos episodios no se
promedien nunca con los de entrenamiento.

**El primer resultado de la fase 2 que se puede afirmar.** Con la métrica correcta y la
prueba emparejada sobre 20 semillas, el defensor LLM detecta al atacante sigiloso en 10,2
turnos contra 17,6 del defensor por reglas (p = 0,035), no se distingue en hosts
comprometidos (1,65 contra 2,05; p = 0,50) y paga esa detección con falsos positivos
(7,55 contra 0; p < 0,0001). Eso es defensible. Lo de la fase 3 sigue sin serlo: una semilla.

**La curva que llevaba cuatro semanas sin recibir datos.** `curva_aprendizaje()` se escribió en la
fase 1 y nunca se conectó: el informe la declaraba pendiente y la figura esperaba episodios sueltos.
Ahora lee las filas de `runs/`, dibuja la media entre semillas por índice de episodio con una banda
de una desviación entre semillas, y avisa en el pie cuando una condición trae una sola semilla, en
vez de pintar una banda de cero que parecería precisión. Con eso el paso 3 de la fase 4 queda hecho,
junto con la pendiente de aprendizaje que pide el protocolo: una recta por semilla y la media de
esas pendientes, no una recta sobre todos los episodios juntos, porque las semillas difieren entre
sí mucho más que un episodio del siguiente dentro de una.

En la única secuencia de C que existe las tres pendientes apuntan hacia abajo: detección del
sigiloso −0,55 turnos por episodio, falsos positivos −1,08, hosts comprometidos −0,35. Las tres con
p = 1,00, porque con una semilla no hay signos que permutar. La dirección es la que esperaba la
hipótesis y la evidencia es ninguna; las dos cosas a la vez, y la segunda es la que manda.

**La rejilla, decidida por lo que cuesta y por lo que puede probar.** Seis semillas y no cinco,
porque con cinco la permutación de signos tiene su p mínima en 0,0625 y el resultado es imposible
por construcción. Seis y no veinte, porque veinte semillas por diez episodios son ~9,5 millones de
tokens por condición y no hay con qué pagarlo.

Tres recortes que no cuestan nada de evidencia, medidos y no estimados a ojo:

- **A no se vuelve a correr.** Sin memoria, con temperatura 0 y caché por hash, el episodio 5 de una
  semilla es el episodio 0 otra vez: la curva de A es plana por construcción. Las 20 semillas de la
  fase 2 sirven de control porque la prueba empareja por semilla y descarta las que no están en las
  dos condiciones. Ahorro: ~2,8 millones de tokens que compraban una recta ya conocida.
- **La semilla 3 de C se reusa tal cual**, ~450.000 tokens.
- **Las retenidas se aplazan.** Si B y C no se separan en las semillas de entrenamiento no hay
  transferencia que medir, y son ~0,8 millones que no compran nada. Las semillas quedan fijadas
  igual (100 a 105), ahora y no después de ver los resultados.

Queda por pagar: C en 0, 1, 2, 4 y 5 (~2,4 millones) y B en 0 a 5 (~2,8 millones). Unas 1,7 horas
en serie, con `caffeinate -i`.

**El contador de crédito se queda como está, y ahora se sabe cuánto importa.** La duda era si
`archivar_inutiles()` estaba dejando a C sin nada que recuperar antes de terminar la secuencia. Las
líneas `recuperacion` de la corrida real dicen que no: el episodio 1 recuperó 1 lección, del 5 al 8
recuperó 3, y el 9 recuperó 2. El sesgo del contador existe y muerde al final de una secuencia de
diez; en secuencias más largas sería grave. Arreglarlo ahora obligaría a repetir la semilla 3 para
que fuera comparable, así que el orden correcto es: correr la rejilla con el código que ya produjo
datos, reportar el sesgo, y arreglarlo antes de alargar las secuencias.

La caché ya ahorra entre el 8 % (A) y el 16 % (C) de las llamadas dentro de una corrida, y vive en
disco: si una corrida se corta a medias, repetir esa semilla con `--rehacer` sale casi gratis.

## Fase 4 cerrada: la memoria empeoró la defensa

Se corrieron B (6 semillas × 10 episodios, 3356 s) y C (semillas 0,1,2,4,5 × 10 episodios,
2297 s, más la semilla 3 que ya estaba). 120 episodios nuevos, 0 errores de JSON, 7,2 M de
tokens contados y 5,0 M al endpoint.

El resultado contradice la hipótesis del proyecto y está en `docs/resultados.md`:

- En la métrica pre-registrada (turnos hasta detectar al sigiloso, censurada en 40),
  **A sin memoria 9,00 · C reflexión 13,92 · B memoria cruda 16,63** en las 6 semillas comunes.
- **A vs C: p = 0,031**, significativo y en contra de la hipótesis. A vs B: p = 0,0625, el suelo
  de la rejilla con un empate; d_z = −1,35, el efecto más grande del estudio.
- **B vs C: p = 0,34.** Reflexionar no arregla lo que rompe recordar en crudo.
- A le gana a las reglas (p = 0,035); B y C no (p = 0,78 y p = 0,50).

Dos fallos opuestos: B baja los falsos positivos a 4,8 y se vuelve pasiva; C los sube a 12,7 y
se vuelve hiperactiva (B vs C en falsos positivos: p = 0,031, d_z = −4,27). El mecanismo de C
está medido: `prompts/reflexion_v1.md` pide la lección en forma `"Si <señal>, entonces <acción>
en <dónde>"`, y 37 de las 60 lecciones acabaron mandando `aislar_host` contra 17 que dicen
`investigar_host antes de aislar_host`. El defensor las obedece como órdenes.

Ninguna de las dos aprende dentro de la secuencia: pendiente por episodio de B −0,533
(p = 0,47) y de C +0,088 (p = 0,91). En 5 de las 6 semillas de B el episodio 1 —el primero que
recibe memoria— es el peor de su secuencia.

Decisión que cierra el gasto: **las semillas retenidas (100 a 105) no se corren.** Estaban
condicionadas a que B y C se separaran en la métrica principal y no se separan, así que medir
transferencia no tiene sentido. Ahorro de ~0,8 M de tokens.

Sigue abierto el sesgo del contador de crédito (`veces_recuperada` cuenta turnos y `veces_util`
cuenta episodios, así que la razón no pasa de 1/3 y nunca llega al umbral de archivado de 0,30):
la memoria nunca poda una lección mala. Es la primera sospecha sobre el daño de C y lo primero
que habría que arreglar antes de volver a correr, aunque obliga a repetir la semilla 3.

## 10-dic-2026 · Contador arreglado, C recorrida y prueba del techo

Tres cosas, en orden.

**1. El contador de crédito estaba roto y lo que escribí en la entrada anterior sobre él era
peor que incompleto: era falso.** Dije que «la memoria nunca poda una lección mala». Lo contrario
es lo que pasaba. `veces_recuperada` subía una vez por turno (la recuperación ocurre en los
turnos 0, 3 y 10) mientras `veces_util` subía una vez por episodio, así que la utilidad tenía
techo en 1/3 = 0,333, pegado al umbral de archivado de 0,30, y `minimo_recuperada = 5` se
alcanzaba en el segundo episodio. Medido en la memoria vieja: **29 de 31 lecciones archivadas**,
utilidades de 0,00 a 0,24. La memoria no dejaba de podar: se autodestruía. El arreglo cuenta
una recuperación por episodio y no por turno (`memory/store.py`), con dos pruebas nuevas que
fijan la semántica. Con él, la memoria nueva de C termina con 24 lecciones vivas y 9 archivadas
de 33, utilidad media 0,46 y rango completo 0,00–1,00.

**2. C recorrida completa (6 semillas × 10 episodios, 3,3 M de tokens, 2076 s).** El arreglo
cambia la significación pero no el comportamiento: ninguna métrica separa las dos corridas de C
(detección p = 0,75, falsos positivos p = 0,22, hosts p = 0,125). Lo que sí cambia es la
lectura: **A vs C pasa de p = 0,031 a p = 0,156**, así que el titular «la reflexión es peor que
no recordar» no se sostiene. Lo que queda es «no le gana», y un efecto sí significativo en la
dirección contraria a la deseada: C se dispara 15,7 veces por episodio contra 8,3 de A
(p = 0,031) y 4,8 de B (p = 0,031). A cambio, C es la condición que menos hosts deja
comprometidos (1,12).

**3. La prueba del techo, que es lo que valía la pena.** Faltaba separar dos explicaciones del
resultado negativo: ¿la reflexión escribe lecciones malas, o el defensor no sabe usar una
lección buena? Escribí yo a mano la mejor lección posible —mirando los JSONL ya corridos, el
sigiloso recorre casi el mismo camino en las 6 semillas— y la sembré sin pasar por la
reflexión (`configs/experiments/techo_oraculo.yaml`, `docs/sembrar_oraculo.py`). Un episodio por
semilla, 0,39 M de tokens, 476 s.

**Detección del sigiloso: 3,83 turnos, contra 9,00 de A, 12,88 de C y 16,63 de B.** Mejor que
todo lo demás, con p = 0,031 frente a B, C y las reglas. Y el margen sobre el piso del entorno
—el primer turno en que una alerta cae sobre un host que el sigiloso ya tiene— baja de 8,4
turnos en C y 7,6 en B a **1,8 turnos**. El defensor sabe usar una lección buena casi hasta el
límite físico del entorno. **La hipótesis «el cuello de botella es el defensor» queda
descartada: el cuello es la reflexión.** Eso justifica rediseñarla.

Y un hallazgo que no buscaba: **la lección correcta empeora todo lo que no mide.** Las 6
semillas detectan al ruidoso mucho más tarde con la lección puesta (6,0 → 21,3 turnos,
p = 0,031, los 6 signos iguales), los hosts comprometidos suben de 1,5 a 4,5 y se pierde una
semilla más por exfiltración. El reparto de acciones lo explica: de los 201 turnos de defensor,
110 apuntan a `pc-03`, e `investigar_host` pasa de 23 veces a 99. El defensor obedeció la frase
que yo escribí —«una alerta aislada en cualquier otro host es casi siempre falsa: no gastar
turnos ahí»— y el ruidoso entró por la puerta. Dos restricciones duras para el rediseño: la
lección tiene que llevar su alcance dentro (a qué perfil aplica y qué no autoriza a dejar de
hacer), y el crédito no puede medirse en un solo eje.

El mecanismo de fondo también quedó medido: **en 59 de los 60 episodios de C aparecen los seis
tipos de alerta del entorno.** Una lección «si aparece ALERTA_X entonces aislar» tiene un
antecedente que se cumple siempre, así que es una orden incondicional disfrazada de regla. Eso
explica a la vez la hiperactividad y la pendiente plana. Y la curva por episodio dice que todo
el efecto de la memoria es el salto del episodio 0 al 1: después, meseta. La unidad de análisis
útil es ese par, no la secuencia de 10.

Todo en `docs/resultados.md`, reescrito con las cifras nuevas.

## 12-dic-2026 · Fase 4b: la lección deja de ser una orden y pasa a ser un patrón medido

La fase 4 dejó el diagnóstico cerrado: el defensor no es el cuello de botella (la prueba del
techo bajó la detección a 3,83 turnos, a 1,8 del piso del entorno), la lección sí. Esta fase
cambia qué es una lección, y nada más: escenario, atacantes, agresividad, modelo, temperatura,
turnos de recuperación, k y el tope de tokens del bloque quedan exactamente como estaban, para
que si C2 separa, la diferencia esté donde se puso.

Cuatro cambios, los cuatro con una medición detrás y ninguno con una corrida nueva.

**1. La lección es una cadena de alertas, no una frase.** `memory/patron.py` define un patrón
de 1 a 3 eslabones, cada uno con tipo de alerta y subred, más `mismo_host` y `separacion_max`.
Es un objeto evaluable sobre las alertas de un episodio, no texto libre. El motivo está medido:
en 59 de los 60 episodios de C aparecen los seis tipos de alerta, así que un antecedente de un
solo tipo se cumple siempre y la lección era una orden incondicional disfrazada de regla.

**2. La lección se mide contra el ruido del propio episodio antes de guardarse.**
`schema_v2.validar` exige que el patrón acierte al menos una vez sobre un host que el perfil sí
había comprometido, que acierte más de lo que falla, y que supere por el doble la precisión
trivial —la que sacaría un patrón que se disparase sobre cualquier host con alguna alerta—. Lo
que no pasa la vara se descarta, con un reintento que lleva el motivo medido dentro. Sobre las
lecciones reales de la fase 4 la vara rechaza cerca del 79% de los patrones de un solo tipo,
que es justamente lo que tenía que rechazar.

**3. Se recupera la señal, no la orden.** `accion_sugerida` se guarda —para poder analizarla—
pero no entra en el prompt, y `no_deja_de_vigilar` es obligatorio y sí entra. Los dos vienen del
mismo hallazgo: 31 de las 32 lecciones si-entonces de la fase 4 mandaban `aislar` y el defensor
obedecía, y la lección del oráculo, óptima sobre el sigiloso, dejó la detección del ruidoso en
21,3 turnos (desde 6,0) y los hosts comprometidos en 4,5 (desde 1,5).

**4. El crédito es de cuatro ejes, contra el episodio 0 de la propia semilla.** Detección del
sigiloso, detección del ruidoso, hosts comprometidos y falsos positivos; se archiva lo que
empeora *cualquiera* de los cuatro. Con un solo eje, aquella lección del oráculo habría sacado
la nota máxima. Y la referencia dejó de ser la media móvil: la media incluía episodios ya
influidos por la misma lección que estaba juzgando, así que la lección acababa siendo su propia
vara. El episodio 0 es la única foto de esa semilla sin memoria dentro.

**Un rediseño que propuse y la medición mató.** Había escrito también un `retrieve_v2.py` que
reescribía la consulta de recuperación en el vocabulario de las propias lecciones. Medido sobre
los 60 episodios reales de C: más cadenas distintas (10 contra 9 en el turno 3, 27 contra 13 en
el turno 10) pero *más* solapamiento léxico, no menos (parecido medio 0,82-0,84 contra
0,47-0,53), porque el andamiaje repetido domina el conjunto de tokens. Y el número que lo cerró:
en la corrida real de C había **una sola lección viva en memoria al empezar el episodio 1**
(0 · 1,0 · 1,8 · 2,3 · 3,2 · 3,7 · 3,3 · 3,8 · 4,0 · 3,5 por episodio). Con la rejilla nueva la
recuperación ordena un único elemento: la consulta no puede importar. Borré el módulo y dejé el
punto tachado en `PLAN.md` con el porqué. También quedó confirmada la premisa de los puntos 1 y
2: las cadenas de 2+ eslabones aparecen en el 23-39% de los hosts tocados, así que seleccionan
de verdad, al revés que los tipos sueltos.

**La rejilla cambia: 12 semillas × 2 episodios, al revés que la fase 4.** El n de la prueba
emparejada son las semillas: con 6 el p bilateral mínimo es 0,031 y un empate lo sube a 0,0625,
que fue exactamente lo que pasó entre B y C. Y más episodios no compran nada, porque la curva de
C fue plana desde el episodio 1 (pendiente −0,015 turnos por episodio, p = 1,00). Coste estimado
~0,8 M de tokens; no se lanza sin pedirlo.

**Un riesgo pre-registrado, no escondido.** Como la vara rechaza patrones, habrá semillas que
lleguen al episodio 1 con la memoria vacía, y ahí C2 degenera en A. Reportar solo las semillas
que produjeron lección sería un efecto de selección (podría estar escogiendo las fáciles), así
que `PLAN.md` fija la métrica principal **sobre todas las semillas**, y el subconjunto con
lección se reporta aparte.

Todo esto va con dobles y sin una sola llamada al endpoint: 343 pruebas en verde, 12 de ellas en
`tests/test_c2_runner.py`, que comprueba lo único que las pruebas de pieza no pueden ver —que el
runner enchufa las piezas—. Son cuatro cosas que, si se desconectan, no dan error y hacen que el
experimento mida otra cosa en silencio: que la condición abre `MemoriaV2` (sin la tabla
`creditos` el crédito por ejes desaparecería sin avisar), que el JSONL se queda con la medición
también cuando la lección se rechaza, que `accion_sugerida` no llega al prompt, y que el crédito
se escribe en los cuatro ejes contra el episodio 0 y no contra el propio episodio.

Los artefactos de la v1 quedan intactos: `schema.py`, `reflect.py`, `store.py` y `retrieve.py`
siguen donde estaban, así que las corridas de la fase 4 se leen igual que ayer.

## 14-dic-2026 · La vara de la fase 4b, medida antes de gastar un token

Antes de lanzar C2 había que contestar una pregunta que no necesita API: **¿la vara se puede
cumplir?** Si en un episodio ningún patrón de 1 a 3 eslabones pasa la prueba de discriminación,
esa semilla llega al episodio 1 con la memoria vacía haga lo que haga el modelo, y C2 degenera
en A por el entorno, no por el defensor. `docs/sonda_vara.py` enumera un catálogo de patrones
por episodio sobre los 120 episodios ya corridos de B y C y los evalúa con el código de la vara.

**Sí se puede cumplir: en el 93% de los episodios de B y el 97% de los de C hay al menos un
patrón que pasa** (mediana de 9 y 14 patrones por episodio). El riesgo de memoria vacía por
culpa del entorno está acotado en un 3-7%; lo demás depende del modelo.

**Pero el mismo sondeo encontró un agujero en la vara que yo había escrito.** Lo que pasaba más
fácil no eran las cadenas: eran los patrones de **un solo eslabón con la subred puesta**.
`ALERTA_SESION_REMOTA en usuarios` pasaba en 42 de los 60 episodios de C, y los de un eslabón
pasaban más a menudo (23,1%) que las cadenas de dos (13,2%) o de tres (3,9%) — justo al revés de
lo que predecía el rediseño. La causa, medida: de los 10 hosts, 4 están en `usuarios`, y el
sigiloso comprometió ahí 79 de sus 120 hosts. Disparar sobre *cualquier* host de `usuarios` con
alguna alerta ya da una precisión de 0,33-0,40, contra 0,20 en la red entera. Como la vara
comparaba contra la precisión trivial **global**, nombrar la subred regalaba casi el factor 2
que la vara exigía. Y `usuarios` es el mapa fijo del escenario, el mismo en las doce semillas:
eso es memorizar la red, no aprender a detectar. Era el fallo de la fase 4 con otro disfraz —una
constante disfrazada de regla— y lo habría cometido otra vez.

**Arreglado: la precisión trivial se mide ahora dentro del ámbito del propio patrón.** Si el
patrón nombra subredes, la pregunta deja de ser «¿mejora sobre disparar en cualquier sitio?» y
pasa a ser «¿mejora sobre disparar en toda esa subred?». Con `cualquiera` en todos los eslabones
el ámbito es la red entera y no cambia nada. La `Discriminacion` guarda los dos recuentos —el
global y el del ámbito— para poder auditarlo después, el motivo que se le devuelve al modelo
dice dónde se midió la vara, y la pista «fija la subred» desapareció del mensaje y del prompt,
porque ya no es una salida. Tras el arreglo, los de un eslabón bajan a 20,9% y
`SESION_REMOTA en usuarios` de 42 a 39 episodios: sigue pasando, y ahora pasa por el tipo de
alerta, no por el nombre del sitio.

**Y la cota superior de lo que C2 puede conseguir, también sin API.** Un patrón que pasa la vara
en el episodio *i*, ¿sigue discriminando en el *i+1* de la misma semilla? En C, el **57,7%**
sobrevive (860 de 1.491 sobre 54 pares consecutivos); en B, el 29,7%. La tasa base —qué fracción
del catálogo entero pasa en el episodio *i+1*— es 8,4% y 5,2%, así que transferir vale **6,9× y
5,7× la tasa base**. Los patrones llevan información de un episodio al siguiente: el mecanismo
no está condenado de antemano, que era lo único que esta medición podía descartar.

Tres números que costaron cero tokens y uno de ellos habría invalidado la corrida entera. 349
pruebas en verde, 6 nuevas sobre la vara acotada, una de ellas (`test_con_la_vara_global_ese_
mismo_patron_habria_entrado`) escrita justamente para fijar el caso que antes pasaba.

## 14-dic-2026 · El respaldo que faltaba: `runs/` fuera de git, las cifras dentro

`runs/` está en `.gitignore` —son gigas de JSONL— y existe solo en este portátil. Dentro hay
226 episodios y 12,2 M de tokens de API que no se van a volver a gastar, y de ahí sale cada
número de `docs/resultados.md`. Si el disco se pierde, la regla de CLAUDE.md —«toda cifra sale
de un JSONL en `runs/`»— pasa a ser incomprobable.

`src/sandbox2v1/eval/export.py` escribe dos archivos que sí se commitean, y ocupan 64 KB:
`docs/datos/episodios.csv`, una fila por episodio con todos los campos de su línea `metricas`,
y `docs/datos/MANIFIESTO.md`, con el sha256 de cada JSONL del que salió. El hash es lo que lo
hace auditable: demuestra de qué archivo viene cada fila. No deriva nada —censurar en el tope,
resumir y comparar siguen en `metrics.py` y `stats.py`—, así que el CSV es dato crudo y las
decisiones de análisis siguen siendo discutibles por separado. En el CSV el vacío significa
«nunca se detectó», que no es lo mismo que el tope del protocolo: guardar 40 habría hecho
imposible distinguir después un 40 real de un nunca.

La comprobación de que sirve: recalculando la métrica principal **solo desde el CSV** salen
16,63 turnos en B, 12,88 en C y 3,83 en la prueba del techo, las tres cifras que publica
`docs/resultados.md`. Y eso dejó de ser una comprobación manual: `tests/test_export.py` la hace
en cada push, junto con la rejilla de la fase 4 (6 semillas × 10 episodios en B y C) y que la
línea base por reglas siga sin gastar un token. Si alguien edita una media en la documentación,
o si se corre algo y se olvida de reexportar, el CI lo dice. `--verificar` compara el CSV contra
`runs/` cuando el directorio está delante.

| Experimento | Episodios | Semillas | Tokens |
| --- | --- | --- | --- |
| `A_sin_memoria` | 20 | 0-19 | 905.355 |
| `B_memoria_cruda` | 60 | 0-5 | 4.145.178 |
| `C_reflexion` | 60 | 0-5 | 3.432.288 |
| `C_reflexion_v1_contador_roto` | 60 | 0-5 | 3.349.381 |
| `base_reglas` | 20 | 0-19 | 0 |
| `techo_oraculo` | 6 | 0-5 | 406.788 |

La corrida vieja de C con el contador roto se queda en el extracto a propósito: se descartó por
un defecto conocido y escrito, no se borra.

## 14-dic-2026 · El pre-vuelo de C2: el camino entero sobre datos reales, sin API

Antes de gastar los ~0,86 M de tokens de la rejilla de C2 quedaba un hueco incómodo. Las doce
pruebas de `tests/test_c2_runner.py` cubren el camino con un **doble** de `destilar`, así que
`prompts/reflexion_v2.md` nunca se había renderizado contra un `informe_de_episodio` de verdad, y
`schema_v2.validar()` nunca había corrido contra las alertas reales de un episodio desde dentro
del runner. Todo lo que las pruebas garantizan es que las piezas encajan entre sí; nada decía que
encajaran con el entorno.

Había un riesgo concreto y no hipotético. `prompts/reflexion_v2.md` **no nombra las subredes de la
red** a propósito, para que el archivo sobreviva a un escenario nuevo: le dice al modelo que las
copie del informe. Si `informe_de_episodio` no las imprimiera, el modelo no podría escribir una
`subred` válida y el mecanismo entero de subredes —incluido el agujero que acabo de tapar— estaría
muerto antes de empezar. Las imprime: `reflect.py` las renderiza entre paréntesis detrás de cada
grupo de alertas, y en el informe de verdad salen `servidores`, `usuarios` y `critica`.

`docs/prevuelo_c2.py` corre el camino completo con el entorno real y solo las llamadas de red en
falso. Para que haya camino feliz que inspeccionar, el doble hace de **modelo ideal**: enumera el
catálogo de patrones del propio episodio (el mismo de `sonda_vara.py`) y propone el de mejor
precisión que pase la vara. No mide lo que un modelo real escribirá —eso solo lo dice la corrida—
sino que el camino feliz existe. En las tres semillas probadas (0, 1 y 11) se cumplen los seis
sellos: el prompt se renderiza con las subredes dentro, `validar()` acepta a la primera, la
lección llega a la tabla `lecciones`, el episodio 1 la recupera en los turnos 0, 3 y 10, entra en
todos los prompts de ese episodio y en ninguno del 0, y el crédito se escribe en los cuatro ejes.

Lo que encontró de paso, y que es la razón de que esto valiera la pena: el primer intento
escribía la lección en el JSONL como válida y **no la guardaba en la base**. La causa estaba en mi
propio doble de `embed` —firma equivocada, `embeber(modelo, textos)` llamado como si fuera
`embeber(textos)`— pero el síntoma es del código: `_cerrar_episodio` guarda la lección solo si hay
vector, y el `except Exception` que envuelve al embedding se traga el fallo. Con `verboso=True` lo
dice; en una corrida silenciosa, una semilla entera podría pasar escribiendo lecciones válidas que
nunca llegan a la memoria, y el único rastro sería un `recuperacion` con `candidatas: 0`. El
pre-vuelo ahora mira la tabla, no el JSONL, que es la diferencia entre comprobar que la lección se
escribió y comprobar que se guardó.

Dos observaciones del pre-vuelo que no son defectos pero conviene anotar. Con un defensor de
cartón el mejor patrón del catálogo fue siempre `ALERTA_ESCANEO_RED` de un solo eslabón, con
precisión 1,00: coincide con lo que midió la sonda de la vara (los patrones de un eslabón siguen
pasando el 20,9% de las veces tras tapar el agujero de la subred) y recuerda que la vara es un
filtro de calidad mínima, no una garantía de que la lección sea buena. Y las subredes que el
informe nombra son solo las que tuvieron alertas en ese episodio: en la semilla 0 no apareció
`usuarios`, así que un patrón que la nombrara se habría caído por no cumplirse en ningún host. Es
el comportamiento correcto —el modelo solo puede condicionar sobre lo que vio— pero significa que
el vocabulario de subredes disponible cambia de episodio en episodio.

## 15-dic-2026 · El proyecto deja de ser un repositorio y pasa a ser una página

**Hecho**

- Verificado el arranque rápido del README **clonando el repositorio público de cero**, que es la
  única forma honesta de saber qué ve alguien que llega: los cuatro pasos corren. Lo único que
  mentía era el conteo de pruebas —en este portátil pasan todas, en un clon una se salta sola
  porque compara el CSV contra `runs/`—, y ahora el README lo dice en el propio bloque de
  comandos.
- `eval/sitio.py`: genera el sitio público entero, siete páginas y 285 KB. Portada con el
  resultado y el bucle dibujado, tabla del estudio, informe gráfico y los cuatro episodios de
  ejemplo navegables turno a turno.
- Publicado en **https://sandbox-2v1.vercel.app**. Comprobado sin sesión: las siete páginas
  responden 200 y no hay muro de autenticación.
- `tests/test_sitio.py`, 8 pruebas. 372 en total.
- `docs/datos/agresividad_200.json`: la sonda de dificultad de la fase 1 entra al repositorio,
  que era la única pieza del informe gráfico que seguía viviendo solo en `runs/`.

**Decidido**

- **El sitio se construye solo con lo que viaja en el repositorio.** Es la restricción que
  gobierna el módulo entero: `docs/datos/episodios.csv`, los cuatro JSONL de ejemplo,
  `agresividad_200.json`, y un episodio con el defensor por reglas corrido al vuelo —que no
  gasta API y es determinista por semilla—. No lee `runs/` y no llama a ningún modelo. La razón
  no es comodidad: si la página publicada pudiera dibujar algo que sale de un disco al que nadie
  más tiene acceso, nadie podría comprobarla. Así, cualquiera que clone reconstruye la misma
  página con un comando.
- **Las cifras de la portada se vuelven a calcular en una prueba.** `test_sitio.py` llama a
  `resumen()` y a `comparar()` sobre el CSV y busca el resultado en el HTML. Si alguien escribe a
  mano un número más favorable en la página, el CI lo tumba. Era lo que faltaba para que publicar
  no fuera un riesgo: el escaparate no puede adelantar lo que los datos no dicen.
- La portada abre con **el resultado negativo**, no con la arquitectura. La reflexión no detectó
  antes (12,88 contra 16,63, p = 0,219) y disparó el triple de falsas alarmas. Lo que se cuenta
  como hallazgo es el diagnóstico: con una lección sembrada a mano la detección baja a 3,83
  turnos, así que el defensor sí sabe usarla y el cuello de botella es escribirla. Esconder el
  signo del resultado para que la página luzca mejor habría sido mentir, y además el hallazgo
  interesante es justamente ese.
- Vercel y no GitHub Pages: GitHub sirve el HTML del repositorio como código fuente, así que el
  visor y el informe se verían como una pared de etiquetas. Lo que se despliega es la carpeta ya
  construida; `sitio/` y `.vercel/` están en `.gitignore` porque son salida, no fuente.
- Las tildes. El resto del repositorio escribe los comentarios sin ellas y eso se queda como
  está, pero el texto que lee un visitante va acentuado: es lo único del proyecto que alguien va
  a leer sin haberlo pedido.

**Pendiente**

- Tras cualquier corrida nueva hay que reexportar el CSV **y volver a desplegar**, o la página se
  queda vieja sin avisar. No hay nada automático que lo vigile.
- C2 sigue construida, pre-volada y sin correr, esperando una palabra.

## 15-dic-2026 · La corrida de C2 y el límite del pre-vuelo

Lanzada `C2_patron` tras un pre-vuelo con los seis sellos en verde: 12 semillas × 2 episodios,
24 episodios, 976.000 tokens, 317 s. Resultado nulo. Las cifras están en
`docs/resultados.md` sección 10; aquí van las decisiones.

**La señal de alarma llegó en la segunda línea del log.** La semilla 0 dio dos episodios con
métricas idénticas, tokens incluidos. Eso no es ruido: con caché por hash, dos episodios
idénticos significan dos prompts idénticos, y dos prompts idénticos significan que el episodio 1
no recibió lección. Diagnosticado con la corrida en marcha, antes de gastar las once semillas
restantes.

**No se tocó nada con la corrida en marcha.** La tentación era aflojar la vara a mitad de
camino. Cambiar una métrica entre episodios que se van a comparar invalida la comparación
entera, así que se dejó terminar. Dejarla correr salía casi gratis: de las 599 llamadas
registradas, 495 (83%) las sirvió la caché, así que el gasto real de API fueron **253.000
tokens** y no el 1.086.000 que suman los registros (976 k del defensor más 111 k de reflexión).
Conviene no confundir las dos cifras: los JSONL anotan los tokens de la respuesta aunque venga
de caché, que es justo lo que hace que dos episodios replicados parezcan haber costado lo mismo.

**Lo que se midió, y la distinción que importa.** El p es 0,50 en detección y en hosts
comprometidos. Lo decisivo es que el p mínimo alcanzable era 0,0005: a diferencia de la fase 4,
donde la rejilla de 5 semillas no podía llegar a significancia ni en el mejor caso, aquí la
rejilla sí podía y no llegó. Es un nulo de verdad, no un nulo por diseño. Y el signo va en
contra: el episodio 1 detecta más tarde (10,67 contra 7,92).

**Por qué sale nulo.** El modelo pasa la vara en 4 de 44 llamadas (9%). `docs/sonda_vara.py`
había medido que en el 93-97% de los episodios **existe** un patrón del catálogo que la pasa.
Esa brecha —entre «hay señal aprendible» y «este modelo la escribe»— es el hallazgo, y no se
arregla ajustando la tubería. Los veinte rechazos se repartieron en 12 patrones que disparan
sobre el ruido de fondo con precisión 0,00, 6 que no disparan en ningún host, y 2 que aciertan
pero trivialmente (nombran la subred, que es el mapa fijo, no la conducta del atacante). Solo
la tercera familia son casos limítrofes, así que aflojar el umbral no rescataría casi nada.

**La decisión de no repetir con más semillas.** El efecto no es pequeño: es inexistente en 10 de
12 semillas porque no hay nada que inyectar. Más semillas compran más episodios idénticos. Lo
que cambiaría el resultado es cambiar la tarea del modelo, no la rejilla.

**El límite del pre-vuelo, que es la lección metodológica.** `docs/prevuelo_c2.py` usa un doble
que hace de modelo ideal (`mejor_patron` toma el mejor patrón del catálogo del propio episodio).
Comprobó que el camino feliz existe de punta a punta —y la corrida lo confirma: en las semillas
8 y 9 el episodio 1 recuperó su lección en los turnos 0, 3 y 10, con 483 y 548 caracteres
inyectados—, pero nunca pudo comprobar que el modelo real encuentre ese camino. El doble
sustituye exactamente la variable del experimento. Un pre-vuelo con doble ideal valida tubería y
da una falsa sensación de cobertura sobre capacidad; queda anotado en `CLAUDE.md` junto al
comando.

**Un agujero de la vara que la corrida destapó.** Mide precisión pero no exige que el patrón
dispare *antes*. La lección válida de la semilla 1 tiene `adelanto = −5`: se cumple cinco turnos
después de que el defensor ya había detectado al sigiloso, y pasó igual. Un patrón que solo
confirma lo ya sabido no puede ayudar. Arreglarlo es cambiar la métrica, así que no se toca sin
volver a correr lo que se compare.

**Las dos lecciones que pasaron hicieron daño.** Semilla 8: detección 2 → 3, hosts comprometidos
0 → 3. Semilla 9: detección 8 → nunca, hosts 3 → 6. Las dos tenían precisión 1,00, cuatro veces
la trivial, y disparaban antes de la detección real en su propio episodio. Dos casos no son una
tendencia, pero repiten el patrón de la sección 6: una lección correcta en su episodio puede ser
peor que ninguna en el siguiente. Hay cuatro pruebas nuevas en `tests/test_export.py` que atan
estas afirmaciones al CSV, incluida una que comprueba que las diez semillas sin lección
repitieron el episodio entero columna a columna.
