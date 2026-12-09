# Diseño del sandbox 2v1

Cómo está construido el sistema y por qué. `PLAN.md` dice qué se construye y en qué orden; este
documento explica las decisiones de arquitectura. `docs/protocolo.md` cubre el experimento.

Estado: las fases 0 y 1 están terminadas. Las secciones marcadas **(por construir)** describen el
diseño acordado, no código que exista ya.

## 1. La idea en un párrafo

Un motor por turnos simula una red de ~10 hosts. Dos atacantes guionizados con perfiles opuestos
avanzan a la vez; un defensor LLM ve solo alertas y decide una acción por turno. Al terminar el
episodio se le revela la verdad —qué hosts estaban comprometidos y por quién— y escribe una lección
corta. Esa lección se guarda y, al empezar el episodio siguiente, se recuperan las tres más
parecidas a lo que está viendo. Nada más cruza de un episodio al siguiente: ni pesos, ni estado.
La pregunta es si eso basta para defender mejor.

## 2. La regla que manda sobre todas

**El estado verdadero nunca llega al defensor.**

`engine.py` es el único que conoce la verdad: qué hosts están comprometidos, qué atacante los tiene,
qué vulnerabilidades existen. `observation.py` construye, por agente y por turno, una vista parcial.
El defensor recibe únicamente alertas —con ruido y falsos positivos— y lo que descubre al investigar.

No es un detalle de estilo. Si el defensor ve aunque sea un indicio del estado verdadero, todas las
condiciones mejoran a la vez, la comparación A/B/C pierde sentido y los resultados quedan inflados
sin que nada falle de forma visible. Por eso hay una prueba en `tests/` dedicada a esto y por eso
`observation.py` es un módulo aparte y no un método del motor: la separación tiene que ser difícil
de romper por accidente.

## 3. Capas

```
configs/          escenario y condición en YAML, sin tocar código
  ↓
env/              network, actions, telemetry, engine, observation
  ↓
agents/           scripted_attackers, llm_defender  ← llm_client (NVIDIA, caché)
  ↓
memory/           schema, store (SQLite+vectores), reflect, retrieve
  ↓
runner/           episode (un episodio, una secuencia, un experimento)
  ↓
eval/             metrics, replay, report  →  runs/*.jsonl
```

Cada fase de `PLAN.md` toca una capa. Es a propósito: permite terminar una fase y probarla sin que
la siguiente exista todavía.

### Qué hace cada módulo

| Módulo | Responsabilidad | Estado |
| --- | --- | --- |
| `env/network.py` | `Host`, `Subred`, `Vulnerabilidad`, validación del escenario | **listo (fase 1)** |
| `env/actions.py` | catálogo cerrado; los validadores impiden construir una acción mal formada | **listo (fase 1)** |
| `env/telemetry.py` | alertas por acción según su ruido, más falsos positivos de fondo | **listo (fase 1)** |
| `env/engine.py` | turnos, aplica acciones, guarda el estado verdadero, decide el fin | **listo (fase 1)** |
| `env/observation.py` | vista parcial por agente, en texto y en JSON | **listo (fase 1)** |
| `agents/base.py` | protocolo `Agente.actuar(observacion) -> accion` | **listo (fase 1)** |
| `agents/scripted_attackers.py` | una política guiada por perfil: sigiloso y ruidoso | **listo (fase 1)** |
| `agents/baseline_defenders.py` | pasivo, aísla-todo y por reglas: las varas de la calibración | **listo (fase 1)** |
| `agents/llm_defender.py` | prompt, llamada, validación Pydantic, reintento | **listo (fase 2)** |
| `agents/llm_client.py` | `chat`, `embed`, `rerank` con caché, límite y reintentos | **listo (fase 0)** |
| `memory/schema.py` | el JSON de la reflexión, su validación y el mapa condición → qué guarda | **listo (fase 3)** |
| `memory/store.py` | SQLite con el vector de cada reflexión, crédito y archivo | **listo (fase 3)** |
| `memory/reflect.py` | el informe de cierre, la llamada con un reintento y el descarte | **listo (fase 3)** |
| `memory/retrieve.py` | bloque inicial sin llamadas, recupera 20, reordena, devuelve 3 | **listo (fase 3)** |
| `runner/episode.py` | un episodio, una secuencia, un experimento y el modo retenido; escribe el JSONL | **listo (fases 2, 3 y 4)** |
| `eval/metrics.py` | las métricas del protocolo, con la principal censurada en el tope | **listo (fases 2 y 4)** |
| `eval/stats.py` | permutación exacta de signos emparejada por semilla, y el techo 2/2ⁿ | **listo (fase 4)** |
| `eval/replay.py` | el visor HTML de un episodio, turno a turno | **listo (fase 2)** |
| `eval/report.py` | el informe gráfico; las curvas A/B/C siguen pendientes | **listo (fase 1)**, ampliable |

`runner/experiment.py` no existe y no va a existir: `correr_secuencia` y `correr_experimento` viven
en `runner/episode.py`, porque un experimento es un bucle sobre episodios y separarlos obligaba a
pasar el mismo estado de un lado al otro.

## 4. Determinismo

El motor es determinista dada una semilla: la misma semilla produce el mismo episodio, turno por
turno. De eso dependen la reproducibilidad y la comparación entre condiciones.

Tres fuentes de azar y cómo se controlan:

| Fuente | Control |
| --- | --- |
| Éxito de las vulnerabilidades, ruido, falsos positivos | un único `random.Random(semilla)` propiedad del motor; ningún módulo usa el `random` global |
| Decisiones de los atacantes | guionizadas y deterministas dada la observación |
| El defensor LLM | temperatura 0.2 y caché por hash: repetir una corrida con la caché puesta da el mismo episodio |

El LLM es la única pieza que no se puede volver determinista de verdad. De ahí la caché, que además
de ahorrar llamadas sirve como registro exacto de lo que el modelo contestó, y de ahí que se corran
5 semillas y se reporte la desviación en vez de un número solo.

## 5. El catálogo cerrado de acciones

Ni atacantes ni defensor ejecutan nada: eligen un nombre de una lista.

| Atacante | Defensor |
| --- | --- |
| `escanear` | `investigar_host` |
| `explotar_vuln` | `aislar_host` |
| `escalar_privilegios` | `restaurar_host` |
| `moverse_lateral` | `bloquear_conexion` |
| `exfiltrar` | `parchear_vuln` |
| | `no_hacer_nada` |

