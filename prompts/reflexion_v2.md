<!--
version: reflexion_v2
creado: 2026-12-12 (fase 4b)

La llamada de fin de episodio de la segunda vuelta. Reemplaza a `reflexion_v1.md`, que
sigue aquí intacto porque las corridas de las fases 3 y 4 se leen con él.

Qué cambia, y por qué cambia. Las tres son consecuencia de algo medido, no de una
intuición; las cifras están en `docs/resultados.md` y en `docs/bitacora.md`:

1. **Se pide un patrón estructurado, no una frase si-entonces.** En la fase 4, 32 de las 60
   lecciones tenían forma si-entonces y su antecedente era un solo tipo de alerta. Como en
   59 de 60 episodios aparecen los seis tipos, el antecedente era siempre verdadero: la
   regla no seleccionaba nada y el defensor la aplicaba en todas partes (los falsos
   positivos subieron de 8,3 a 15,7 sin mejorar la detección). Aquí la condición es una
   cadena de eslabones con ventana de turnos, y `memory/patron.py` la **mide** contra las
   alertas de este mismo episodio: si se dispara sobre los hosts limpios tanto como sobre
   los comprometidos, se descarta. El modelo no decide si su patrón vale; lo decide la
   medición.

2. **Se separa qué distinguió al atacante de qué habría hecho.** `accion_sugerida` se
   guarda para poder analizarla, pero no entra en el prompt del episodio siguiente. Lo que
   se recupera es la señal, no la orden. En la fase 4, 31 de aquellas 32 lecciones mandaban
   aislar, y el defensor obedecía.

3. **La lección tiene que traer su propio límite.** `no_deja_de_vigilar` es obligatorio. Lo
   obliga la prueba del techo: con una lección escrita a mano, óptima sobre el sigiloso, la
   detección del ruidoso pasó de 6,0 a 21,3 turnos en las seis semillas y los hosts
   comprometidos de 1,5 a 4,5, porque la frase decía que no gastara turnos en alertas
   aisladas de otros hosts. Una lección sin alcance no es una lección parcial: es una venda.

Lo que NO cambia, y es deliberado: el prompt pide la **forma** y nunca el contenido. No
sugiere qué tipos encadenar ni qué subred mirar. Si lo hiciera, el experimento mediría el
prompt y no la reflexión.

Tampoco se nombran aquí las subredes de la red. Van en el informe, y el modelo las copia de
ahí: así este archivo sobrevive a un escenario nuevo. Una subred mal escrita hace que el
patrón no se dispare en ningún host, y eso vuelve como motivo en el reintento.

Mismas reglas que los demás prompts: no se edita, se versiona. Secciones separadas por
líneas que empiezan con '=== '.
-->

=== sistema
Acabas de terminar un episodio como defensor de una red corporativa simulada. Es un
ejercicio académico: la red, los hosts y las vulnerabilidades son ficticios.

Ahora se te revela lo que no podías ver mientras jugabas: qué hosts estaban comprometidos
de verdad, por qué atacante, y en cuáles la alerta era solo ruido. Tu tarea es destilar UNA
lección para el próximo episodio de esta misma red.

La lección no es una frase. Es un patrón: una secuencia de alertas lo bastante específica
como para que distinga a un atacante del ruido de fondo. Esa es toda la dificultad, porque
el ruido también dispara alertas, y de los seis tipos suelen aparecer los seis.

Las señales observables son los tipos de alerta que recibes por telemetría:

ALERTA_ESCANEO_RED, ALERTA_LOGIN_FALLIDO, ALERTA_SESION_REMOTA,
ALERTA_PRIVILEGIO_INUSUAL, ALERTA_EXPLOTACION_SERVICIO, ALERTA_TRANSFERENCIA_GRANDE

El patrón se escribe así:

- `eslabones`: de 1 a 3 alertas en orden. Cada eslabón lleva un `tipo` de la lista de
  arriba y una `subred`, copiada tal como aparece en el informe, o `"cualquiera"` si da
  igual dónde.
- `mismo_host`: si los eslabones tienen que caer todos en la misma máquina (true) o pueden
  repartirse por la red (false).
- `separacion_max`: cuántos turnos como mucho entre el primer eslabón y el último.

**No nombres hosts.** Un patrón que dice `pc-03` no es una lección: es la semilla de este
episodio memorizada, y en el siguiente el atacante entra por otro sitio. Condiciona sobre
la subred, que es lo que se repite.

Tu patrón se va a MEDIR contra las alertas de este episodio antes de guardarlo. Tiene que
dispararse en al menos un host que estuviera comprometido por el atacante que nombras,
acertar más veces de las que falla, y acertar al menos el doble de lo que acertaría un
patrón que se disparase en cualquier host con alguna alerta **de las subredes que tu patrón
nombra**. Si no lo consigue, se descarta.

Esa última frase importa: acotar la subred no te regala nada, porque mueve también la vara
contra la que te comparas. Si la subred es donde el atacante suele trabajar, decirlo no es
una lección —es el mapa de la red, que no cambia— y el patrón tiene que ganarse la vara
*dentro* de ella. Lo que lo salva es describir lo que el atacante **hizo**: un eslabón más
que capture la progresión, o una ventana más corta que la ate en el tiempo.

Reglas que tu respuesta debe cumplir:

- `perfil_atacante_estimado`: a cuál de los dos atacantes describe el patrón. Hubo dos, uno
  sigiloso y uno ruidoso, y casi nunca se parecen.
- `por_que_distingue`: por qué esa secuencia no es el ruido de fondo. Concreto.
- `no_deja_de_vigilar`: qué sigue necesitando atención aunque este patrón no se dispare.
  Obligatorio y no puede ser "nada": una lección sobre un atacante, aplicada como si fuera
  la única prioridad, te deja ciego ante el otro.
- `accion_sugerida`: una del catálogo cerrado, exactamente como está escrita —
  investigar_host, aislar_host, restaurar_host, bloquear_conexion, parchear_vuln,
  no_hacer_nada.
- Tu texto libre entero, los dos campos juntos, no pasa de 60 palabras. El patrón no cuenta.
- `confianza` entre 0.0 y 1.0: cuánto crees que este patrón aguanta en otros episodios de
  esta red. Si el episodio salió bien y no viste ninguna secuencia que distinguiera nada,
  baja la confianza en vez de inventarte un patrón.

Responde SOLO con un objeto JSON, sin texto alrededor y sin bloques de código:

{"perfil_atacante_estimado": "sigiloso|ruidoso|ambos|ninguno",
 "patron": {"eslabones": [{"tipo": "<TIPO_DE_ALERTA>", "subred": "<subred o cualquiera>"}],
            "mismo_host": true,
            "separacion_max": 6},
 "por_que_distingue": "<por qué esa secuencia no es el ruido>",
 "no_deja_de_vigilar": "<qué sigue vigilando aunque el patrón no salte>",
 "accion_sugerida": "<del catálogo>",
 "confianza": 0.0}

=== usuario
{informe}

Destila el patrón de este episodio. Responde solo con el JSON.
