# Plan por fases: sandbox 2v1 con defensor que se automejora (v1)

7 de diciembre de 2026 · Tomando

> Copia en Markdown del documento original: https://claude.ai/artifact/BCfCREbKedv6aMrrpFiUMA. Los dos diagramas del original se redibujaron aquí como bloques mermaid.

## Resumen y supuestos

La v1 es un sandbox simulado de unos 10 hosts con vulnerabilidades ficticias, donde 2 atacantes con perfiles distintos enfrentan a 1 defensor LLM que, tras cada episodio, escribe una reflexión corta, la guarda en memoria y la recupera al empezar el siguiente. La pregunta de investigación es si esa reflexión mejora de forma medible la defensa frente a no tener memoria o tener solo memoria cruda.

El repositorio [thomaszambrano/Self-ImprovementAgent](https://github.com/thomaszambrano/Self-ImprovementAgent) está vacío hoy (sin commits), así que el plan parte de cero. Todo el trabajo es defensivo y académico: no hay exploits reales, ni tráfico fuera del sandbox, ni contacto con sistemas de terceros.

**Supuestos de este plan** (no confirmados todavía con el profesor):

- **Enfoque:** agentes LLM, no aprendizaje por refuerzo (RL). El defensor razona con un LLM y la automejora viene de la memoria, no de actualizar pesos.
- **Presupuesto:** solo los endpoints gratuitos de [build.nvidia.com](https://build.nvidia.com/models), más modelos pequeños locales si hacen falta.
- **Duración:** un semestre de unas 14 semanas, con una persona dedicando unas 10 a 12 horas por semana.

**Qué cambiaría con otras respuestas:**

| Si la respuesta es… | Cambio en el plan |
| --- | --- |
| El profesor prefiere RL | Se usa directamente el entorno de CybORG CAGE 4 con agentes entrenados; la reflexión LLM pasa a ser una capa opcional sobre un defensor RL. La fase 1 crece y la fase 3 se reduce. |
| Hay presupuesto para API de pago | Más semillas y episodios en la evaluación (fase 4), y un modelo grande también para los atacantes. |
| Sin endpoints gratuitos o con límites muy bajos | Defensor local pequeño (por ejemplo Nemotron 3.5 Bolt E4B) y menos episodios; la caché de respuestas se vuelve obligatoria. |
| El semestre es de 8 a 10 semanas | La fase 5 (atacantes que aprenden y Docker) sale de la v1 y queda como trabajo futuro. |
| El semestre es de 16 semanas o más | Se adelanta la fase 5 y se agrega un mini cyber range en Docker Compose. |

## Simuladores: estado actual y elección

Los tres simuladores siguen disponibles, pero ninguno trae de serie el caso de 2 atacantes con perfiles distintos contra 1 defensor LLM con memoria. La recomendación es construir un **simulador propio y pequeño** (unos 10 hosts, Python puro) con interfaz tipo Gymnasium, tomando el modelo de datos de CyberBattleSim como referencia, y usar CybORG CAGE 4 como **validación externa** en la fase 4 si el tiempo alcanza.

| Simulador | Último cambio en el código | Python | Qué ofrece hoy | Encaje con 2v1 + LLM |
| --- | --- | --- | --- | --- |
| [microsoft/CyberBattleSim](https://github.com/microsoft/CyberBattleSim) | ago 2026 (migración a uv y dependencias); última función nueva en abr 2025 | 3.10 | Grafo de nodos con vulnerabilidades ficticias definidas en Python, entornos Gymnasium, defensor básico probabilístico | Un solo atacante por diseño. Su modelo de nodos y vulnerabilidades es fácil de leer y de imitar. |
| [CybORG CAGE 4](https://github.com/cage-challenge/cage-challenge-4) | abr 2024 (código); oct 2025 (README) | 3.7+ declarado, dependencias antiguas | Red empresarial con varios defensores y varios atacantes, wrappers para agentes, resultados en AAAI 2025 | Ya hay un estudio de defensores LLM sobre CAGE 4 ([Castro et al., 2025](https://arxiv.org/abs/2505.04843)), útil para comparar. Los atacantes son de un solo tipo y la red es mucho mayor que 10 hosts. |
| [ORNL/cyberwheel](https://github.com/ORNL/cyberwheel) | ago 2025 | 3.10 (poetry) | Red y blue entrenando con RL a la vez, red de 10 hosts en YAML, detectores configurables, emulador opcional | Orientado a RL y con muchas dependencias. Sus YAML de red y de detectores sirven de inspiración para el formato del escenario. |

Por qué un simulador propio y no adaptar uno existente:

- **Control de los dos perfiles de atacante.** En un motor propio, cada atacante es un objeto con su propia política; en CyberBattleSim habría que reescribir el bucle para soportar dos.
- **Observaciones en texto.** El defensor LLM necesita alertas y registros legibles. Diseñarlos desde el inicio es más simple que traducir los vectores de observación de un entorno RL.
- **Tamaño manejable.** Unos 10 hosts y episodios de 30 a 50 turnos caben en los límites de los endpoints gratuitos.
- **Riesgo controlado.** Si el motor propio se atrasa más de una semana, el plan B es envolver CyberBattleSim (activo y en Python 3.10) y simular el segundo atacante alternando turnos.

Verificado el 7 de diciembre de 2026 clonando cada repositorio y leyendo su historial.

## Estructura del repositorio

Un paquete de Python (`sandbox2v1`) separa el entorno, los agentes, la memoria y la evaluación, para que cada fase toque una sola carpeta. Los escenarios y experimentos viven en YAML, de modo que cambiar la red o la condición experimental no requiere tocar código.

```
Self-ImprovementAgent/
├── README.md                  # objetivo, cómo instalar, cómo correr un episodio
├── pyproject.toml             # dependencias (uv o pip)
├── .env.example               # NVIDIA_API_KEY=... (el .env real nunca se sube)
├── configs/
│   ├── scenarios/red_10_hosts.yaml     # hosts, subredes, servicios, vulns ficticias
│   ├── agents/                         # perfiles: atacante_sigiloso, atacante_ruidoso, defensor
│   └── experiments/                    # A_sin_memoria, B_memoria_cruda, C_reflexion
├── src/sandbox2v1/
│   ├── env/
│   │   ├── network.py         # Host, Subred, Servicio, VulnFicticia
│   │   ├── engine.py          # turnos, aplica acciones, estado verdadero
│   │   ├── actions.py         # catálogo cerrado de acciones de ataque y defensa
│   │   ├── telemetry.py       # genera alertas y logs con ruido y falsos positivos
│   │   └── observation.py     # vista parcial de cada agente, en texto y en JSON
│   ├── agents/
│   │   ├── base.py            # interfaz Agent.act(observacion) -> accion
│   │   ├── scripted_attackers.py
│   │   ├── llm_defender.py
│   │   └── llm_client.py      # cliente NVIDIA (compatible con OpenAI), reintentos, caché
│   ├── memory/
│   │   ├── schema.py          # modelos Pydantic: Episodio, Reflexion
│   │   ├── store.py           # SQLite + vectores
│   │   ├── reflect.py         # prompt y validación de la reflexión
│   │   └── retrieve.py        # embed + rerank + filtros
│   ├── runner/
│   │   ├── episode.py         # un episodio completo
│   │   └── experiment.py      # condiciones × semillas
│   └── eval/
│       ├── metrics.py
│       └── report.py          # tablas y gráficas
├── prompts/                   # plantillas versionadas del defensor y de la reflexión
├── tests/                     # pytest: motor determinista, métricas, memoria
├── runs/                      # salida JSONL por episodio (fuera de git)
├── notebooks/                 # análisis
└── docs/                      # diseño, bitácora semanal, notas para el profesor
```

Decisiones de esta estructura:

- **El estado verdadero nunca llega al defensor.** `engine.py` lo guarda y `observation.py` decide qué ve cada agente. Así se evitan fugas de información que inflarían los resultados.
- **Acciones de catálogo cerrado.** Ni atacantes ni defensor ejecutan comandos; eligen entre acciones con nombre (por ejemplo `escanear_subred`, `aislar_host`). Esto mantiene el trabajo dentro del sandbox y hace los episodios reproducibles.
- **Todo episodio se guarda en JSONL** con la semilla, el modelo, la versión del prompt y cada turno, para poder rehacer cualquier tabla sin volver a llamar al LLM.

## Fases paso a paso

Son seis fases (0 a 5) y cada una termina con una prueba concreta antes de pasar a la siguiente. Las fases 0 a 4 son la v1; la fase 5 es la extensión si sobra tiempo.

### Fase 0. Preparación (semana 1)

**Qué se construye:** el esqueleto del repositorio, el entorno de Python y la conexión con un modelo de NVIDIA.

1. Crear la estructura de carpetas de la sección anterior, con `pyproject.toml`, `.gitignore` (incluye `.env` y `runs/`) y `.env.example`.
2. Escribir `llm_client.py`: una función `chat(modelo, mensajes)` que use el endpoint compatible con OpenAI de build.nvidia.com, con reintentos, límite de llamadas por minuto y caché en disco por hash del prompt.
3. Confirmar en [build.nvidia.com/models](https://build.nvidia.com/models) que los modelos elegidos siguen con endpoint gratuito y anotar sus límites.
4. Escribir `docs/protocolo.md` con la pregunta de investigación, las tres condiciones y las métricas, y revisarlo con el profesor.

**Decisiones:** Python 3.11, `uv` o `pip`, Pydantic para los esquemas, pytest para pruebas. Fijar la temperatura en 0.2 y registrar siempre el nombre exacto del modelo.

**Terminado cuando:** `python -m sandbox2v1.agents.llm_client` responde con el defensor y con un atacante, y la segunda llamada idéntica sale de la caché.

**Riesgos:** cambios en el catálogo o en los límites de NVIDIA. Mitigación: el cliente acepta cualquier modelo por configuración, y la caché permite repetir análisis sin gastar llamadas.

### Fase 1. Entorno simulado (semanas 2 a 4)

**Qué se construye:** el motor por turnos con 10 hosts, vulnerabilidades ficticias, telemetría con ruido y dos atacantes guionizados.

1. `network.py` y `red_10_hosts.yaml`: 3 subredes (usuarios, servidores, zona crítica), 10 hosts, servicios y unas 8 vulnerabilidades ficticias con nombres inventados (por ejemplo `VULN-WEB-01`), cada una con probabilidad de éxito y nivel de ruido.
2. `actions.py`: catálogo cerrado. Ataque: `escanear`, `explotar_vuln`, `escalar_privilegios`, `moverse_lateral`, `exfiltrar`. Defensa: `investigar_host`, `aislar_host`, `restaurar_host`, `bloquear_conexion`, `parchear_vuln`, `no_hacer_nada`.
3. `telemetry.py`: cada acción de ataque genera alertas con probabilidad según su ruido, y el sistema también genera alertas falsas de fondo.
4. `engine.py`: en cada turno actúan los dos atacantes y luego el defensor; el episodio termina al llegar a 40 turnos, cuando un atacante exfiltra desde la zona crítica o cuando ambos atacantes quedan sin acceso.
5. `scripted_attackers.py`: **atacante sigiloso** (pocas acciones, vulnerabilidades de bajo ruido, avanza lento) y **atacante ruidoso** (escanea todo, explota rápido, genera muchas alertas). Así el defensor enfrenta dos patrones distintos a la vez, que es el núcleo del 2v1.

**Decisiones:** el motor es determinista dada una semilla. Las vulnerabilidades son abstractas (un nombre, una probabilidad y un efecto), sin código de explotación. El defensor ve solo alertas y lo que descubre investigando.

**Terminado cuando:** con un defensor que no hace nada, los atacantes comprometen la zona crítica en la mayoría de las semillas; con un defensor que aísla todo, ganan casi nunca; y la misma semilla produce el mismo episodio. Las tres cosas quedan como pruebas en `tests/`.

**Riesgos:** un entorno demasiado fácil o demasiado difícil deja sin margen para medir mejora. Mitigación: ajustar probabilidades hasta que un defensor por reglas simples gane entre 30 % y 60 % de las veces.

### Fase 2. Línea base (semanas 5 y 6)

**Qué se construye:** el defensor LLM sin memoria y la medición de métricas.

1. `llm_defender.py` y `prompts/defensor_v1.md`: el prompt recibe la descripción de la red, las alertas del turno y el historial corto del episodio, y responde en JSON con `accion`, `objetivo` y `razon`.
2. Validar la respuesta con Pydantic; si el JSON no es válido, un reintento y luego `no_hacer_nada` (y se cuenta como error).
3. `metrics.py`: turnos hasta la primera detección correcta de cada atacante, hosts comprometidos al final, falsos positivos (aislar o restaurar un host limpio), si hubo exfiltración, tokens de entrada y salida por episodio.
4. Correr el defensor por reglas y el defensor LLM sin memoria con 5 semillas.

**Decisiones:** una detección cuenta solo si el defensor actúa sobre un host realmente comprometido. El historial del episodio se resume si pasa de cierto tamaño, para no agotar el contexto.

**Terminado cuando:** existe una tabla con las métricas de las dos líneas base y 5 semillas, reproducible desde los JSONL.

**Riesgos:** el defensor LLM puede ser peor que las reglas. No es un problema: es un resultado y el punto de partida para medir la mejora.

### Fase 3. Bucle de reflexión y memoria (semanas 7 a 9)

**Qué se construye:** la reflexión al final de cada episodio, el almacén de memoria y la recuperación al inicio del siguiente. El diseño detallado está en la sección siguiente.

1. `schema.py` y `store.py`: tablas de episodios y reflexiones en SQLite, con el vector de cada reflexión.
2. `reflect.py` y `prompts/reflexion_v1.md`: tras cada episodio el defensor recibe un resumen del episodio y sus métricas y escribe una reflexión corta en JSON.
3. `retrieve.py`: al inicio de cada episodio, embeber las primeras alertas, recuperar 20 candidatas, reordenar con el reranker y meter las 3 mejores en el prompt.
4. Implementar las tres condiciones como configuraciones: A sin memoria, B memoria cruda (resumen del episodio sin reflexión) y C reflexión.

**Terminado cuando:** una secuencia de 10 episodios en la condición C genera 10 reflexiones válidas, cada episodio registra qué reflexiones recuperó, y una prueba confirma que la condición A no lee la memoria.

**Riesgos:** reflexiones genéricas que no cambian nada. Mitigación: el esquema obliga a nombrar una señal concreta y una acción concreta, y se descartan las reflexiones que no las tienen.

### Fase 4. Evaluación (semanas 10 a 12)

**Qué se construye:** el experimento completo y el informe.

1. Para cada condición (A, B, C), 5 semillas de entorno; cada semilla es una secuencia de 15 episodios en orden, donde la memoria se acumula dentro de la secuencia.
2. Un conjunto de episodios de prueba con semillas nuevas, que nunca generan memoria, para medir si lo aprendido se transfiere.
3. `report.py`: curvas de aprendizaje por episodio, tabla final con media y desviación, y una prueba estadística simple entre condiciones.
4. Ablaciones si el tiempo alcanza: sin reranker, con k = 1 en vez de 3, y con un defensor pequeño (Bolt E4B).

**Terminado cuando:** existe la tabla A contra B contra C con 5 semillas y un borrador de resultados en `docs/`.

**Riesgos:** límites de llamadas del endpoint gratuito. Con 3 condiciones × 5 semillas × 15 episodios × 40 turnos son unas 9 000 llamadas del defensor. Mitigación: correr por las noches, usar la caché, y si hace falta bajar a 3 semillas o 10 episodios.

### Fase 4b. Segunda vuelta de la reflexión (diciembre de 2026)

**Por qué existe.** La fase 4 cerró con un resultado claro y negativo: ni B ni C aprenden dentro de la secuencia (pendiente de C en detección −0,015 turnos por episodio, p = 1,00), y C se dispara mucho más sin detectar antes (falsos positivos 8,33 en A contra 15,70 en C, p = 0,031). La prueba del techo descartó la explicación cómoda: con una lección escrita a mano y sembrada en memoria, el mismo defensor baja a 3,83 turnos de detección, a 1,8 del piso del entorno. El defensor sabe aplicar una buena lección. El cuello de botella es la lección.

El diagnóstico, con los números en `docs/resultados.md`:

- 32 de las 60 lecciones tenían forma «si … entonces» y su antecedente era **un solo tipo de alerta**. Como en 59 de 60 episodios aparecen los seis tipos, el antecedente era siempre verdadero: la regla no seleccionaba nada.
- 31 de esas 32 ordenaban aislar, y el defensor obedecía: de 201 turnos en la prueba del techo, 110 fueron contra el mismo host.
- La lección del oráculo, óptima sobre el sigiloso, subió la detección del ruidoso de 6,0 a 21,3 turnos y los hosts comprometidos de 1,5 a 4,5. Una lección sin alcance no es parcial: es una venda.

**Qué se construye.** Cuatro cambios, de los cuales tres se construyeron y uno lo descartó la medición.

1. **La lección deja de ser prosa y pasa a ser un patrón evaluable** (`memory/patron.py`, `memory/schema_v2.py`). Una cadena de 1 a 3 alertas con tipo, subred, ventana de turnos y si caen en el mismo host. Nunca el nombre de un host: condicionar sobre `pc-03` es memorizar la semilla. El filtro de entrada ya no es de forma sino de **discriminación**: el patrón se mide contra las alertas del propio episodio y tiene que acertar al menos una vez, acertar más que fallar, y acertar al menos el doble de lo que acertaría dispararse en cualquier host con alguna alerta. Medido sobre los 60 episodios reales de C: así cae el 79 % de los patrones de un solo tipo, y 58 de los 60 episodios siguen admitiendo algún patrón del lenguaje que pasa la vara.
2. **Lo que se recupera es la señal, no la orden** (`Leccion.como_bloque`). `accion_sugerida` se guarda para poder analizarla y no entra en el prompt del episodio siguiente. `no_deja_de_vigilar` es obligatorio, no puede ser «nada», y sí entra: la lección lleva su propio límite dentro.
3. **El crédito pasa a cuatro ejes** (`memory/store_v2.py`): detección del sigiloso, detección del ruidoso, hosts comprometidos y falsos positivos, cada uno comparado contra el episodio 0 de la propia semilla, que es la única foto de esa semilla sin memoria dentro. Se archiva la lección que empeora **cualquier** eje de forma repetida, aunque brille en otro. Un solo eje le habría dado la nota máxima a la lección del oráculo.
4. ~~Reescribir la consulta de recuperación para que incluya lo que varía.~~ **Descartado por medición, el 12-dic-2026.** La reescritura empeoraba el problema (parecido léxico medio entre consultas de 0,47 a 0,84: la andamiada repetida se come el vector), y sobre todo es inerte en la rejilla nueva: en el episodio 1 hay exactamente 1 lección en memoria, así que la recuperación ordena un solo elemento y la consulta da igual. Queda anotado para cuando una secuencia vuelva a ser larga; entonces hay que medirlo con embeddings de verdad, no con un proxy léxico.

**La rejilla cambia: 2 episodios × 12 a 15 semillas, en vez de 10 × 6.** Todo el efecto de la memoria está en el salto del episodio 0 al 1; los ocho siguientes son presupuesto sin señal (curva de C: 9,0 → 13,2 15,7 14,8 11,0 12,8 19,3 10,7 10,3 12,0). Y el n de la prueba emparejada son las semillas, no los episodios: con 6 semillas el p mínimo es 0,031 y un solo empate lo sube a 0,0625. Coste estimado ~0,8 M de tokens, porque el episodio 0 de C es idéntico al de A y la caché por hash lo sirve entero.

**Regla que hay que fijar antes de correr:** si la lección del episodio 0 se rechaza al medirla, esa semilla llega al episodio 1 con la memoria vacía y C degenera en A. La métrica principal se reporta **sobre todas las semillas**, con la memoria vacía incluida, y aparte el subconjunto que sí produjo lección. Quedarse solo con el subconjunto sería escoger las semillas cuyo episodio 0 admitió un buen patrón, que pueden ser justo las fáciles.

**Terminado cuando:** existe la tabla A contra C-v2 con 12 o más semillas, con la tasa de rechazo de lecciones al lado, y `docs/resultados.md` dice si el patrón evaluable separa o no.

**Resultado, 15-dic-2026: corrida y cerrada.** 12 semillas × 2 episodios, 24 episodios, 253 k tokens de API de verdad. **No separa.** C2 contra A, emparejado por semilla: detección 9,29 contra 7,92 (p = 0,500), falsos positivos 6,50 contra 7,00 (p = 1,000), hosts 1,50 contra 1,25 (p = 0,500). Dentro de C2, episodio 0 contra episodio 1: 7,92 → 10,67 (p = 0,500). Esta vez la rejilla sí podía detectar un efecto: el p mínimo es 0,0005. Tasa de rechazo de lecciones: 4 válidas de 24 episodios (83 %), 4 de 44 llamadas (91 %), 2 de los 12 episodios 0 (83 %). El riesgo principal de esta fase es exactamente lo que pasó: 10 de las 12 semillas llegaron al episodio 1 con la memoria vacía, su prompt salió idéntico al del episodio 0 y la caché por hash les devolvió la traza entera — el episodio 0 de C2 **es** A byte a byte en las 12 semillas, y una prueba lo fija columna a columna desde el CSV. El hallazgo que deja: existe un patrón que pasa la vara en el 93-97 % de los episodios (`docs/sonda_vara.py`) y el modelo da con uno el 9 % de las veces. El cuello de botella no es el defensor ni el filtro: es **escribir** la lección. Detalle en `docs/resultados.md`, sección 10.

**Riesgo principal:** que el modelo no encuentre ningún patrón que pase la vara y la tasa de rechazo se coma el experimento. Se lee en `motivo` de la línea `leccion` del JSONL sin gastar una llamada extra, porque la medición del patrón rechazado se guarda igual.

### Fase 5. Extensión (semanas 13 y 14, opcional)

**Qué se construye:** atacantes que también aprenden y, solo si sobra tiempo, el primer paso hacia Docker.

1. Cambiar un atacante guionizado por un atacante LLM (minimax-m3.1-flash o nemotron-3.5-lightning-30b-a3b) que elige del mismo catálogo cerrado.
2. Darle a ese atacante su propia reflexión, para estudiar la carrera entre atacante y defensor.
3. ~~Escribir `docs/fase2_docker.md` con el diseño del mini cyber range en Docker Compose, sin construirlo todavía.~~ **Hecho el 14-dic-2026**, y el documento recomienda no construirlo: la pregunta ya está contestada en el simulador, el recolector de logs movería el cuello de botella al sitio equivocado (un mal resultado no se podría atribuir) y un episodio en contenedores no sería comparable con los 226 ya medidos. La pregunta que sí justificaría un range —cuánta precisión de clasificación hace falta para que una lección abstracta siga sirviendo— sale más barata metiéndole ruido controlado a `observation.py`.

**Terminado cuando:** hay al menos una secuencia de episodios con atacante LLM y una comparación cualitativa contra el atacante guionizado.

**Riesgos:** atacantes que aprenden vuelven inestable la medición. Por eso esta fase va después de tener resultados con atacantes fijos.

## Bucle de reflexión y esquema de memoria

El defensor no cambia sus pesos: mejora porque, al empezar cada episodio, lee las 3 lecciones pasadas más parecidas a lo que está viendo, y al terminarlo escribe una lección nueva con la verdad del episodio ya revelada. Es el patrón de [Reflexion (Shinn et al., 2023)](https://arxiv.org/abs/2303.11366) aplicado a defensa de red.

### El bucle, paso a paso

1. **Recuperar al inicio.** La consulta es la descripción del escenario más las alertas de los primeros 3 turnos. Se embebe con nemotron-3.5-embed-8b, se traen 20 candidatas por similitud coseno y nemotron-3.5-rerank-8b las reordena.
2. **Inyectar.** Las 3 mejores entran al prompt del defensor en una sección `Lecciones de episodios anteriores`, con un límite de unos 600 tokens. Se vuelve a recuperar en el turno 10 con las alertas acumuladas, por si el patrón cambió.
3. **Jugar el episodio.** Todo se registra en el JSONL del episodio, incluidos los ids de las reflexiones recuperadas.
4. **Revelar la verdad.** Al terminar, el sistema arma un resumen con la línea de tiempo de alertas, las acciones del defensor, qué hosts estaban realmente comprometidos y por qué atacante, y las métricas. Esta es la señal de retroalimentación que el defensor no tenía durante el juego.
5. **Reflexionar.** El defensor recibe ese resumen y escribe una reflexión en JSON con el esquema de abajo.
6. **Validar.** Se rechaza la reflexión si no cita al menos un tipo de alerta real del episodio y una acción del catálogo, o si pasa de 120 palabras. Un reintento y, si vuelve a fallar, no se guarda.
7. **Guardar o fusionar.** Si una reflexión existente tiene similitud mayor a 0.92, se fusionan (se suma la evidencia) en vez de duplicar.
8. **Actualizar utilidad.** Cada reflexión recuperada recibe crédito si el episodio salió mejor que el promedio móvil de los últimos 5. Las que se recuperaron 5 veces o más con utilidad menor a 0.3 se archivan.

### Reflexión que escribe el defensor

```json
{
  "perfil_atacante_estimado": "sigiloso",
  "senales_clave": ["ALERTA_LOGIN_FALLIDO en srv-db", "conexion_saliente_rara desde pc-03"],
  "error_principal": "Aislé pc-01 por un falso positivo y dejé avanzar al atacante sigiloso en srv-db",
  "leccion": "Si hay logins fallidos en srv-db y tráfico saliente raro desde la subred de usuarios, investigar srv-db antes de aislar hosts de usuarios",
  "accion_recomendada": "investigar_host",
  "confianza": 0.7
}
```

La `leccion` en forma de regla si-entonces es lo que se embebe junto con las `senales_clave`; así la búsqueda compara situaciones, no redacción.

### Esquema de memoria (SQLite)

```sql
CREATE TABLE episodios (
  id TEXT PRIMARY KEY, condicion TEXT, semilla INT, indice_en_secuencia INT,
  modelo_defensor TEXT, version_prompt TEXT,
  turnos INT, hosts_comprometidos INT, falsos_positivos INT,
  exfiltracion BOOL, turno_deteccion_sigiloso INT, turno_deteccion_ruidoso INT,
  tokens_entrada INT, tokens_salida INT,
  resumen TEXT, ruta_jsonl TEXT, creado TIMESTAMP
);

CREATE TABLE reflexiones (
  id TEXT PRIMARY KEY, episodio_id TEXT REFERENCES episodios(id),
  condicion TEXT, semilla INT,         -- la memoria nunca cruza semillas ni condiciones
  perfil_atacante TEXT, senales_clave JSON, error_principal TEXT,
  leccion TEXT, accion_recomendada TEXT, confianza REAL,
  embedding BLOB,                      -- vector de nemotron-3.5-embed-8b
  veces_recuperada INT DEFAULT 0, veces_util INT DEFAULT 0,
  evidencia INT DEFAULT 1, archivada BOOL DEFAULT 0, creado TIMESTAMP
);

CREATE TABLE recuperaciones (
  episodio_id TEXT, reflexion_id TEXT, turno INT,
  puntaje_similitud REAL, puntaje_rerank REAL, posicion INT
);
```

### Cómo se diferencian las tres condiciones

| Condición | Qué se guarda | Qué se recupera | Qué aísla |
| --- | --- | --- | --- |
| A. Sin memoria | Nada | Nada | Rendimiento base del modelo |
| B. Memoria cruda | El `resumen` del episodio, sin reflexión | Los 3 resúmenes más parecidos | El efecto de solo recordar |
| C. Reflexión | La reflexión validada | Las 3 reflexiones más útiles | El efecto de reflexionar |

Si C supera a B, la mejora viene de la reflexión y no solo de tener más contexto. Los vectores caben en SQLite porque son pocos (unos 15 por secuencia); si algún día crecen, se cambia `store.py` por una base vectorial sin tocar el resto.

```mermaid
flowchart TD
    M[("Memoria de reflexiones<br/>SQLite + vectores")]
    R["1. Recuperar al inicio<br/>escenario + alertas de los turnos 1-3<br/>embed → 20 candidatas → rerank"]
    I["2. Inyectar las 3 mejores en el prompt<br/>(~600 tokens; se repite en el turno 10)"]
    J["3. Jugar el episodio<br/>2 atacantes vs 1 defensor, log JSONL"]
    V["4. Revelar la verdad<br/>línea de tiempo, hosts comprometidos, métricas"]
    F["5. Reflexionar<br/>el defensor escribe una lección en JSON"]
    VA["6. Validar, guardar o fusionar<br/>(similitud > 0.92) y actualizar utilidad"]
    M --> R --> I --> J --> V --> F --> VA --> M
```

La memoria es lo único que pasa de un episodio al siguiente; el paso 5 es el que distingue la condición C de la B.

## Evaluación y calendario

La hipótesis es que la condición C (reflexión) detecta antes y compromete menos hosts que A y B, sin aumentar los falsos positivos, y que la ventaja crece a lo largo de los 15 episodios de cada secuencia.

| Métrica | Definición | Mejor es |
| --- | --- | --- |
| Tiempo hasta detección | Turno de la primera acción correcta sobre un host comprometido, por cada atacante | Menor |
| Hosts comprometidos | Hosts bajo control de algún atacante al final del episodio | Menor |
| Exfiltración | Si algún atacante llegó a exfiltrar desde la zona crítica | No |
| Falsos positivos | Aislar o restaurar hosts limpios | Menor |
| Costo | Tokens de entrada y salida por episodio, incluida la reflexión | Menor |
| Pendiente de aprendizaje | Pendiente de la métrica principal contra el número de episodio | Más negativa |

Cada condición corre con 5 semillas; se reporta media y desviación estándar, y la comparación entre condiciones usa una prueba no paramétrica (Mann-Whitney o Wilcoxon pareado por semilla). Con 5 semillas el poder estadístico es bajo, así que los resultados se presentan como evidencia preliminar.

```mermaid
gantt
    title Calendario de 14 semanas · 6 fases
    dateFormat  X
    axisFormat  S%s
    section v1
    Fase 0 Preparación                 :f0, 1, 2
    Fase 1 Entorno simulado            :f1, 2, 5
    Fase 2 Línea base                  :f2, 5, 7
    Fase 3 Reflexión y memoria         :f3, 7, 10
    Fase 4 Evaluación                  :f4, 10, 13
    section Opcional
    Fase 5 Extensión                   :f5, 13, 15
```

| Fase | Semanas |
| --- | --- |
| 0. Preparación | 1 |
| 1. Entorno simulado | 2 a 4 |
| 2. Línea base | 5 y 6 |
| 3. Bucle de reflexión y memoria | 7 a 9 |
| 4. Evaluación | 10 a 12 |
| 5. Extensión (opcional) | 13 y 14 |

Si el semestre es más corto, la fase 5 se cae primero y luego las ablaciones de la fase 4.

## Riesgos globales, ética y próximos pasos

El riesgo mayor es que el entorno no deje margen para medir mejora; por eso la fase 1 no termina hasta calibrar la dificultad.

| Riesgo | Efecto | Mitigación |
| --- | --- | --- |
| Entorno mal calibrado | Todas las condiciones empatan | Calibrar con defensor por reglas entre 30 % y 60 % de victorias |
| Límites del endpoint gratuito | No se completan las semillas | Caché, corridas nocturnas, bajar a 3 semillas, defensor pequeño |
| Cambios en el catálogo de NVIDIA | Un modelo deja de estar disponible | Modelo como parámetro; registrar siempre la versión exacta |
| Fuga de información al defensor | Resultados inflados | Estado verdadero separado de la observación, con pruebas |
| Memoria entre semillas | Resultados inflados | Memoria con clave por condición y semilla; semillas de prueba de solo lectura |
| Reflexiones genéricas | C no supera a B | Esquema obligatorio, validación y archivo por baja utilidad |
| Variabilidad del LLM | Ruido entre corridas | Temperatura baja, 5 semillas, reportar desviación |

**Ética y alcance.** Las vulnerabilidades son nombres y probabilidades, no código. Los agentes solo eligen acciones de un catálogo cerrado dentro del simulador, no ejecutan comandos ni tocan redes reales. Las claves de API viven en `.env` y nunca se suben al repositorio.

**Próximos pasos:**

- [ ] Confirmar con el profesor el enfoque (LLM o RL), el presupuesto y la duración del semestre
- [ ] Revisar `docs/protocolo.md` con el profesor antes de la fase 1
- [ ] Empezar la fase 0 en el repositorio

## Fuentes

- [microsoft/CyberBattleSim](https://github.com/microsoft/CyberBattleSim)
- [cage-challenge/cage-challenge-4](https://github.com/cage-challenge/cage-challenge-4)
- [ORNL/cyberwheel](https://github.com/ORNL/cyberwheel)
- [Castro et al., 2025. Large Language Models are Autonomous Cyber Defenders](https://arxiv.org/abs/2505.04843)
- [Shinn et al., 2023. Reflexion](https://arxiv.org/abs/2303.11366)
- [Catálogo de modelos de NVIDIA](https://build.nvidia.com/models)