Esto cumple tres propósitos a la vez: mantiene el trabajo dentro del simulador y lejos de cualquier
cosa ejecutable, hace los episodios reproducibles, y da un espacio de acciones cerrado que el
defensor LLM puede recorrer sin alucinar comandos. Una vulnerabilidad es un identificador inventado,
una probabilidad de éxito y un efecto sobre el estado; no hay código de explotación en el repositorio.

## 6. El bucle de memoria

El detalle completo está en `PLAN.md`. Lo que importa en el diseño:

1. **Recuperar** al inicio: la consulta son el escenario y las alertas de los turnos 1 a 3. Se
   embebe, se traen 20 candidatas por similitud y el reranker las reordena. Se repite en el turno 10.
2. **Inyectar** las 3 mejores en una sección del prompt, con tope de ~600 tokens.
3. **Jugar**, registrando en el JSONL los ids de las reflexiones recuperadas.
4. **Revelar la verdad** al terminar: línea de tiempo, hosts realmente comprometidos, métricas.
5. **Reflexionar**: el defensor escribe un JSON con señales concretas, el error principal y una
   lección en forma de regla si-entonces.
6. **Validar**: se rechaza si no cita un tipo de alerta real del episodio y una acción del catálogo,
   o si pasa de 120 palabras. Un reintento y, si falla otra vez, no se guarda.
7. **Fusionar** si ya existe una reflexión con similitud mayor a 0.92, en vez de duplicar.
8. **Actualizar utilidad**: crédito si el episodio salió mejor que el promedio móvil de los últimos
   5. Las recuperadas 5 veces o más con utilidad menor a 0.3 se archivan.

Dos invariantes que el código debe hacer cumplir:

- **La memoria no cruza condición ni semilla.** Toda fila lleva clave `(condicion, semilla)`. En la
  condición A, el prompt no debe contener la sección de lecciones; eso es una prueba, no un comentario.
- **La reflexión tiene que ser concreta.** El esquema obliga a nombrar una señal y una acción. El
  riesgo real de este proyecto no es que la memoria falle, es que produzca lecciones genéricas tipo
  "hay que investigar antes de aislar", que suenan bien y no cambian ninguna decisión.

### Por qué SQLite y no una base vectorial

Son unas 15 reflexiones por secuencia y 225 episodios en total: el `embedding` de 4096 dimensiones
(4096 floats, ~16 KB) cabe como BLOB sin esfuerzo y la similitud se calcula en memoria. Una base
vectorial añadiría una dependencia y una pieza de infraestructura para un problema que no existe a
esta escala. `store.py` es la única pieza que la conoce, así que cambiarla después no toca nada más.

## 7. El cliente LLM (lo que sí existe)

`agents/llm_client.py` expone `chat`, `embed` y `rerank`. Las tres comparten caché, limitador y
reintentos. Decisiones y sus motivos:

| Decisión | Motivo |
| --- | --- |
| `httpx` en crudo, no el SDK de OpenAI | el reranker vive en otro host y los Nemotron devuelven `reasoning_content` aparte de `content` |
| Caché en disco, un JSON por pedido, nombre = sha256 del cuerpo | ahorra llamadas y deja registro exacto de lo que contestó el modelo |
| Escritura atómica (`.tmp` y `replace`) | una corrida interrumpida no deja entradas truncadas |
| `VERSION_CACHE` en la clave | permite invalidar toda la caché a propósito cuando cambia algo que importa |
| `pensar=False` por defecto, y en la clave de caché | razonar cuesta ~14× más tokens y el costo no está acotado; ver `docs/modelos_nvidia.md` §3 |
| Limitador de ventana deslizante a 60 por minuto | red de seguridad por encima de las 54,8 por minuto medidas |
| Reintentos con espera exponencial en 429 y 5xx | el endpoint no manda `retry-after`, hay que adivinar la espera |
| El modelo sale de `configs/modelos.yaml` | los endpoints se retiran: ya hay un HTTP 410 documentado |

**Los episodios corren en secuencia, nunca en paralelo.** El límite del endpoint es de concurrencia:
90 llamadas en paralelo dieron 62 rechazos; 45 seguidas dieron cero. Está medido en
`docs/modelos_nvidia.md` §4.

## 8. Qué se guarda de cada episodio

Un JSONL por episodio en `runs/`, fuera de git, con semilla, condición, índice en la secuencia,
modelo exacto devuelto por el endpoint, versión del prompt, cada turno y los ids de las reflexiones
recuperadas.

La regla es que **toda tabla del informe se reconstruye desde esos JSONL sin volver a llamar al
LLM**. De ahí se sigue que ninguna cifra se escribe a mano en ningún documento, y que si una cifra
no sale de un JSONL, no se publica.

## 8.b El entorno simulado (fase 1)

### Topología y por qué obliga a pivotar

Tres subredes: `usuarios` alcanza `usuarios` y `servidores`; `servidores` alcanza todo; `critica`
alcanza `critica` y `servidores`. **Desde un puesto de usuario no se toca la zona crítica.** El
atacante tiene que tomar un servidor primero, y ese salto es la ventana de detección del defensor.
Si `usuarios` alcanzara `critica`, el episodio se decidiría en los primeros turnos y no habría nada
que medir.

Los 10 hosts llevan un `factor_deteccion` propio: 0,6-0,7 en los puestos de usuario y 1,1-1,5 en
servidores y zona crítica. Eso le da al atacante sigiloso una razón concreta para demorarse abajo.

### Dos correcciones que salieron de medir, no de diseñar

| Problema medido | Causa | Corrección |
| --- | --- | --- |
| El episodio terminaba en **9 turnos** y los dos atacantes se comportaban casi igual | `moverse_lateral` permitía pivotar a un host nunca visto: el atacante saltaba de subred en subred sin reconocimiento y los perfiles no se distinguían | Usar credenciales exige haber **descubierto** el destino. Eso fuerza el escaneo, que es justo lo que separa al sigiloso (sondea un host) del ruidoso (barre la subred entera y enciende cada host) |
| El defensor por reglas terminaba con **0,0 falsos positivos** y ganaba el 70 % | `investigar_host` devolvía la verdad con certeza absoluta, así que «investigar y aislar solo lo confirmado» era infalible y el sigiloso no era sigiloso | Cada atacante tiene una `evasion`: probabilidad de que una investigación no lo vea aunque esté presente. Sigiloso 0,55; ruidoso 0,15 |

