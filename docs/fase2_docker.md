# Diseño del mini cyber range en Docker Compose

**Estado: diseño, no implementación.** `PLAN.md`, fase 5, paso 3: *"Escribir
`docs/fase2_docker.md` con el diseño del mini cyber range en Docker Compose, sin construirlo
todavía."* Este documento existe para que la decisión de construirlo —o de no construirlo— se
tome leyendo algo concreto. No hay en el repositorio ningún `Dockerfile`, ningún
`docker-compose.yml` ni nada que levante un contenedor, y no lo habrá hasta que alguien lo
pida explícitamente.

El alcance del proyecto no cambia por estar en contenedores. Sigue en pie lo de `CLAUDE.md`:
vulnerabilidades ficticias, acciones de un catálogo cerrado, nada de exploits, payloads ni
comandos reales. Lo que sigue describe un entorno donde la **telemetría** es real —líneas de
log que hay que interpretar— y donde el **ataque sigue siendo simulado**. Esa distinción es la
que hace que el diseño sea defendible, y está explicada en la sección 3.

## 1. El aislamiento, antes que nada

Esto va primero porque es la parte que no se negocia y porque es la que hay que revisar si
algún día alguien escribe el `compose`.

- **Red interna sin salida.** Una sola red de Docker declarada `internal: true`. Eso le quita
  el gateway: los contenedores se ven entre sí y no alcanzan internet ni la red del portátil.
  No es una regla de cortafuegos que se pueda olvidar, es la ausencia de una ruta.
- **Ningún puerto publicado.** Nada de `ports:`. Si alguien necesita mirar dentro, entra con
  `docker exec`. Un `ports: 8080:80` convierte el range en un servicio expuesto en la LAN de
  quien lo corra.
- **Nada construido desde internet en caliente.** Las imágenes se fijan por digest y se
  descargan antes de levantar el range, no durante. Un `apt-get install` dentro de un
  contenedor del range es una salida a internet por la puerta de atrás.
- **Sin credenciales reales en ninguna parte.** Las cuentas son `usuario_ficticio_01` y
  compañía, generadas por el propio range. `NVIDIA_API_KEY` **no entra en ningún
  contenedor**: el defensor LLM y la reflexión corren fuera, en el proceso de Python que ya
  existe, y lo único que cruza la frontera son observaciones y acciones (sección 4).
- **Sin CVE con exploit funcional.** Las imágenes son servicios corrientes y actuales. Las
  vulnerabilidades siguen siendo las ficticias de `configs/scenarios/red_10_hosts.yaml`:
  `VULN-WEB-01` no es nada, es una entrada de un YAML con una probabilidad y un efecto.
- **Sin persistencia entre corridas.** `docker compose down -v` entre episodios. Un volumen que
  sobrevive es estado que se filtra de una semilla a otra, que es justo lo que `CLAUDE.md`
  prohíbe.

Si alguien pide construir esto, lo primero que hay que enseñarle es esta lista y confirmar que
la acepta. Un range sin estas seis cosas no es este proyecto.

## 2. Qué pregunta contesta que el simulador no conteste

Conviene ser honesto: el simulador ya contesta la pregunta de investigación. Si la reflexión
mejora la defensa o no, eso se mide en `runs/` y no hace falta un contenedor para nada. Lo que
el simulador **no** puede contestar es esto:

> Una lección escrita sobre alertas abstractas y limpias, ¿sobrevive al contacto con
> telemetría real?

En el simulador, `observation.py` le entrega al defensor una alerta ya clasificada:
`{"tipo": "ALERTA_SESION_REMOTA", "host": "pc-03", "subred": "usuarios", "severidad": "baja"}`.
Eso es un regalo enorme. En un range real, lo que hay es una línea de `sshd` en un log, entre
otras doscientas, y alguien tiene que decidir que eso es una sesión remota. El patrón de la
fase 4b —`memory/patron.py`, eslabones de tipos de alerta con subred y ventana de turnos—
presupone esa clasificación. Si el paso de log a tipo de alerta mete ruido, un patrón de tres
eslabones encadenados puede desmoronarse aunque fuera correcto.

Esa es la única pregunta que justifica el gasto. Cualquier otra —si el defensor mejora, si C
le gana a B, si la vara filtra bien— sale más barata y más limpia en el simulador.

## 3. Lo que se vuelve real y lo que no

La línea está aquí, y es lo que hay que poder defender ante cualquiera que lea el repositorio:

| Pieza | En el range |
| --- | --- |
| Hosts | Contenedores de verdad, con un servicio corriente escuchando |
| Red y alcance entre subredes | Redes de Docker de verdad, con el alcance del escenario |
| Telemetría | **Real**: logs de los servicios, recogidos y enviados al defensor |
| Acciones del defensor | Reales sobre los contenedores, vía un plano de control (sección 4) |
| Vulnerabilidades | **Ficticias**: siguen siendo el YAML, con su probabilidad y su efecto |
| Ataque | **Simulado**: el atacante declara su acción y un árbitro decide si funcionó |

El atacante no explota nada. Sigue eligiendo de su catálogo cerrado —`escanear`,
`explotar_vuln`, `escalar_privilegios`, `moverse_lateral`, `exfiltrar`, `esperar`— y le pide al
árbitro que resuelva la tirada con la probabilidad del YAML. Si sale que la explotación
funciona, el árbitro **marca** el contenedor como comprometido en su propio estado y hace que
el servicio emita las líneas de log que ese éxito produciría. El atacante nunca envía un
payload, nunca abre una shell, nunca toca el servicio por una vía que no sea la de generar
ruido observable.

