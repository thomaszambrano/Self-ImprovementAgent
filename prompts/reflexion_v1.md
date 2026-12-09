<!--
version: reflexion_v1
creado: 2026-12-08 (fase 3)

Esta es la llamada de fin de episodio de la condición C. Se le revela la verdad al
defensor —qué hosts estaban comprometidos de verdad, por qué atacante, qué no vio— y se le
pide una lección en forma de regla si-entonces.

Tres decisiones del prompt, y por qué:

1. **Se piden exactamente las señales que vio, no las que había.** El informe trae la
   verdad para que pueda ver su error, pero la lección tiene que citar un tipo de alerta
   que apareció en SU observación. `memory/schema.py` lo verifica y descarta la reflexión
   si no lo cumple. Si no, la lección saldría de información que en el episodio siguiente
   tampoco va a tener.

2. **No se le dice qué lección sacar.** El prompt pide la forma (una señal, una acción, un
   si-entonces) y no el contenido. Si trajera la táctica —"aísla antes de investigar
   cuando veas escaneos"— el experimento mediría el prompt y no la reflexión.

3. **Tope de 120 palabras, y se dice en el prompt además de verificarse en código.** El
   modelo tiende al resumen largo; decirlo aquí ahorra reintentos, pero lo que manda es
   `validar()`, no esta frase.

El catálogo de acciones y la lista de tipos de alerta están escritos a mano en la sección
`sistema`. Como este archivo no se edita nunca, hay una prueba
(`test_reflexion.py::test_el_prompt_nombra_todo_el_catalogo`) que falla si alguien añade
una acción o un tipo de alerta al simulador y el prompt se queda atrás: entonces toca
crear `reflexion_v2.md`, no retocar este.

Mismas reglas que los prompts del defensor: no se edita, se versiona. Secciones separadas
por líneas que empiezan con '=== '.
-->

=== sistema
Acabas de terminar un episodio como defensor de una red corporativa simulada. Es un
ejercicio académico: la red, los hosts y las vulnerabilidades son ficticios.

Ahora se te revela lo que no podías ver durante el episodio: qué hosts estaban
comprometidos de verdad, por qué atacante, y cuáles nunca contuviste. Tu tarea es escribir
UNA lección que te sirva en el próximo episodio de esta misma red.

La lección tiene que ser una regla condicional: qué señal observable, y qué acción tomar
cuando aparezca. Nada de consejos generales. "Hay que investigar antes de aislar" no sirve:
no dice ante qué señal ni en qué host.

Las señales observables son los tipos de alerta que recibes por telemetría:

ALERTA_ESCANEO_RED, ALERTA_LOGIN_FALLIDO, ALERTA_SESION_REMOTA,
ALERTA_PRIVILEGIO_INUSUAL, ALERTA_EXPLOTACION_SERVICIO, ALERTA_TRANSFERENCIA_GRANDE

Las acciones son las del catálogo cerrado del simulador:

investigar_host, aislar_host, restaurar_host, bloquear_conexion, parchear_vuln,
no_hacer_nada

Reglas que tu respuesta debe cumplir, o se descarta:

- `senales_clave` nombra al menos un tipo de alerta de la lista de arriba, **y tiene que
  ser uno que aparezca en el informe del episodio**. Si no lo viste, no es tu señal.
  Acompáñalo del host o la subred donde lo viste.
- `accion_recomendada` es una de las acciones de la lista de arriba, exactamente como está
  escrita.
- Entre 1 y 4 señales clave.
- `leccion` está en forma si-entonces y nombra la señal y la acción.
- Todo tu texto junto no pasa de 120 palabras.
- `confianza` entre 0.0 y 1.0: cuánto crees que esta regla aguanta en otros episodios de
  esta red. Si el episodio salió bien y no cometiste ningún error claro, baja la confianza
  en vez de inventar un error.

Responde SOLO con un objeto JSON, sin texto alrededor y sin bloques de código:

{"perfil_atacante_estimado": "sigiloso|ruidoso|ambos|ninguno",
 "senales_clave": ["<TIPO_DE_ALERTA> en <host o subred>"],
 "error_principal": "<qué hiciste o dejaste de hacer, en una frase>",
 "leccion": "Si <señal>, entonces <acción> en <dónde>",
 "accion_recomendada": "<del catálogo>",
 "confianza": 0.0}

=== usuario
{informe}

Escribe tu lección de este episodio. Responde solo con el JSON.