La evasión es la que hace que la métrica de falsos positivos tenga sentido: con investigación
infalible, ninguna defensa competente podía equivocarse nunca y la precisión dejaba de medir nada.

### Calibración

La puerta de salida de la fase 1 no es código, es un número. Medido con
`docs/sonda_calibracion.py` sobre **200 semillas**:

| Defensor | Gana | Turnos | Hosts comprometidos | Falsos positivos | Turno de detección |
| --- | --- | --- | --- | --- | --- |
| `pasivo` (nunca actúa) | **0 %** | 24,1 | 7,8 | 0,0 | — |
| `reglas` (investiga por sospecha, aísla lo confirmado) | **54 %** | 29,5 | 2,4 | 0,0 | 9,8 |
| `aisla_todo` | **100 %** | 9,0 | 0,0 | 5,2 | 6,6 |

El 54 % cae dentro de la banda de 30-60 % que exige el plan, así que hay margen para medir mejora en
las dos direcciones. El techo (`aisla_todo`) es deliberadamente degenerado: el simulador no cobra
nada por dejar sin servicio un host sano, de modo que aislarlo todo gana siempre a cambio de 5,2
falsos positivos. Esa es la tensión que la métrica de precisión tiene que capturar.

Un hallazgo negativo que vale anotar: **subir el ruido de fondo casi no debilita al defensor por
reglas** (61 % → 47 % al duplicarlo de 0,8 a 2,0 alertas falsas por turno). El motivo es que las
alertas falsas se reparten uniformes entre los 10 hosts mientras el ataque concentra las suyas en
pocos, así que el máximo de sospecha sigue destacando. Ahogar en ruido no es una perilla de
dificultad eficaz en este diseño; las que sí mueven la aguja son la evasión y el alcance entre
subredes.

### Qué ve cada quien

El defensor recibe el inventario de su propia red —la administra, conocerla no es fuga—, las alertas
de los últimos 5 turnos **sin el campo `es_falsa`**, el resultado de las investigaciones que él mismo
pidió y el rastro de sus propias acciones. Nada más. Una prueba fija la lista blanca de campos de
`ObservacionDefensor`, así que agregar un campo que filtre verdad rompe la suite.

Las alertas falsas usan los **mismos tipos y severidades** que las verdaderas y pueden caer sobre
cualquier host, comprometido o no. Si las falsas sólo cayeran sobre hosts limpios, cualquier alerta
probaría compromiso y la detección sería trivial.

## 8.c El eje de agresividad y el informe gráfico

### La agresividad no estaba donde parecía

La pregunta era cómo hacer a los atacantes más agresivos. La respuesta de manual —que
actúen en más turnos, que escalen privilegios en cuanto pueden, que dejen de preferir
vulnerabilidades silenciosas— se midió sobre 200 semillas y **sale al revés**:

| perilla probada | efecto sobre la tasa de victoria del defensor |
| --- | --- |
| escalar a admin apenas hay acceso | **+7 puntos para el defensor** (53 % → 62 %) |
| ignorar el ruido al elegir vulnerabilidad | +2 puntos para el defensor |
| filtrar objetivos por cercanía a los datos | 0 (la política ya ordenaba por distancia) |
| cambiar de vulnerabilidad antes tras un fallo | ±1 punto, dentro del ruido |

La razón es que el cuello de botella no es la velocidad del atacante sino el turno en
que lo ven: la primera detección cae en el turno ~9,7 con casi cualquier política, y las
tres perillas de arriba gastan turnos y encienden alertas de más. Hacerlo *correr* más
lo hace *morir* antes.

La palanca que sí funciona es la misma que apareció en la fase 1: la **evasión**, o sea
cuánto se escapa el atacante de una investigación. Es un parámetro del escenario, no de
la política, y por eso `aplicar_agresividad()` devuelve una copia del escenario con la
evasión de cada cabeza de playa reescalada.

### Los cuatro niveles, medidos

Con `docs/sonda_agresividad.py` sobre 200 semillas, defensor por reglas:

| nivel | factor de evasión | el defensor por reglas gana | hosts comprometidos | primera detección |
| --- | --- | --- | --- | --- |
| 0 contenida | ×0,7 | 78 % | 1,7 | turno 11,8 |
| 1 normal | ×1,0 | 53 % | 2,4 | turno 9,8 |
| 2 alta | ×1,5 | 38 % | 3,1 | turno 10,3 |
| 3 máxima | ×2,2 | 32 % | 3,6 | turno 10,9 |

El nivel 1 es la calibración de la fase 1 y es el valor por defecto de los dos perfiles:
subir la dificultad nunca pasa por accidente. Los niveles 1, 2 y 3 caen dentro de la
banda 30-60 % que exige `PLAN.md`; el 0 queda fuera a propósito y está para ver el suelo,
no para correr experimentos. **Dentro de una comparación A/B/C el nivel se queda fijo en
las tres condiciones**, como pide la skill `correr-experimento-2v1`.

`preparar(escenario, semilla, agresividad)` es el punto de entrada único precisamente
para que el escenario y la política no puedan quedar en niveles distintos, que es la
forma silenciosa de correr un experimento con una dificultad que nadie eligió.

### El informe gráfico

`src/sandbox2v1/eval/report.py` escribe `runs/informe.html`: SVG a mano, sin
dependencias nuevas (añadir una pide confirmación, y así el informe se abre en cualquier
navegador y se versiona como texto). Cuatro figuras:

1. **Curva de dificultad**: victoria de cada defensor contra el nivel de agresividad, con
   la banda de calibración sombreada.
2. **Línea de tiempo del episodio**: turnos en el eje x, hosts en el y, un punto por
   acción (relleno = con éxito, hueco = intento fallido) y una línea vertical en el turno
   en que el defensor detectó a cada atacante. Es la figura que muestra el ataque sobre
   la estructura.
3. **Mapa de la red al final**: qué quedó comprometido, por subred.
4. **Curva de aprendizaje A contra B contra C**: el código existe y `curva_aprendizaje()`
   **levanta una excepción si una condición viene vacía**, en vez de dibujar una línea
   plausible. Hoy la sección sale marcada como pendiente, porque sin el defensor LLM
   (fase 2) ni la memoria (fase 3) no hay episodios que graficar y una curva inventada no
   es un resultado.

