# Sandbox 2v1 con defensor que se automejora

[![pruebas](https://github.com/thomaszambrano/Self-ImprovementAgent/actions/workflows/pruebas.yml/badge.svg)](https://github.com/thomaszambrano/Self-ImprovementAgent/actions/workflows/pruebas.yml) [![licencia MIT](https://img.shields.io/badge/licencia-MIT-blue.svg)](LICENSE) [![Python 3.11](https://img.shields.io/badge/python-3.11-blue.svg)](https://www.python.org/downloads/release/python-3110/) [![demo en vivo](https://img.shields.io/badge/demo-sandbox--2v1.vercel.app-black.svg)](https://sandbox-2v1.vercel.app)

**[Ver el proyecto funcionando → sandbox-2v1.vercel.app](https://sandbox-2v1.vercel.app)** · el resultado, las tablas y cuatro episodios reales que se reproducen turno a turno en
el navegador, sin instalar nada.

Sandbox académico y defensivo: **2 atacantes guionizados** (sigiloso y ruidoso) contra
**1 defensor LLM** en una red simulada de ~10 hosts. Tras cada episodio el defensor escribe una
reflexión, la guarda en memoria y la recupera en el siguiente.

**Pregunta:** ¿la reflexión (condición C) mejora la defensa frente a no tener memoria (A) y a
tener memoria cruda (B)?

Todo es simulado. Las vulnerabilidades son ficticias (un identificador, una probabilidad y un
efecto) y los agentes eligen de un catálogo cerrado de acciones. No hay exploits, payloads,
comandos reales ni tráfico fuera del simulador.

<details>
<summary><b>In English</b> — what this repository is, in one paragraph</summary>

A controlled benchmark of self-improvement in LLM agents, in a fully simulated and defensive
setting: two scripted attackers against one LLM defender on a ~10-host simulated network. After
each episode the defender writes a lesson, stores it, and retrieves it in the next one. Four arms
over a fixed seed grid — no memory, raw episode memory, retrieved reflection, and a
measured-pattern reflection — plus a rules-based floor and a hand-seeded oracle ceiling. **The
answer is negative, and that is the contribution**: reflection did not improve detection, the
agent does not improve across episodes, and the ceiling test shows the defender *does* apply a
good lesson (3.83 turns, 1.8 from the environment's floor). The bottleneck is **writing** the
lesson: a valid pattern exists in 93-97% of episodes and the model finds one 9% of the time.
Every figure is recomputed from a committed CSV, so the whole study reproduces from a clean clone
with no API key. All vulnerabilities are fictional; there is no exploit code, payload, or real
network traffic anywhere in this repository.

</details>

## El resultado, corto

**La respuesta fue que no.** Sobre 250 episodios y 13,2 M de tokens, la reflexión no mejoró la
detección: 12,88 turnos contra los 16,63 de la memoria cruda, con p = 0,219 en la prueba
emparejada por semilla — no separa. Y disparó el **triple de falsas alarmas** (15,7 contra 4,8;
ese sí, p = 0,031). Ninguna de las dos condiciones mejora a lo largo de los episodios.

Lo interesante es el diagnóstico. Una prueba del techo —sembrar una lección escrita a mano por el
experimentador— baja la detección a **3,83 turnos**, a 1,8 del piso del propio entorno. El
defensor sí sabe usar una buena lección; **el cuello de botella es escribirla**. Eso es lo que
motivó la fase 4b: que la lección deje de ser una frase y pase a ser un patrón que se mide contra
el ruido del propio episodio antes de guardarse.

**La fase 4b también salió nula, y acotó el problema.** Con el patrón medido, el episodio 1
detecta *más tarde* que el episodio 0 (10,67 contra 7,92 turnos, p = 0,500) sobre 12 semillas ×
2 episodios. La razón es que el modelo pasa el filtro en 4 de 44 intentos: en 10 de las 12
semillas no hubo lección que inyectar, así que el episodio 1 repitió el 0 entero. Esta vez la
rejilla sí daba para detectar un efecto —el p más bajo alcanzable era 0,0005—, de modo que es un
cero medido y no un cero por falta de datos. Y un sondeo sobre los episodios ya corridos dice que
en el 93-97 % de ellos *existe* un patrón que pasaría el filtro: **la señal es aprendible y lo
que falla es escribirla**, que es una conclusión más estrecha y más útil que «la memoria no
sirve».

El detalle, con las tablas y lo que estos resultados *no* dicen, está en
[`docs/resultados.md`](docs/resultados.md).

## Pruébalo en 60 segundos, sin clave de API

La mayor parte del proyecto corre sin llamar a ningún modelo. Tras `uv venv --python 3.11 &&
uv pip install -e ".[dev]"`:

```bash
# 1. Las 380 pruebas, sin red y sin clave
#    (en un clon limpio salen 379 passed, 1 skipped: la que se salta compara el CSV
#     contra los JSONL de runs/, y runs/ no viaja en el repositorio)
.venv/bin/python -m pytest

# 2. 20 episodios completos contra un defensor por reglas: medio segundo, cero tokens
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/base_reglas.yaml

# 3. La tabla del estudio y la prueba estadistica, rehechas desde el CSV commiteado
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/C_reflexion.yaml --tabla --desde-csv \
    --comparar B_memoria_cruda --comparar A_sin_memoria --prueba

# 4. Un episodio real del defensor LLM, turno a turno, en el navegador
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.replay \
    docs/datos/episodios_ejemplo/C_reflexion/ep_0000_01.jsonl

# 5. El sitio publico entero, el mismo que esta en sandbox-2v1.vercel.app
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.sitio
```

El paso 3 merece una nota, porque es la parte de la que más orgulloso estoy del montaje: `runs/`
pesa 16 MB y está en `.gitignore`, así que quien clona no tiene las corridas. `--desde-csv` rehace
**las mismas cifras** desde [`docs/datos/episodios.csv`](docs/datos/episodios.csv), y hay una
prueba que falla si el CSV y los JSONL dejan de dar el mismo resumen. Ninguna cifra publicada
depende de un disco al que nadie más tiene acceso.

El paso 4 abre el episodio 1 de la semilla 0 de la condición C: se ve la lección que el defensor
escribió al final del episodio 0, recuperada e inyectada en su prompt, y lo que decidió en cada
turno. Hay cuatro episodios de ejemplo en
[`docs/datos/episodios_ejemplo/`](docs/datos/episodios_ejemplo).

El paso 5 escribe `sitio/` con siete páginas y 285 KB: la portada con el resultado, la tabla
del estudio, el informe gráfico y los cuatro episodios navegables. Se construye **solo con lo
que viaja en el repositorio** —el CSV, los episodios de ejemplo y la sonda de dificultad— más un
episodio por reglas que se corre al vuelo y es determinista por semilla. No toca `runs/` ni llama
a ningún modelo, así que sale igual en cualquier clon. `tests/test_sitio.py` vuelve a calcular
las cifras de la portada desde el CSV y falla si el HTML dice otra cosa: la página publicada no
puede adelantar un resultado que los datos no respalden.

Para correr episodios con el defensor LLM de verdad sí hace falta una clave de
[build.nvidia.com](https://build.nvidia.com/models) (ver [Instalar](#instalar)).

## Documentos

| Archivo | Qué contiene |
| --- | --- |
| [`PLAN.md`](PLAN.md) | Fuente de verdad: las 6 fases, la estructura y el esquema de memoria |
| [`docs/protocolo.md`](docs/protocolo.md) | El experimento: pregunta, condiciones A/B/C, métricas, presupuesto |
| [`docs/diseno.md`](docs/diseno.md) | La arquitectura y por qué está así |
| [`docs/modelos_nvidia.md`](docs/modelos_nvidia.md) | Qué modelos se pueden llamar y los límites reales, medidos |
| [`docs/resultados.md`](docs/resultados.md) | **Los resultados de la fase 4**: la tabla A/B/C, la prueba emparejada, la prueba del techo y qué salió |
| [`docs/bitacora.md`](docs/bitacora.md) | Qué se hizo, qué se decidió y qué se rompió, por semana |
| [`docs/datos/episodios.csv`](docs/datos/episodios.csv) | **Una fila por episodio corrido**: el respaldo de las cifras, porque `runs/` no está en git |
| [`docs/datos/episodios_ejemplo/`](docs/datos/episodios_ejemplo) | Cuatro episodios completos en JSONL, para ver el replay sin tener que correr nada |
| [`docs/fase2_docker.md`](docs/fase2_docker.md) | El mini cyber range en Docker: **diseño, sin construir**, y por qué no conviene construirlo todavía |
| [`docs/datos/agresividad_200.json`](docs/datos/agresividad_200.json) | La sonda de dificultad de la fase 1, para que el informe gráfico se arme en un clon limpio |
| [`src/sandbox2v1/eval/sitio.py`](src/sandbox2v1/eval/sitio.py) | Genera [el sitio público](https://sandbox-2v1.vercel.app) desde lo que viaja en el repositorio |
| [`CLAUDE.md`](CLAUDE.md) | Convenciones de trabajo |

Las cifras de `docs/modelos_nvidia.md` se vuelven a medir con las sondas de la misma carpeta:

```bash
.venv/bin/python docs/sonda_catalogo.py     # modelos invocables + interruptor de razonamiento
.venv/bin/python docs/sonda_limites.py      # embed, rerank y ráfaga en paralelo
.venv/bin/python docs/sonda_secuencial.py   # ritmo secuencial sostenido
PYTHONPATH=src .venv/bin/python docs/sonda_calibracion.py 200   # calibración del entorno (sin red)
PYTHONPATH=src .venv/bin/python docs/sonda_agresividad.py 200   # dificultad por nivel de atacante
PYTHONPATH=src .venv/bin/python docs/sonda_vara.py              # ¿la vara de la fase 4b se puede cumplir?
PYTHONPATH=src .venv/bin/python docs/sonda_vara.py \
    --solo-transferencia                                        # ¿el patrón sirve en el episodio siguiente?
PYTHONPATH=src .venv/bin/python docs/prevuelo_c2.py             # el camino entero de C2 sobre el entorno real
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.report       # informe gráfico -> runs/informe.html
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.export       # extracto de runs/ -> docs/datos/ (tras cada corrida)
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/base_reglas.yaml               # línea base sin LLM, no gasta API
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/A_sin_memoria.yaml             # defensor LLM sin memoria
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/C_reflexion.yaml \
    --seed 3 --episodios 10                                     # una secuencia con reflexión
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.replay \
    runs/base_reglas/ep_0007.jsonl                              # ver un episodio turno a turno
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/A_sin_memoria.yaml \
    --tabla --comparar base_reglas --prueba                     # comparar sin correr nada
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/C2_patron.yaml                 # fase 4b: lección como patrón medido
```

En B y C la memoria se acumula **dentro** de cada semilla: una semilla es una secuencia de
episodios en orden, y al pasar a la siguiente se empieza de cero. Los archivos pasan a
llamarse `ep_0007_00.jsonl`, `ep_0007_01.jsonl`… y cada uno lleva su propia reflexión y lo
que recuperó. Una secuencia de 10 episodios de C son unos 450.000 tokens.

**La cuarta condición, C2 (fase 4b).** `configs/experiments/C2_patron.yaml` es C con el cuello
de botella cambiado. La fase 4 midió que el defensor sabe aplicar una buena lección —con una
escrita a mano detecta en 3,83 turnos, a 1,8 del piso del entorno— y que lo que fallaba era la
lección: en 59 de 60 episodios aparecen los seis tipos de alerta, así que una regla «si aparece
ALERTA_X» tiene el antecedente siempre verdadero. En C2 la lección es una cadena de 1 a 3 alertas
con tipo, subred y ventana de turnos, y **se mide contra las alertas del propio episodio antes de
guardarse**: si no acierta sobre hosts realmente comprometidos, y no supera por el doble a un
patrón que se dispare sobre cualquier host con alguna alerta, se descarta. Además se recupera la
señal y no la orden (`accion_sugerida` se guarda pero no entra al prompt) y el crédito se mide en
cuatro ejes contra el episodio 0 de la propia semilla, archivando lo que empeora cualquiera de
ellos. Escenario, atacantes, modelo y presupuesto de recuperación son los mismos que en A, B y C.

**Corrida el 15-dic-2026, y salió nula.** El episodio 1 detecta más tarde que el 0 (10,67 contra
7,92 turnos, p = 0,500) con un p mínimo alcanzable de 0,0005, así que la rejilla sí daba para
detectar un efecto. El motivo es que el filtro casi nunca deja pasar nada: 4 lecciones válidas de
44 intentos, y solo 2 de las 12 semillas tuvieron lección en el episodio 0, que es la única que
alimenta al 1. En las otras diez el prompt del episodio 1 salió idéntico al del 0 y la caché por
hash devolvió la traza entera. Los veinte rechazos se reparten en 12 patrones que disparan sobre
el ruido de fondo con precisión 0,00, 6 que no se cumplen en ningún host, y 2 que aciertan pero
nombrando la subred en vez de la conducta. Como `docs/sonda_vara.py` ya había medido que existe
un patrón válido en el 93-97 % de los episodios, lo que esto acota es que **la señal es
aprendible y el modelo no la escribe** — y que un pre-vuelo cuyo doble hace de modelo ideal mide
la tubería y no esa capacidad, que es justo la variable del experimento. Las cifras y las tres
familias de rechazo están en [`docs/resultados.md`](docs/resultados.md), sección 10.

`docs/sonda_vara.py` contesta sin gastar API las dos preguntas que podían invalidar la
corrida, sobre los 120 episodios que ya están en `runs/`: la vara se puede cumplir (hay algún
patrón que pasa en el 93-97% de los episodios) y un patrón que pasa en un episodio sigue
discriminando en el siguiente el 57,7% de las veces en C, 6,9× la tasa base. El mismo sondeo
encontró un agujero: la forma más fácil de pasar la vara era nombrar la subred donde vive el
atacante, que es el mapa fijo del escenario y no una lección. Por eso la precisión trivial se
mide ahora **dentro del ámbito del propio patrón** (ver `docs/bitacora.md`, 14-dic-2026).

`docs/prevuelo_c2.py` corre el camino entero de C2 —entorno real, `destilar` real, solo las
llamadas de red en falso— y comprueba los seis sellos que las pruebas con dobles no pueden
comprobar: que el prompt de reflexión se renderice con las subredes dentro, que `validar()`
acepte un patrón bueno contra las alertas reales, que la lección llegue a la tabla, que el
episodio 1 la recupere, que la acción sugerida **no** entre al prompt y que el crédito se
escriba en los cuatro ejes. Pasa en las tres semillas que prueba por defecto.

Una corrida de 20 semillas dura horas y va en serie. Lánzala con `caffeinate -i`: si el Mac
se suspende, el proceso se para sin dar error y el hueco en `runs/` parece un fallo del
endpoint (ver `docs/bitacora.md`).

Correr un experimento que ya tiene episodios de esas semillas **falla**, para que la memoria
vieja no se cuele en la corrida nueva. Si de verdad quieres repetirla, `--rehacer` borra los
JSONL y la memoria de esas semillas, y solo de ésas.

### Comparar condiciones

`--tabla` rehace la tabla desde los JSONL que ya están en `runs/`, sin correr nada ni gastar
API, y `--comparar <otro>` pone otro experimento en la misma tabla. Con `--prueba` añade la
comparación estadística del protocolo: una permutación exacta de signos **emparejada por
semilla**, porque la semilla fija el escenario y los guiones de los dos atacantes, así que la
misma semilla en dos condiciones es la misma pelea con distinto defensor.

El número de semillas pone un techo que conviene ver antes de gastar tokens: con n semillas el
p mínimo posible es 2/2^n, o sea **0,0625 con 5 semillas**, que ya está por encima de 0,05.
Con 5 semillas ninguna comparación puede ser significativa, ni con los datos más favorables, y
más episodios por semilla no lo arreglan (el n de la prueba son las semillas). Hacen falta 6
como mínimo; con 8 el techo baja a 0,0078. La tabla avisa cuando la rejilla no alcanza.

`--desde N` descarta los primeros N episodios de cada secuencia, porque en B y C el episodio 0
corre con la memoria vacía y no es comparable con el resto.

### ¿Aprendió a defender o memorizó la red?

Dentro de una semilla el escenario y los atacantes no cambian en los 10 episodios, así que una
mejora de C puede ser memoria de esa trayectoria concreta. `--retenidas` separa las dos cosas:
corre episodios en semillas nuevas leyendo la memoria ya entrenada en otras, y **no escribe
nada** (ni episodios, ni reflexiones, ni contadores de utilidad). Sale aparte, en
`runs/<nombre>_retenidas/`.

```bash
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/C_reflexion.yaml --retenidas 101 --retenidas 102
```

Es el único camino del código en que la memoria cruza semillas, hay que pedirlo a mano y queda
anotado en la cabecera del JSONL. Se niega a evaluar una semilla que ya esté entrenada.

### Ver un episodio

`eval/replay.py` convierte un JSONL de `runs/` en una página que reproduce el episodio
turno a turno: las subredes como capas de izquierda a derecha en el sentido en que avanza
el atacante, los hosts como nodos, y cada acción como un pulso que viaja por la conexión
que usó. Al lado, el panel con las acciones del turno, la razón que dio cada agente y las
cifras.

No simula nada: todo lo que dibuja sale del archivo. La página pinta la verdad y la vista
del defensor por separado, así que lo que se ve de un vistazo es **el punto ciego**: los
hosts comprometidos de verdad que el defensor todavía no sabe que lo están, en borde
ámbar. Ésa es la información que una tabla de medias no deja ver.

Para que una corrida abra el visor al acabar:

```bash
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/base_reglas.yaml --ver
```

Los episodios grabados antes de la fase 2 no llevan la foto por turno; el visor los abre
igual, con un aviso, y dibuja las acciones sin el estado.

## Los datos

`runs/` está en `.gitignore` —son gigas de JSONL— y vive solo en el portátil donde se corrió.
Para que las cifras no dependan de ese disco, `docs/datos/episodios.csv` lleva **una fila por
episodio** con todos los campos de su línea `metricas`, y `docs/datos/MANIFIESTO.md` el sha256
de cada JSONL del que salió. Con el CSV se rehacen las tablas y las pruebas del protocolo sin
`runs/` y sin llamar a ningún modelo:

```bash
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
    --config configs/experiments/C_reflexion.yaml --tabla --desde-csv \
    --comparar B_memoria_cruda --prueba                               # el estudio, desde el CSV
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.export             # reescribirlo tras correr
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.export --verificar  # ¿sigue al día?
```

Y en [`docs/datos/episodios_ejemplo/`](docs/datos/episodios_ejemplo) hay cuatro episodios
completos —uno por reglas, uno de A, y los dos primeros de una secuencia de C— para que `replay`
tenga algo que reproducir en un clon limpio.

`tests/test_export.py` comprueba que las medias publicadas en `docs/resultados.md` salen del
CSV commiteado, así que si el documento y los datos dejan de coincidir, el CI lo dice.

## El sitio público

[**sandbox-2v1.vercel.app**](https://sandbox-2v1.vercel.app) es el proyecto en una página: el
resultado, el bucle que se puso a prueba, la tabla del estudio, el informe gráfico y los cuatro
episodios de ejemplo reproducibles turno a turno. No hay que instalar nada ni tener clave.

`eval/sitio.py` lo genera, y lo hace con una restricción que es la que permite publicarlo sin
miedo: **se construye solo con lo que viaja en el repositorio**. Las fuentes son tres y se pueden
auditar —`docs/datos/episodios.csv`, los cuatro JSONL de `docs/datos/episodios_ejemplo/` y la
sonda de dificultad `docs/datos/agresividad_200.json`— más un episodio con el defensor por
reglas que se corre al vuelo, que no gasta API y es determinista por semilla. No lee `runs/`, que
solo existe en un portátil, y no llama a ningún modelo.

```bash
# Siempre los dos juntos: desplegar sin reconstruir publica una version vieja, y eso ya paso
# una vez (la pagina decía que salía de runs/ después de que el código dejara de leer runs/).
PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.sitio && (cd sitio && vercel deploy --prod)
```

`tests/test_sitio.py` recalcula las cifras de la portada desde el CSV y falla si el HTML dice
otra cosa; también comprueba que ninguna página filtre una clave o una ruta del portátil, que
no haya ningún recurso externo —se abren con el wifi apagado— y que los enlaces internos
apunten a páginas que de verdad se escriben.

## Instalar

Requiere Python 3.11. La clave de [build.nvidia.com](https://build.nvidia.com/models) **solo hace
falta para correr episodios con el defensor LLM**: las pruebas, la línea base por reglas, las
sondas, el replay y las tablas del estudio funcionan sin ella.

```bash
uv venv --python 3.11
uv pip install -e ".[dev]"
cp .env.example .env     # solo si vas a correr episodios con LLM: pega tu NVIDIA_API_KEY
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

### En GitHub

`.github/workflows/pruebas.yml` corre la misma suite en cada push y cada pull request a `main`,
con Python 3.11 y sin un solo secreto: la suite entera sustituye el cliente LLM, así que no
necesita `NVIDIA_API_KEY` ni `.env`. Si una prueba nueva los necesita de verdad, está mal
escrita; el experimento se reproduce desde los JSONL de `runs/`, no desde el endpoint.

El CI **no corre episodios**. Una secuencia de 10 cuesta ~450.000 tokens de API y se lanza a
mano. Además comprueba una regla de alcance del proyecto: que ningún módulo del entorno ni de
los atacantes importe un cliente de red. El único que habla con el exterior es el del defensor,
`agents/llm_client.py`.

## Estado

| Fase | Qué | Estado |
| --- | --- | --- |
| 0 | Esqueleto, cliente LLM con caché, protocolo | **terminada** (7-dic-2026): prueba de humo en verde, 11 pruebas pasan |
| 1 | Entorno simulado: motor, red, telemetría, atacantes | **terminada** (7-dic-2026): calibrado en 54 %, eje de agresividad medido, informe gráfico, 45 pruebas pasan |
| 2 | Línea base: defensor LLM sin memoria y métricas | **terminada** (8-dic-2026): reglas 60% contra LLM 90% sobre 20 semillas, 0 errores de formato, 91 pruebas pasan |
| 3 | Bucle de reflexión y memoria (A/B/C) | **terminada** (9-dic-2026): 10 episodios de C en la semilla 3, 10 reflexiones válidas al primer intento, 6 lecciones tras deduplicar, 208 pruebas pasan |
| 4 | Evaluación: B y C en 6 semillas × 10 episodios, A reusada de la fase 2 | **corrida y cerrada** (10-dic-2026): 180 episodios nuevos (C recorrida tras arreglar el contador de crédito), 0 errores de JSON, 8,6 M de tokens. El resultado va en contra de la hipótesis: la memoria no mejora la detección y la reflexión dispara el triple de falsas alarmas que la memoria cruda. La prueba del techo muestra que el cuello de botella es la reflexión, no el defensor: con una lección escrita a mano el mismo defensor detecta en 3,83 turnos. Todo en [`docs/resultados.md`](docs/resultados.md) |
| 4b | Segunda vuelta de la reflexión: la lección es un patrón medido (C2) | **corrida y cerrada** (15-dic-2026): la lección pasa a ser una cadena de 1 a 3 alertas que se mide contra el ruido del propio episodio antes de guardarse; se recupera la señal y no la orden; el crédito es de cuatro ejes contra el episodio 0. Rejilla: 12 semillas × 2 episodios, 24 episodios, 253 k tokens de API de verdad (el 83 % de las llamadas las sirvió la caché). **Resultado nulo con la rejilla capaz de detectarlo** (p = 0,500, p mínimo 0,0005): el modelo pasa el filtro en 4 de 44 intentos, así que 10 de las 12 semillas llegaron al episodio 1 sin lección y lo repitieron entero. Hallazgo: existe un patrón válido en el 93-97 % de los episodios y el modelo da con uno el 9 % de las veces. El pre-vuelo (`docs/prevuelo_c2.py`) pasó los seis sellos y no pudo ver esto: su doble hace de modelo ideal. 380 pruebas pasan |
| 5 | Extensión: atacante LLM que también reflexiona | **opcional y no abierta.** `PLAN.md` la marca opcional y el propio plan le pone el riesgo al lado: atacantes que aprenden vuelven inestable la medición. El estudio cierra en la 4b, con las seis preguntas contestadas en [`docs/resultados.md`](docs/resultados.md) §11 |

## Configuración

El modelo nunca está escrito en el código: sale de [`configs/modelos.yaml`](configs/modelos.yaml).
Temperatura fija en 0.2 y se registra el nombre exacto del modelo que devuelve el endpoint.

Dos cosas medidas en la fase 0 que conviene saber antes de tocar nada:

- **El defensor es un modelo de razonamiento y razona por defecto.** Si no se apaga, gasta todos los
  tokens pensando y devuelve una respuesta vacía. Las llamadas van con `pensar=False`; razonar cuesta
  ~14× más tokens de salida y el costo por decisión no está acotado.
- **Los episodios corren en secuencia, nunca en paralelo.** El límite del endpoint es de concurrencia:
  90 llamadas en paralelo dan 62 rechazos; 45 seguidas dan cero, a 54,8 por minuto.

| Variable de entorno | Para qué |
| --- | --- |
| `NVIDIA_API_KEY` | clave de build.nvidia.com (solo para episodios con defensor LLM) |
| `SANDBOX2V1_RPM` | llamadas por minuto que el cliente se permite (30 por defecto) |
| `SANDBOX2V1_CACHE_DIR` | dónde vive la caché (`.cache/llm` por defecto) |
| `SANDBOX2V1_SIN_CACHE` | `1` para ignorar la caché al depurar |


## Licencia

[MIT](LICENSE). Copyright (c) 2026 Thomas Osorio Zambrano.

Se puede usar, copiar, modificar y redistribuir, incluido en trabajo comercial, conservando el
aviso de copyright. El software se entrega sin garantía.

Lo que la licencia cubre es el código y la documentación de este repositorio. Las cifras salen de
corridas propias contra endpoints de NVIDIA y están respaldadas en
[`docs/datos/episodios.csv`](docs/datos/episodios.csv); cada JSONL tiene su sha256 en
[`docs/datos/MANIFIESTO.md`](docs/datos/MANIFIESTO.md), así que cualquiera puede comprobar que la
tabla publicada sale de esos datos y no de otros.

## Cómo citarlo

```bibtex
@software{osorio2026sandbox2v1,
  author  = {Osorio Zambrano, Thomas},
  title   = {Sandbox 2v1: un defensor LLM que se automejora por reflexión},
  year    = {2026},
  url     = {https://github.com/thomaszambrano/Self-ImprovementAgent},
  note    = {Resultado negativo y acotado: el cuello de botella no es aplicar la lección sino
             escribirla. 250 episodios, 13,2 M de tokens, licencia MIT.}
}
```

El antecedente directo es [Reflexion (Shinn et al., 2023)](https://arxiv.org/abs/2303.11366);
este trabajo lo aplica a defensa de red simulada y lo somete a condiciones de control.
