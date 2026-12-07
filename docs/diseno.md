# Diseño del sandbox 2v1

Cómo está construido el sistema y por qué. `PLAN.md` dice qué se construye y en qué orden; este
documento explica las decisiones de arquitectura. `docs/protocolo.md` cubre el experimento.

Estado: la fase 0 está terminada. Las secciones marcadas **(por construir)** describen el diseño
acordado, no código que exista ya.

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
runner/           episode (un episodio), experiment (condiciones × semillas)
  ↓
eval/             metrics, report        →  runs/*.jsonl
```

Cada fase de `PLAN.md` toca una capa. Es a propósito: permite terminar una fase y probarla sin que
la siguiente exista todavía.

### Qué hace cada módulo

| Módulo | Responsabilidad | Estado |
| --- | --- | --- |
| `env/network.py` | `Host`, `Subred`, `Servicio`, `VulnFicticia` | por construir (fase 1) |
| `env/actions.py` | catálogo cerrado de acciones; valida objetivo y precondiciones | por construir (fase 1) |
| `env/telemetry.py` | alertas por acción según su ruido, más falsos positivos de fondo | por construir (fase 1) |
| `env/engine.py` | turnos, aplica acciones, guarda el estado verdadero, decide el fin | por construir (fase 1) |
| `env/observation.py` | vista parcial por agente, en texto y en JSON | por construir (fase 1) |
| `agents/base.py` | interfaz `Agent.act(observacion) -> accion` | por construir (fase 1) |
| `agents/scripted_attackers.py` | atacante sigiloso y atacante ruidoso | por construir (fase 1) |
| `agents/llm_defender.py` | prompt, llamada, validación Pydantic, reintento | por construir (fase 2) |
| `agents/llm_client.py` | `chat`, `embed`, `rerank` con caché, límite y reintentos | **listo (fase 0)** |
| `memory/schema.py` | modelos Pydantic de `Episodio` y `Reflexion` | por construir (fase 3) |
| `memory/store.py` | SQLite con el vector de cada reflexión | por construir (fase 3) |
| `memory/reflect.py` | prompt de reflexión y su validación | por construir (fase 3) |
| `memory/retrieve.py` | embed, recupera 20, reordena, devuelve 3 | por construir (fase 3) |
| `runner/episode.py` | un episodio completo, escribe el JSONL | por construir (fase 2) |
| `runner/experiment.py` | condiciones × semillas, en secuencia | por construir (fase 4) |
| `eval/metrics.py` | las métricas del protocolo | por construir (fase 2) |
| `eval/report.py` | tablas, curvas y la prueba estadística | por construir (fase 4) |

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

## 9. Riesgos de diseño

| Riesgo | Por qué importa | Mitigación |
| --- | --- | --- |
| Entorno mal calibrado | si todas las condiciones empatan, no hay nada que medir | la fase 1 no termina hasta que un defensor por reglas gane entre 30 % y 60 % |
| Fuga del estado verdadero | infla todos los resultados sin fallar de forma visible | `observation.py` separado, con prueba dedicada |
| Memoria entre semillas | infla la condición C | clave `(condicion, semilla)` y semillas de prueba de solo lectura |
| Reflexiones genéricas | C no supera a B y el resultado es nulo por construcción | esquema obligatorio, validación y archivo por baja utilidad |
| Variabilidad del LLM | ruido entre corridas | temperatura 0.2, caché, 5 semillas, se reporta la desviación |
| Retiro de un endpoint | la corrida se corta a medias | modelo en configuración, reservas verificadas, caché en disco |

## 10. Alcance

Todo es simulado. Vulnerabilidades ficticias: identificador, probabilidad y efecto. Acciones de un
catálogo cerrado. Sin exploits, payloads, comandos, red real, DNS real ni contacto con sistemas de
terceros. La clave de API vive en `.env`, ignorado por git.

Si alguna vez se acerca el entorno a algo real (la fase 5 menciona un mini cyber range en Docker),
se diseña primero el aislamiento sin salida a internet y se avisa antes de implementarlo.