## 8.d El defensor LLM y las métricas (fase 2)

### Qué cuenta como detección

La decisión con más consecuencias de la fase: **una detección cuenta solo cuando el
defensor contiene (aísla o restaura) un host realmente comprometido**, no cuando lo
investiga. Investigar es mirar; el atacante sigue dentro y sigue avanzando.

Si la investigación contara, un defensor que investigue todo y no actúe nunca saldría con
detecciones perfectas y cero falsos positivos — exactamente el comportamiento que no
queremos premiar. Hay una prueba que lo fija (`test_una_deteccion_cuenta_solo_con_
contencion`): un defensor que solo investiga sale con 0 detectados.

Aun así se reporta `turno_primera_confirmacion` (el primer turno en que una investigación
dio positivo) y `demora_confirmar_a_contener`, la distancia entre *saber* y *actuar*. Se
añadieron pensando que esa distancia era lo que una reflexión útil debería acortar en la
fase 3. **Los datos de la condición A dicen que no**: en 14 de los 16 episodios con dato la
demora es de exactamente 1 turno —el mínimo posible: confirma y contiene al turno
siguiente—, en 2 es negativa porque contuvo por sospecha antes de confirmar, y en 4
episodios nunca confirmó y aun así detectó. La media de esas dos poblaciones juntas no
describe ninguna de las dos. Las dos métricas se siguen guardando en el JSONL, pero la
métrica con recorrido para la fase 3 es **falsos positivos**, que va de 0 a 18 según la
semilla.

### La línea base, y qué significa

Dos defensores sobre las mismas 20 semillas, el mismo escenario y la misma agresividad:

| experimento | n | gana | hosts comprometidos | falsos positivos | turno 1.ª detección | % atacantes detectados |
| --- | --- | --- | --- | --- | --- | --- |
| reglas | 20 | 60 % | 2,0 ± 1,9 | 0,0 ± 0,0 | 10,1 ± 6,3 | 92 % |
| LLM sin memoria | 20 | 90 % | 1,6 ± 1,8 | 7,5 ± 5,8 | 8,2 ± 6,4 | 98 % |

El LLM gana más, detecta más y detecta antes, y lo paga con 7,5 falsos positivos por
episodio contra 0,0. **No es un defensor mejor: es un defensor con otro umbral.** El de
reglas solo aísla lo que la investigación confirmó, así que nunca se equivoca y por eso
llega tarde; el LLM aísla por sospecha, así que llega antes y se equivoca mucho. Con 5,8 de
desviación en falsos positivos sobre 20 semillas, la diferencia en victorias es la única
que se sostiene sola; las demás van en la dirección esperada con las bandas solapadas.

Esto fija la pregunta de la fase 3 y la hace falsable: **¿baja la reflexión los falsos
positivos sin devolver la detección al turno 10?** Un defensor que mejore los falsos
positivos volviéndose conservador no cuenta como mejora.

### El prompt se versiona y no se edita

`prompts/defensor_vN.md` es la fuente del prompt y cada episodio guarda en su JSONL qué
versión vio el modelo. Un prompt editado en sitio invalidaría en silencio todas las
corridas anteriores: por eso un cambio es siempre un archivo nuevo.

El bloque `{memoria}` está presente **desde v1**, aunque en la fase 2 llegue siempre
vacío. Las tres condiciones tienen que compartir versión de prompt: si A usara una
plantilla sin el bloque y C una con él, la diferencia medida mezclaría el efecto de la
memoria con el de haber cambiado el texto, y la comparación no probaría nada.

### Por qué existe v2: el prompt estaba midiendo lo que no era

Con v1, semilla 0, el defensor LLM acumuló 14 falsos positivos en 40 turnos. Al mirar el
JSONL, **11 de los 14 fueron volver a aislar un host que él mismo ya había aislado**, y
que aparecía marcado `[AISLADO]` en su propia observación. Solo 3 fueron errores de juicio.

Es decir: v1 no medía razonamiento defensivo, medía que el modelo no sabía qué significaba
una marca que sí tenía delante. Dejarlo así habría hecho que la comparación A/B/C de la
fase 3 dijera sobre todo si la memoria le enseña a leer su propia observación.

v2 añade **solo mecánica** — qué es un host aislado y por qué volver a tocarlo gasta el
turno — y ninguna táctica: no dice a quién aislar, en qué orden, ni cuándo investigar en
vez de contener. Esa frontera es deliberada: si el prompt trajera la estrategia, el
experimento mediría el prompt y no al defensor. El efecto en la misma semilla:

| | falsos positivos | hosts comprometidos al final | turnos |
| --- | --- | --- | --- |
| defensor_v1 | 14 | 3 | 40 (límite) |
| defensor_v2 | 5 | 0 | 22 (atacantes sin acceso) |

### Un JSON malo no rompe el episodio

El modelo contesta JSON; Pydantic es la única puerta de entrada. Si falla, hay **un**
reintento con el error puesto delante, y si vuelve a fallar la acción es `no_hacer_nada`
y se cuenta como error de formato.

Que el fallback sea pasar turno es deliberado: un defensor que no sabe responder no
debería parecer mejor de lo que es. Y la tasa de error de formato es una métrica del
episodio, no un detalle de implementación — si una condición genera más JSON roto que
otra, eso es parte del resultado.

El historial dentro del episodio se recorta a los últimos 6 turnos en vez de resumirse con
el LLM: resumir costaría otra llamada por turno y metería una variable más entre las
condiciones.

### Qué hay en cada JSONL

Un archivo por episodio, `runs/<experimento>/ep_<semilla>.jsonl`, con cinco clases de
línea: `cabecera` (semilla, modelo exacto, versión de prompt, commit, nivel de
agresividad), `turno` (una por acción de cualquier actor, con el campo `datos` que lleva
el hallazgo de las investigaciones), `llm` (una por llamada: tokens, intentos, caché),
`estado` (una foto por turno, ver abajo) y `metricas`.

La cabecera va primero y las métricas al final **a propósito**: si una corrida se corta a
mitad, el archivo queda sin la línea de métricas y `cargar_metricas()` lo salta. Así una
corrida incompleta no se puede colar en una tabla, que es lo que pide la skill
`correr-experimento-2v1`.