Esto es lo que hace que el range valga para la pregunta de la sección 2: el ruido es real y hay
que interpretarlo, pero nadie escribió un exploit. La contrapartida es que el range **no** dice
nada sobre si una vulnerabilidad de verdad es explotable, y eso está bien: esa no es la
pregunta del proyecto y nunca lo fue.

## 4. Las tres piezas que habría que escribir

Reutilizable casi entero: `memory/` (el bucle de reflexión, el patrón, la vara, el crédito),
`agents/llm_defender.py`, `agents/llm_client.py`, los prompts y `eval/`. Nada de eso sabe que
debajo hay un simulador y le da igual. Lo que habría que escribir son tres cosas.

**El árbitro.** Hereda lo que hoy es el motor: el estado verdadero, las tiradas contra el YAML,
quién está comprometido y por quién. Corre fuera de los contenedores. Es también quien tiene la
verdad para la revelación del final del episodio, igual que ahora, y por lo tanto es la pieza
cuyo aislamiento del defensor hay que cuidar: **el estado verdadero nunca llega al defensor**,
que es la regla de `CLAUDE.md` que más fácil sería romper por accidente aquí.

**El recolector.** Lee los logs de los contenedores y los traduce a las seis alertas del
catálogo (`ALERTA_ESCANEO_RED`, `ALERTA_EXPLOTACION_SERVICIO`, `ALERTA_LOGIN_FALLIDO`,
`ALERTA_PRIVILEGIO_INUSUAL`, `ALERTA_SESION_REMOTA`, `ALERTA_TRANSFERENCIA_GRANDE`). Es la
pieza nueva de verdad, la que no existe hoy ni en forma parecida, y es exactamente donde vive
la pregunta de la sección 2: su tasa de error **es** el experimento. Tiene que poder medirse por
separado, contra las acciones que el árbitro sabe que ocurrieron, antes de que un solo episodio
cuente para nada.

**El plano de control.** Traduce las seis acciones del defensor a operaciones sobre los
contenedores: `aislar_host` desconecta el contenedor de su red, `bloquear_conexion` corta un
par, `restaurar_host` lo recrea desde la imagen, `investigar_host` devuelve un volcado de sus
logs recientes, `parchear_vuln` marca la vulnerabilidad como cerrada en el estado del árbitro.
Es una API pequeña y cerrada, con el catálogo por lista blanca. **El defensor nunca recibe una
shell ni ejecuta un comando**: pide una de seis acciones y el plano de control decide cómo se
cumple. Esa indirección no es burocracia, es la garantía de que un modelo no pueda hacer en el
range nada que el catálogo no contemple.

## 5. La versión mínima, si se hiciera

No diez hosts. Tres contenedores: uno en `usuarios`, uno en `servidores`, uno en `critica`, con
el alcance del escenario (de `usuarios` no se llega a `critica` sin pivotar). Dos tipos de
alerta, no seis: `ALERTA_LOGIN_FALLIDO` y `ALERTA_SESION_REMOTA`, que son los que un `sshd`
produce sin que haya que inventar nada. Un solo atacante, el sigiloso. Un episodio, sin memoria.

El criterio de éxito de esa versión mínima no es que el defensor gane: es que **el recolector
acierte**. Si sobre un episodio con verdad conocida la clasificación de log a alerta no tiene
una precisión alta, el range no está midiendo defensa, está midiendo el recolector, y hay que
arreglarlo antes de seguir. Esa comprobación es barata y no gasta API: es la misma clase de
sondeo que `docs/sonda_vara.py` y `docs/prevuelo_c2.py`.

## 6. Recomendación

**No construirlo todavía, y probablemente no construirlo en este proyecto.** Tres razones, en
orden de peso:

1. La pregunta de investigación no lo necesita. Está contestada en el simulador, con 226
   episodios en `docs/datos/episodios.csv`, y lo que falta por decidir de la fase 4b —si el
   patrón medible hace que la memoria sirva— se decide con la rejilla de C2, que corre en el
   simulador y cuesta ~0,86 M de tokens.
2. Mueve el cuello de botella al sitio equivocado. Con el recolector en medio, un resultado
   malo no se podría atribuir: ¿falló la lección, o falló la clasificación del log? El estudio
   perdería su control más valioso, que es saber exactamente qué vio el defensor.
3. Rompe la comparabilidad. `correr-experimento-2v1` lo dice: no se cambian atacantes, red ni
   métricas entre condiciones que se van a comparar. Un episodio en contenedores no es
   comparable con los 226 que ya están medidos, así que o se vuelve a correr todo o es una
   línea aparte.

El escenario en que sí tendría sentido es otro proyecto, con otra pregunta: *¿cuánta precisión
de clasificación hace falta para que una lección abstracta siga sirviendo?* Esa pregunta es
buena, es defendible, y para contestarla ni siquiera hace falta Docker al principio: se puede
empezar metiéndole ruido controlado a `observation.py` en el simulador —voltear un porcentaje
de los tipos de alerta, perder un porcentaje de las alertas— y ver a partir de qué tasa de error
el patrón de la fase 4b deja de discriminar. Eso cuesta cero contenedores y cero tokens nuevos
sobre los episodios que ya están en `runs/`, y daría la curva que diría si el range vale la pena.

Si alguien decide construirlo igualmente, el orden es: la lista de la sección 1 confirmada por
escrito, el recolector medido por separado, la versión mínima de tres contenedores, y solo
entonces los diez hosts.