Para que esto funcionara hubo que añadir `datos` al registro del motor: sin él, el
hallazgo de una investigación —la única información real que recibe el defensor— no
quedaba en el JSONL y el episodio no se podía auditar sin volver a correrlo.

### La foto por turno, y por qué tiene dos ramas

Cada línea `estado` guarda el episodio tal como quedó al cerrar el turno, en **dos ramas
que no se mezclan nunca**: `verdad` (quién controla qué host, qué hay aislado, qué alertas
eran falsas, si alguien exfiltró) y `defensor` (las alertas que recibió, lo que investigó,
sus falsos positivos). No se calcula nada al escribirla: se copia el estado.

Que sean dos ramas y no un diccionario plano es la decisión, no un detalle de formato. La
frontera de información pasa a ser una propiedad del archivo en vez de algo que haya que
reconstruir después: cualquier herramienta que lea el JSONL puede dibujar dónde está ciego
el defensor sin tener que adivinarlo, y si la verdad se filtrara alguna vez a la vista
—que sería un fallo— se vería aquí. Hay una prueba que lo comprueba episodio a episodio.

La foto se toma en `correr()`, después de cada `paso()`, y no al final de `paso()`: ese
método sale antes por exfiltración, que es justo el turno que más interesa poder
reproducir.

Es aditivo: ningún campo existente cambia de significado, y volver a correr las 20
semillas de `base_reglas` con la foto puesta devuelve exactamente las mismas métricas
(60 % de victorias, 2,0 ± 1,9 hosts comprometidos, detección en 10,1 ± 6,3).

### El visor de episodios

`eval/replay.py` convierte un JSONL en una página que reproduce el episodio turno a turno.
Las subredes son capas ordenadas por su distancia, en saltos de alcance, desde donde los
atacantes entran de verdad (`escenario.atacantes[*].host`); los hosts son nodos y cada
acción es un pulso que viaja por la conexión que usó. El orden de capas tiene que salir de
la entrada y no del alcance a secas, porque el alcance entre subredes es casi simétrico:
mirarlo sin un origen no distingue la ida de la vuelta, y la primera versión dibujaba la
red al revés.

Tres decisiones que valen la pena:

- **El visor no simula nada.** Todo lo que pinta sale del archivo. Si algo no está en el
  JSONL, no aparece: es la misma regla que impide que la bitácora invente cifras.
- **El punto ciego es lo que la vista existe para enseñar.** Un host comprometido que el
  defensor no ha confirmado ni aislado sale con borde ámbar. Eso es exactamente lo que una
  tabla de medias no deja ver, y es la variable que la fase 3 quiere mover.
- **El halo de alerta se olvida.** La atención que merece un host sube con cada alerta
  recibida, más cuanto más severa, y decae un 28 % por turno. Sin ese olvido el halo acaba
  encendido en toda la red a los pocos turnos y deja de decir nada.

Un episodio grabado antes de que existiera la línea `estado` se abre igual, con un aviso
visible y sin estado, en vez de rellenar los huecos con algo inventado. Los 20 episodios
de la condición A están en ese caso: volver a correrlos cuesta ~900 000 tokens, así que la
decisión de rehacerlos es del usuario, no automática.


### Veinte semillas, no cinco

`PLAN.md` pide 5 semillas como mínimo. Con las semillas 0 a 4 el defensor por reglas gana
**5 de 5**, cuando su tasa medida sobre 200 semillas es 53 %: es un bloque fácil por azar
(0,53⁵ ≈ 4 %). Con la línea base pegada al techo ninguna diferencia es medible.

Las semillas son 0 a 19, fijadas **a priori** —las primeras veinte, no elegidas por su
resultado— y ahí el defensor por reglas gana 60 %, dentro de la banda de calibración
30-60 %. Esa misma lista se reusa en B y C, como exige la skill.

## 8.e El almacén de memoria (fase 3, paso 1)

`memory/schema.py` y `memory/store.py` son la mitad de la fase 3 que no gasta API: las tablas, la
validación y la contabilidad. La reflexión (`reflect.py`) y la recuperación (`retrieve.py`), que sí
llaman al modelo, están en la sección 8.f.

### Qué condición guarda qué, como dato y no como `if`

```python
CONTENIDO_MEMORIA = {
    "sin_memoria":           None,          # A: no se guarda ni se recupera nada
    "memoria_sin_reflexion": "resumen",     # B: el resumen crudo del episodio
    "memoria_con_reflexion": "reflexion",   # C: la reflexión validada
}
```

`usa_memoria(condicion)` y `que_guarda(condicion)` son la única fuente de esa decisión. Tenerlo en
una tabla y no repartido en condicionales por el runner es lo que hace que «la condición A no lee la
memoria» se compruebe en una línea, que es justo lo que pide el «Terminado cuando» de la fase. Una
condición que no esté en el mapa levanta `ValueError`, y una prueba verifica que el mapa cubre
exactamente las tres de `CONDICIONES`: si alguien añade una cuarta y olvida decir qué hace con la
memoria, falla el conjunto de pruebas y no el experimento.

### La validación es código, no una recomendación en el prompt

`Reflexion` es un modelo de Pydantic con seis campos: perfil estimado del atacante, entre 1 y 4
señales clave, el error principal, la lección en forma de regla si-entonces, la acción recomendada y
la confianza. `validar()` aplica tres filtros duros, y ninguno es opcional:

1. **Cita al menos un tipo de alerta que ocurrió en ese episodio.** No basta nombrar un tipo del
   catálogo: si el defensor nunca vio esa alerta, la lección no sale de lo que vivió, sale de lo que
   imagina.
2. **La acción está en el catálogo cerrado** de `TipoDefensa`.
3. **No pasa de 120 palabras**, contadas sobre el texto libre y no sobre el JSON. Más que un límite
   de coste es un límite de forma: una lección que no cabe en 120 palabras casi nunca es una regla,
   es un resumen.

El mensaje de `ErrorDeReflexion` dice qué alertas sí ocurrieron, porque ese texto es exactamente lo
que se le devuelve al modelo en el único reintento antes de descartar la reflexión. El filtro 1 es
el que mata la lección genérica: «hay que investigar antes de aislar» no cita ninguna señal y no
entra.

### Lo que se embebe es la situación, no la redacción

`texto_a_embeber()` concatena perfil, señales, lección y acción. Si se embebiera solo la lección, la
búsqueda compararía cómo está escrita; con las señales dentro compara en qué situación aplica, que
es lo que se quiere recuperar al empezar el episodio siguiente.

### Una reflexión nueva nace con utilidad 1,0

`utilidad` es `veces_util / veces_recuperada`, y con cero recuperaciones devuelve 1,0 a propósito.
Si naciera en 0,0 quedaría por debajo del umbral de archivo (0,3) sin haber tenido ocasión de
servir, y la memoria se vaciaría sola. Se archiva solo con 5 recuperaciones o más y utilidad menor a
0,3; archivar pone una bandera, no borra la fila: sale del prompt pero sigue en el análisis
posterior.

### `candidatas()` es la única puerta de lectura

Todas las consultas de reflexiones pasan por ahí y siempre llevan `(condicion, semilla)`. No existe
una función que devuelva «todas las reflexiones», así que para contaminar una secuencia con otra
habría que salirse de la API del módulo. Dos pruebas lo fijan: una por semilla y otra por condición,
las dos guardando dos filas y comprobando que cada lado ve una.

El vector va en la misma fila que el texto, como BLOB de floats nativos (`array('f')`, con el
byteorder normalizado al escribir). No hay un índice aparte que se pueda desincronizar del texto.

### Las tres configuraciones son idénticas salvo la condición

`A_sin_memoria.yaml`, `B_memoria_cruda.yaml` y `C_reflexion.yaml` comparten escenario, agresividad,
lista de semillas (0 a 19 en el mismo orden), versión de prompt, modelo y temperatura. Una prueba
parametrizada carga las tres y compara campo por campo: si alguien toca el escenario de C y olvida
B, la comparación deja de ser justa y la prueba lo dice. B existe para aislar «solo recordar»: sin
ella, si C gana no se sabría si la mejora viene de reflexionar o simplemente de tener más contexto.

## 8.f El bucle cerrado: reflexión, recuperación y secuencia (fase 3, pasos 2 y 3)

### Dónde se cruza la frontera de información, exactamente

Durante el episodio el defensor solo ve lo que entrega `observation.py`. La frontera se cruza en
un único sitio: `informe_de_episodio()`, después de que el episodio esté medido y escrito en disco.
Ahí sí se le dice qué hosts estaban comprometidos de verdad, por qué atacante, cuáles de sus
contenciones fueron falsos positivos y cuántas alertas eran ruido. No es una fuga: es el material
del que tiene que salir la lección, y es lo que un analista tendría después de un incidente.

Lo que pasa al episodio siguiente no es ese informe, sino una lección validada de 120 palabras como
mucho que cita un tipo de alerta que de verdad ocurrió. Ese cuello de botella es el experimento:
si pasara el informe entero, C ganaría por tener más contexto y no por reflexionar, que es
justamente lo que B está puesto a descartar. Por eso el resumen crudo de B es **la misma función**
`informe_de_episodio()`, sin pedir lección: B no es «menos información que C», es la misma
información sin destilar.

### El informe se ordena para que lo que se corta sea el ruido

Las alertas se agrupan por `(tipo, host)` y se ordenan por número de repeticiones, no
cronológicamente. Si hay que truncar —el tope son 12 grupos y 30 líneas de acción— se cae lo que
pasó una vez, no el patrón que se repitió doce veces. Las acciones se truncan al revés, por el
principio: los últimos turnos son los que explican cómo acabó.

Un detalle que salió como error y no como idea: una acción que el motor rechazó (aislar un host
que no existe) se marcaba como «falso positivo, el host estaba limpio». Es decir, el informe le
contaba al defensor un error que no había cometido, y la lección habría salido de ahí. El orden de
las comprobaciones ahora pone el fallo primero, y una prueba lo fija.

### Recuperar dos veces, y la primera sin gastar llamada

El bloque del turno 0 no se arma embebiendo nada. Dentro de una secuencia el escenario es constante
—la misma red, los mismos atacantes, la misma semilla—, así que un vector sobre el escenario no
discrimina entre lecciones: todas se parecen igual. En su lugar, el bloque inicial son las lecciones
de más evidencia, elegidas localmente, a coste cero. La primera recuperación de verdad espera al
turno 3, cuando ya hay alertas que son lo único que distingue un episodio de otro. Se repite en el
turno 10 porque el patrón cambia a mitad: el atacante ruidoso suele caer pronto y el sigiloso
aparece después. Dos recuperaciones por episodio son cuatro llamadas (dos de embedding y dos de
rerank), y el techo del prompt son ~600 tokens.

La condición A no entra aquí por ninguna puerta: `Recuperador.activo` es falso y no hay camino
alternativo. Una prueba le pasa dobles que levantan excepción si alguien los llama.

### Las recuperaciones se acumulan y se vuelcan al final

Esto se arregló por razonar el orden, no por un fallo: las recuperaciones pasan **durante** el
episodio, pero la ficha del episodio —y su identificador— solo existe **después**, cuando ya hay
métricas. Registrarlas en el momento no tenía de qué colgar, y sin eso `acreditar()` no podía
repartir crédito a ninguna lección. Ahora el recuperador las guarda en memoria y `volcar(eid)` las
escribe cuando la ficha existe; es idempotente y se salta los fallos.

### El orden dentro de `correr_secuencia`, que sí importa

Por episodio: media móvil → correr → medir → escribir el JSONL → reflexionar → embeber como
`passage` → guardar la ficha → guardar la lección → volcar recuperaciones → acreditar → archivar.

Dos puntos no son intercambiables. La **media móvil se calcula antes** de guardar la ficha: si se
calculara después, el episodio entraría en la media contra la que se juzga a sí mismo, y el crédito
mediría ruido. Y **la reflexión pasa después de escribir el JSONL completo**, en el gancho
`al_terminar`: un fallo del endpoint de reflexión no puede dejar a medias un episodio que ya está
medido. Una prueba fija el primer orden; tres fijan que una reflexión inválida, un embedding caído
o un episodio cortado no tumban la secuencia.

El crédito es del grupo de lecciones que estuvo delante, no de una: con tres lecciones en el prompt
no hay forma de saber cuál ayudó. Por eso la utilidad solo sirve para **archivar** lo que coincide
repetidamente con episodios peores que la media, nunca como resultado del experimento. Empatar
cuenta como útil, porque exigir mejora estricta castigaría a las lecciones de una secuencia que ya
está en su suelo.

La primera corrida real de C dejó ver que esta contabilidad está mal escalada, y queda pendiente de
arreglo antes de la fase 4. `veces_recuperada` sube una vez por evento de recuperación, hasta tres
por episodio; `veces_util` sube como máximo una vez por episodio. El techo de `utilidad` es
entonces 1/3 y el umbral de archivo es 0,30, así que una lección necesita crédito en casi todos los
episodios en que aparece solo para no ser archivada: en la semilla 3 acabaron archivadas las seis.
La comparación correcta es episodios contra episodios, es decir episodios distintos en que la
lección se recuperó frente a episodios en que recibió crédito. Archivar no borra, así que la corrida
sigue siendo analizable.

### Guardar y buscar no son el mismo papel

Lo que se guarda se embebe como `passage` y la consulta como `query`. El endpoint de NVIDIA
distingue los dos, y mezclarlos degrada la recuperación sin fallar de forma visible. Una prueba
comprueba que en una secuencia de C aparecen los dos tipos.

### Los archivos y el nombre corto

Con un episodio por semilla el archivo sigue siendo `ep_0007.jsonl`, igual que en la fase 2; dentro
de una secuencia es `ep_0007_03.jsonl`. No es cosmética: los 20 episodios de A que ya están en
`runs/` siguen siendo legibles con el mismo comando de `replay`, y una prueba lo fija. El riesgo
que deja abierto es mezclar rejillas: si A se volviera a correr con secuencias bajo el mismo
nombre, los archivos de la fase 2 y los nuevos acabarían en la misma tabla. Por eso `A_sin_memoria`
se queda en 1 episodio por semilla y el comentario del YAML dice que el control de la fase 4 va con
otro nombre.

### Lo que esta fase no puede afirmar todavía

Dentro de una semilla el escenario y los guiones de los atacantes son idénticos en los 10
episodios. Si C mejora, la explicación honesta puede ser memorización de esa trayectoria y no
habilidad defensiva transferible. La prueba de generalización sería evaluar la memoria de una
secuencia en una semilla que no vio nunca, y eso es una decisión de la fase 4: medir las dos cosas
por separado, o decir claramente que lo medido es adaptación a una red concreta.

## 8.g Lo que la fase 4 necesitaba antes de gastar un token (fase 4, preparación)

Una revisión externa del repositorio encontró cinco defectos. Cuatro eran de medición y se
arreglaron antes de lanzar nada, porque los cuatro producen números que parecen mejores de lo que
son. Esta sección documenta los arreglos y la herramienta estadística que faltaba.

### La métrica principal estaba pre-registrada y el código no la calculaba

`docs/protocolo.md` fija como métrica principal el turno de la **primera detección correcta del
atacante sigiloso**, y dice qué hacer cuando no ocurre: se registra 40 (censurado) y se reporta
aparte el porcentaje de censura. El `resumen()` de la fase 2 hacía otra cosa: promediaba los dos
atacantes juntos y descartaba los episodios sin detección. Descartarlos no es neutro: quita
justamente los peores casos, así que una condición que falla más puede salir con mejor media.

En una prueba el efecto se ve directo: dos episodios, uno detecta en el turno 4 y el otro nunca.
La media vieja era 4,0; la censurada es 22,0 con 50 % de censura. El arreglo es una propiedad
calculada, `deteccion_sigiloso_censurada`, no un campo guardado: el JSONL sigue escribiendo `None`
cuando no hubo detección, que es el dato crudo, y el tope de 40 se aplica al leer. Así el archivo no
miente y la tabla tampoco.

La tentación, que estuvo sobre la mesa, era pre-registrar en su lugar `falsos_positivos`, que tiene
mucho más recorrido entre condiciones. Tener recorrido no convierte a una métrica en la métrica de
la hipótesis, y elegirla después de ver los datos es exactamente lo que un pre-registro existe
evitar. La métrica principal se queda como está, y la escotilla del protocolo (cambiar a hosts
comprometidos si el sigiloso fuera indetectable en todas las condiciones) no aplica: la censura en A
es del 5 %.

### La desviación era entre episodios dependientes, no entre semillas

En B y C una semilla son 10 episodios en orden, con la memoria acumulándose. Promediarlos como 10
observaciones independientes y sacar la desviación de ahí da una impresión de precisión que no
existe: la varianza que importa es la de entre corridas, no la de dentro de una. Ahora `resumen()`
promedia primero por semilla y saca la desviación de esas medias, y la tabla trae una columna `sem`
con cuántas semillas hay detrás de cada fila.

El efecto sobre la única secuencia real de C es que las desviaciones pasan a `±0,0`. Es lo honesto:
una semilla no lleva información sobre variabilidad. Antes el código mostraba `±1,6` y `±9,8`, que
era la dispersión entre episodios de la misma corrida disfrazada de dispersión entre corridas.

### Repetir una corrida reutilizaba la memoria de la anterior

La memoria vive en una SQLite por nombre de experimento y nunca se limpiaba al empezar. Repetir
configuración y semilla significaba que los episodios nuevos podían recuperar lecciones de la
corrida vieja, y además los JSONL se sobrescribían. Contaminación silenciosa, que es la peor clase.

Ahora correr sobre un experimento que ya tiene episodios de esas semillas **falla** con un
`FileExistsError` que nombra las semillas sucias y la salida: `--rehacer`, que borra los JSONL y la
memoria de esas semillas y solo de ésas. El valor por defecto es fallar, no limpiar, porque borrar
450.000 tokens de datos por accidente es más caro que un mensaje de error.

### El JSONL guardaba el modelo pedido, no el devuelto

`RespuestaChat` ya traía el identificador que devuelve el endpoint, pero se perdía antes de llegar
al archivo. Si el endpoint sirve una variante distinta de la pedida, la corrida deja de ser
reproducible y nada lo delata. Ahora `TurnoLLM` lleva `modelo_devuelto` y la cabecera del episodio
trae `modelos_devueltos`.

### El quinto defecto sigue abierto a propósito

`veces_recuperada` sube en cada turno en que la lección aparece (0, 3 y 10), mientras `veces_util`
sube una vez por episodio. El techo real de la proporción es 1/3, por debajo del umbral de 0,30 con
que `archivar_inutiles()` retira lecciones. El arreglo es de una línea —contar episodios contra
episodios—, pero los números «5 recuperaciones» y «0,3» están literales en el paso 8 de `PLAN.md`,
y cambiar una métrica se pregunta antes. Queda anotado y sin tocar.

### La prueba estadística, y el techo que impone el número de semillas

`eval/stats.py` hace la comparación que pide el protocolo: no paramétrica y **emparejada por
semilla**. El emparejamiento no es un detalle de estilo; la semilla fija el escenario y los guiones
de los dos atacantes, así que la misma semilla en dos condiciones es la misma pelea con distinto
defensor. Comparar sin emparejar tira esa información y mete la varianza entre escenarios, que es
grande, dentro del error.

La prueba es una permutación exacta de signos: con n semillas hay 2^n asignaciones de signo
posibles, se recorren todas y el p es la fracción cuya media absoluta iguala o supera la observada.
De ahí sale un límite que conviene ver antes de gastar tokens y no después:

| semillas | p mínimo alcanzable |
| --- | --- |
| 5 | 0,0625 |
| 6 | 0,03125 |
| 8 | 0,0078 |

Con 5 semillas —las que dice `PLAN.md`— **ninguna comparación puede dar p < 0,05**, ni con el
patrón de datos más favorable posible, porque el p mínimo es 2/2^n. Más episodios por semilla no
arreglan nada: el n de la prueba es el número de semillas, no el de episodios. Hay una prueba que
fija esto (`test_con_cinco_semillas_ninguna_comparacion_puede_ser_significativa`) y `tabla()` avisa
en la salida cuando el p mínimo de la rejilla ya está por encima de 0,05, así nadie lee un
«no significativo» como evidencia de que no hay efecto.

`Comparacion.concluyente` exige las dos cosas: `p < 0,05` **y** `p_minima < 0,05`. El signo se lee
con `MENOS_ES_MEJOR`, porque en unas métricas mejorar es bajar (turnos hasta detectar, hosts
comprometidos, falsos positivos) y en otras subir.

Aplicada a los datos que ya existen, la fase 2 tiene su primer resultado defendible: con 20
semillas emparejadas, el defensor LLM detecta al sigiloso en el turno 10,2 contra 17,6 del defensor
por reglas (p = 0,035), paga esa detección con falsos positivos (7,6 contra 0; p < 0,0001) y **no**
mejora de forma concluyente los hosts comprometidos (1,65 contra 2,05; p = 0,50).

### El modo retenido: memorizar la trayectoria o aprender a defender

Dentro de una semilla el escenario no cambia nunca, así que «C mejora» podría ser «C memorizó esta
red». La separación es `--retenidas`: corre episodios en semillas nuevas leyendo la memoria ya
entrenada en otras, y **no escribe nada** —ni episodios en la base, ni reflexiones, ni contadores de
utilidad—. Sale en `runs/<nombre>_retenidas/`, aparte, así no se mezcla con el entrenamiento.

El permiso de leer entre semillas es explícito y por llamada: `candidatas()` y `resumenes()` ganaron
un argumento `tambien_semillas` que hay que nombrar cada vez, y el `Recuperador` solo lo usa si se
construyó con `semillas_fuente`. La regla «la memoria nunca cruza semillas» sigue siendo el valor
por defecto en todos los caminos del código; cruzarla es un modo que se pide a mano y que queda
escrito en la cabecera del JSONL. El modo se niega a evaluar una semilla que ya está entrenada, y se
niega también si la memoria está vacía en esa condición.

### La curva y la pendiente, que es el paso 3 de la fase 4

`curva_aprendizaje()` existía desde la fase 1 y no recibía nada: tomaba episodios sueltos y el
informe la declaraba pendiente. Ahora lee las filas de métricas de `runs/` y dibuja, por índice de
episodio, la media **entre semillas** con una banda de una desviación entre semillas. La dispersión
dentro de una semilla no se dibuja, por lo mismo que no entra en la tabla: sus episodios no son
independientes. Cuando una condición tiene una sola semilla, la figura lo dice en el pie en vez de
pintar una banda de cero y dejar que parezca precisión.

La pendiente que pide `docs/protocolo.md` es una recta por semilla y la media de esas pendientes, no
una recta sobre todos los episodios juntos. La diferencia importa: las semillas difieren entre sí
mucho más que un episodio del siguiente dentro de una, así que una sola recta sobre el montón mezcla
el nivel de cada semilla con su tendencia. La p sale de la misma permutación de signos, ahora sobre
las pendientes.

En la única secuencia de C que existe las tres pendientes van hacia abajo —detección del sigiloso
−0,55 turnos por episodio, falsos positivos −1,08, hosts comprometidos −0,35— y las tres salen con
p = 1,00, porque con una semilla no hay signos que permutar. Es la forma correcta de leer esa
corrida: la dirección es la esperada y la evidencia es ninguna.

## 9. Riesgos de diseño

| Riesgo | Por qué importa | Mitigación |
| --- | --- | --- |
| Entorno mal calibrado | si todas las condiciones empatan, no hay nada que medir | la fase 1 no termina hasta que un defensor por reglas gane entre 30 % y 60 % |
| Fuga del estado verdadero | infla todos los resultados sin fallar de forma visible | `observation.py` separado, con prueba dedicada |
| Memoria entre semillas | infla la condición C | clave `(condicion, semilla)` y semillas de prueba de solo lectura |
| Reflexiones genéricas | C no supera a B y el resultado es nulo por construcción | esquema obligatorio, validación y archivo por baja utilidad |
| Memorizar la trayectoria | dentro de una semilla el escenario y los atacantes no cambian, así que «mejorar» puede ser recordar un episodio concreto | la fase 4 decide: evaluar la memoria de una secuencia en una semilla no vista, o limitar lo que se afirma a adaptación a una red concreta |
| Variabilidad del LLM | ruido entre corridas | temperatura 0.2, caché, 5 semillas, se reporta la desviación |
| Retiro de un endpoint | la corrida se corta a medias | modelo en configuración, reservas verificadas, caché en disco |

## 10. Alcance

Todo es simulado. Vulnerabilidades ficticias: identificador, probabilidad y efecto. Acciones de un
catálogo cerrado. Sin exploits, payloads, comandos, red real, DNS real ni contacto con sistemas de
terceros. La clave de API vive en `.env`, ignorado por git.

Si alguna vez se acerca el entorno a algo real (la fase 5 menciona un mini cyber range en Docker),
se diseña primero el aislamiento sin salida a internet y se avisa antes de implementarlo.
