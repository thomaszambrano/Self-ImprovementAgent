# Resultados de las fases 4 y 4b

Todas las cifras salen de los JSONL de `runs/`; ninguna está escrita a mano.
Reproducir las tablas sin gastar API:

```
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
  --config configs/experiments/A_sin_memoria.yaml --tabla \
  --comparar B_memoria_cruda --comparar C_reflexion \
  --comparar base_reglas --comparar techo_oraculo --prueba
```

## 1. Respuesta corta

**La memoria no mejoró la defensa, y el defensor no aprende dentro de la secuencia.**

En la métrica pre-registrada en `docs/protocolo.md` (turnos hasta la primera detección correcta
del atacante sigiloso, censurada en 40), el defensor sin memoria sigue siendo el mejor de las
cuatro condiciones del estudio: 9,0 turnos contra 12,9 de la reflexión y 16,6 de la memoria
cruda, sobre las 6 semillas comunes. Ninguna de las dos condiciones con memoria le gana a la
línea base por reglas en detección; A sí.

Dos matices importantes respecto al borrador anterior:

- **El daño de C ya no es significativo en la métrica principal** (p = 0,156, antes 0,031). Esa
  significación venía en parte del contador de crédito roto. Lo que queda es «C no le gana a
  A», no «C es peor que A».
- **Lo que sí es significativo es que C se dispara mucho más**: 15,7 falsos positivos contra
  8,3 de A (p = 0,031) y 4,8 de B (p = 0,031). Y, al revés, C es la condición que menos hosts
  deja comprometidos (1,12), aunque esa métrica no separa a nadie.

La hipótesis del proyecto era C > B > A. Lo medido es A ≳ C > B en detección, con C pagando esa
detección con el triple de falsas alarmas que B.

Y la pregunta de fondo —¿el cuello de botella es la reflexión o el defensor?— la responde la
prueba del techo de la sección 6: **es la reflexión.** Con una lección escrita a mano, el mismo
defensor detecta al sigiloso en 3,8 turnos, a 1,8 turnos del piso del entorno.

**Y la fase 4b, que atacó justo ese cuello de botella, también sale nula** (sección 10). Con la
lección convertida en un patrón de alertas que se mide contra el ruido del propio episodio antes
de guardarse, C2 no separa de A: detección 9,29 contra 7,92 turnos, p = 0,500 con un p mínimo
alcanzable de 0,0005. El motivo no es el formato ni el filtro: el modelo escribe un patrón que
pasa la vara en 4 de 44 intentos, mientras que un patrón válido *existe* en el 93-97 % de los
episodios. El estudio termina, entonces, con el cuello de botella acotado un escalón más: no es
el defensor (sección 6) y no es el esquema de la lección (sección 10), es **escribir** la lección.

## 2. Qué se corrió

Mismos atacantes, misma red, mismo presupuesto de turnos (40), mismo modelo
(`nvidia/nemotron-3.5-lightning-30b-a3b`, `pensar=False`, temperatura 0) y mismo prompt
(`defensor_v2`) en todas las condiciones.

| Condición | Episodios | Semillas | Gana | 1ª detección sigiloso | Censura | Ruidoso | Hosts compr. | Falsos+ | errJSON |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A sin memoria | 20 | 20 | 90 % | **10,2 ± 9,5** | 5 % | 7,7 ± 6,4 | 1,6 ± 1,8 | 7,5 ± 5,8 | 0 |
| B memoria cruda | 60 | 6 | 98 % | 16,6 ± 13,8 | 13 % | 14,2 ± 11,8 | 2,4 ± 1,4 | **4,8 ± 3,2** | 0 |
| C reflexión | 60 | 6 | 92 % | 12,9 ± 9,7 | 7 % | 7,8 ± 5,6 | **1,1 ± 0,9** | 15,7 ± 6,2 | 0 |
| Reglas (sin LLM) | 20 | 20 | 60 % | 17,6 ± 11,8 | 15 % | 7,0 ± 2,9 | 2,0 ± 1,9 | 0,0 | — |
| *Techo (diagnóstico)* | *6* | *6* | *67 %* | ***3,8 ± 2,6*** | *0 %* | *21,3 ± 7,1* | *4,5 ± 0,5* | *11,3 ± 3,1* | *0* |

El techo **no es una condición del estudio**: su lección la escribí yo mirando los datos ya
corridos, así que hace trampa a propósito. Está en la tabla porque fija el límite superior.
Detalle en la sección 6.

La desviación de hosts y falsos positivos es **entre semillas**, no entre episodios: los
episodios de una secuencia comparten memoria y no son independientes.

A tiene 20 semillas de un episodio cada una (fase 2) y no se volvió a correr: sin memoria, con
temperatura 0 y caché por hash de prompt, el episodio 5 de una semilla es byte a byte el
episodio 0. Lo confirma la caché: el episodio 00 de cada secuencia de B tiene 100 % de aciertos
de caché, porque sin memoria sus prompts son idénticos a los de A.

C está corrida dos veces: la primera con el contador de crédito roto (sección 7) y la segunda
después de arreglarlo. **Ninguna métrica separa las dos corridas** (detección p = 0,75, falsos
positivos p = 0,22, hosts p = 0,125), así que el arreglo cambió la significación de A vs C pero
no el comportamiento de la condición. Los datos de la primera quedan en
`runs/C_reflexion_v1_contador_roto/`.

Coste real: 8,6 M de tokens contados en las condiciones del estudio, más 0,39 M del techo. La
caché en disco ahorró 8 % en A, 24 % en B y 50 % en la segunda corrida de C. La corrida de C
tardó 2076 s; el techo, 476 s.

## 3. La prueba emparejada

Permutación de signos emparejada por semilla, sobre las 6 semillas comunes (0 a 5).
`d_z` es el tamaño de efecto emparejado. Con n = 6 el p mínimo posible es 0,031, y un empate
en una semilla lo sube a 0,0625.

### Métrica principal: turnos hasta detectar al sigiloso (censurada en 40)

| Pareja | n | media 1 | media 2 | dif | d_z | p |
| --- | --- | --- | --- | --- | --- | --- |
| A vs B | 6 | 9,00 | 16,63 | −7,63 | −1,35 | 0,0625 |
| A vs C | 6 | 9,00 | 12,88 | −3,88 | −0,75 | 0,156 |
| A vs reglas | 20 | 10,20 | 17,55 | −7,35 | −0,51 | 0,035 \* |
| B vs C | 6 | 16,63 | 12,88 | 3,75 | 0,57 | 0,219 |
| B vs reglas | 6 | 16,63 | 18,00 | −1,37 | −0,12 | 0,78 |
| C vs reglas | 6 | 12,88 | 18,00 | −5,12 | −0,72 | 0,125 |
| **techo vs A** | 6 | **3,83** | **9,00** | **−5,17** | **−0,86** | **0,125** |
| **techo vs C** | 6 | **3,83** | **12,88** | **−9,05** | **−1,85** | **0,031 \*** |
| **techo vs B** | 6 | 3,83 | 16,63 | −12,80 | −1,60 | **0,031 \*** |
| **techo vs reglas** | 6 | 3,83 | 18,00 | −14,17 | −1,85 | **0,031 \*** |

Lo que hay que leer aquí:

- **Ningún contraste entre las tres condiciones del estudio es significativo.** A vs B apunta al
  mismo lado con el efecto más grande de las tres (d_z = −1,35) pero muere en el suelo de la
  rejilla: 5 semillas a favor de A y un empate, y el empate deja el p en 0,0625. No es «no hay
  efecto», es «la rejilla no alcanza».
- **B y C no se separan** (p = 0,219). Reflexionar no arregla lo que rompe recordar en crudo,
  aunque C recupera unos 4 turnos respecto a B.
- A sí le gana a las reglas (p = 0,035). B y C no (p = 0,78 y p = 0,125): **la memoria borra la
  única ventaja que el LLM tenía sobre un defensor por umbrales.**
- **El techo le gana a todo lo demás**, y por el efecto más grande de la tabla. La tarea no está
  saturada: hay margen de sobra para que una memoria buena mejore la detección.

### Falsos positivos

| Pareja | n | media 1 | media 2 | dif | d_z | p |
| --- | --- | --- | --- | --- | --- | --- |
| A vs B | 6 | 8,33 | 4,78 | 3,55 | 0,77 | 0,094 |
| **A vs C** | 6 | **8,33** | **15,70** | **−7,37** | **−2,28** | **0,031 \*** |
| **B vs C** | 6 | **4,78** | **15,70** | **−10,92** | **−2,37** | **0,031 \*** |
| A vs reglas | 20 | 7,55 | 0,00 | 7,55 | 1,31 | <0,001 \* |
| C vs reglas | 6 | 15,70 | 0,00 | 15,70 | 2,54 | 0,031 \* |
| techo vs A | 6 | 11,33 | 8,33 | 3,00 | 0,44 | 0,44 |
| techo vs C | 6 | 11,33 | 15,70 | −4,37 | −0,58 | 0,25 |

Esta es la métrica donde la memoria sí deja huella, y en direcciones opuestas: **B actúa menos
y C actúa más.** C se dispara el doble que A y más del triple que B, con los dos efectos más
grandes del estudio.

### Hosts comprometidos

| Pareja | n | media 1 | media 2 | dif | d_z | p |
| --- | --- | --- | --- | --- | --- | --- |
| A vs B | 6 | 1,50 | 2,35 | −0,85 | −0,37 | 0,44 |
| A vs C | 6 | 1,50 | 1,12 | 0,38 | 0,16 | 0,78 |
| B vs C | 6 | 2,35 | 1,12 | 1,23 | 0,60 | 0,25 |
| **techo vs C** | 6 | **4,50** | **1,12** | **3,38** | **2,69** | **0,031 \*** |
| **techo vs B** | 6 | 4,50 | 2,35 | 2,15 | 1,48 | **0,031 \*** |
| techo vs A | 6 | 4,50 | 1,50 | 3,00 | 1,68 | 0,0625 |

Entre las condiciones del estudio no se separa nadie: la métrica tiene techo bajo (medias de
1,1 a 2,4 sobre ~10 hosts) y no discrimina en esta rejilla. **El techo sí se separa, y para
peor**, que es el hallazgo de la sección 6.

## 4. Dos maneras distintas de fallar

Las dos condiciones con memoria pierden detección frente a A, pero por mecanismos opuestos, y
eso es lo más informativo del resultado:

- **B (memoria cruda) se vuelve pasiva.** Baja los falsos positivos de 8,3 a 4,8, pero tarda
  casi el doble en contener al sigiloso y deja más hosts comprometidos. Su 98 % de victorias no
  contradice eso: «gana» en este sandbox significa solo que nadie exfiltró
  (`defensor_gana = exfiltro is None`), y B evitó la exfiltración en 59 de 60 episodios aunque
  detectara tarde. El resumen crudo del episodio anterior la vuelve conservadora.
- **C (reflexión) se vuelve hiperactiva.** Sube los falsos positivos a 15,7, el peor de todas
  las condiciones, por encima incluso de A. La razón está en la forma de las lecciones que
  escribe: de las 60 reflexiones, **32 producen una lección con el patrón «si … entonces …» y
  31 de esas 32 mandan aislar**. El campo `accion_recomendada` dice `aislar_host` en 34 de 60 e
  `investigar_host` en 25. Son reglas condicionales imperativas, y el defensor las aplica a
  alertas que las disparan por coincidencia de tipo.

**Y aquí está el mecanismo medido que explica por qué esas reglas no pueden funcionar: la
condición de la regla es casi siempre verdadera.** En 59 de los 60 episodios de C aparecen los
**seis** tipos de alerta del entorno (en B, en 52 de 60). Una lección de la forma
«si aparece ALERTA_X entonces aislar el host» tiene un antecedente que se cumple en
prácticamente todos los episodios, así que no distingue nada: es una orden incondicional de
aislar, disfrazada de regla. Eso explica a la vez la hiperactividad y la ausencia de
aprendizaje.

## 5. Ninguna de las dos aprende

La pendiente por episodio, calculada como pide el protocolo (una recta por semilla y la media
de esas pendientes, nunca una sola recta sobre todos los episodios juntos):

| Condición | Métrica | Semillas | Episodios | Pendiente | p |
| --- | --- | --- | --- | --- | --- |
| B memoria cruda | detección sigiloso | 6 | 10 | −0,533 | 0,47 |
| B memoria cruda | falsos positivos | 6 | 10 | −0,118 | 0,44 |
| B memoria cruda | hosts comprometidos | 6 | 10 | +0,027 | 0,78 |
| C reflexión | detección sigiloso | 6 | 10 | −0,015 | 1,00 |
| C reflexión | falsos positivos | 6 | 10 | +0,202 | 0,72 |
| C reflexión | hosts comprometidos | 6 | 10 | −0,072 | 0,38 |

Ninguna pendiente se acerca a la significación, y la de detección de C es esencialmente cero.

La curva de detección por episodio dice lo mismo con más detalle. Media entre semillas, turno
de primera detección del sigiloso:

| Episodio | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 | 8 | 9 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| B | 9,0 | 29,0 | 21,3 | 17,2 | 12,2 | 18,7 | 14,2 | 13,5 | 22,2 | 9,2 |
| C | 9,0 | 13,2 | 15,7 | 14,8 | 11,0 | 12,8 | 19,3 | 10,7 | 10,3 | 12,0 |

**Todo el efecto de la memoria es el salto del episodio 0 al 1**, es decir, la primera vez que
entra un recuerdo. Después, meseta con ruido. El episodio 0 es idéntico a A por construcción
(no hay nada que recuperar todavía), y de ahí en adelante ni B ni C vuelven a bajar de ese 9,0.
B llega a 29,0 en el episodio 1 y tarda nueve episodios en volver a donde empezó.

Esto tiene una consecuencia práctica para la próxima vuelta: **la unidad de análisis útil es el
par episodio 0 → episodio 1, no la secuencia de 10.** Los episodios 2 a 9 cuestan el 80 % del
presupuesto y no aportan señal. Con 2 episodios por semilla, el mismo gasto compra 12 a 15
semillas en vez de 6, y las semillas son lo que fija el p mínimo.

## 6. La prueba del techo: el cuello de botella es la reflexión, no el defensor

Hasta aquí hay dos explicaciones posibles del resultado, y las medidas anteriores no las
separan:

1. **La reflexión escribe lecciones malas**, y el defensor las obedece.
2. **El defensor no sabe usar una lección**, por buena que sea.

El diagnóstico `configs/experiments/techo_oraculo.yaml` las separa. Escribí a mano una sola
lección, mirando los JSONL ya corridos como experimentador —el sigiloso recorre casi el mismo
camino en las 6 semillas: `pc-03` → `srv-db-01` → `srv-file-01`, y solo varía el turno de
arranque—, la sembré en la memoria con `docs/sembrar_oraculo.py` y corrí 1 episodio por semilla
sin dejar que la reflexión escribiera nada. Es trampa deliberada: fija el límite superior.

**La lección funciona, y mucho más de lo que funciona cualquier cosa que escriba el sistema:**

| | A | B | C | Techo |
| --- | --- | --- | --- | --- |
| Detección del sigiloso | 9,00 | 16,63 | 12,88 | **3,83** |
| Margen sobre el piso del entorno | — | 7,6 | 8,4 | **1,8** |

El «piso del entorno» es el primer turno en que una alerta cae sobre un host que el sigiloso ya
tiene comprometido: antes de ese turno no hay nada que ver y ninguna defensa puede detectarlo.
En 51 episodios de C el defensor detecta **8,4 turnos** después del piso, y en 49 de B, 7,6; ni
uno solo detecta en el turno del piso. Con la lección a mano el margen cae a **1,8 turnos**. El
mismo modelo, el mismo prompt, el mismo presupuesto: lo único que cambia es qué dice el
recuerdo.

**Conclusión: la hipótesis (2) queda descartada.** El defensor sabe usar una lección buena casi
hasta el límite físico del entorno. Los 8,4 turnos de margen de C son atribuibles al contenido
de sus lecciones, no a su capacidad de aplicarlas. Construir un esquema de reflexión mejor sí
tiene sentido.

### El hallazgo que no buscaba: una lección correcta puede ser peor que ninguna

El techo gana en detección del sigiloso y **pierde en todo lo demás**:

| | A (ep. 0) | Techo | p |
| --- | --- | --- | --- |
| Detección del **sigiloso** | 9,00 | **3,83** | 0,125 |
| Detección del **ruidoso** | 6,00 | **21,33** | **0,031 \*** |
| Hosts comprometidos | 1,50 | **4,50** | 0,0625 |
| Episodios perdidos (exfiltración) | 1 de 6 | **2 de 6** | — |

Las 6 semillas, sin excepción, detectan al ruidoso mucho más tarde con la lección puesta
(−5, −28, −13, −3, −18, −25 turnos). El reparto de acciones dice por qué: en los 201 turnos de
defensor del techo, **110 apuntan a `pc-03`** y `investigar_host` pasa de 23 veces en A a 99.
El defensor hizo exactamente lo que la lección le pidió —vigilar `pc-03` desde el primer
turno y no gastar turnos en alertas sueltas de otros hosts— y mientras tanto el ruidoso entró
por la puerta y comprometió el doble de hosts.

La frase culpable es mía, y está en `docs/sembrar_oraculo.py`:

> «Una alerta aislada en cualquier otro host, sin una segunda alerta encadenada en el mismo host
> o en su vecino, es casi siempre falsa: no gastar turnos ahí.»

Es verdadera sobre el sigiloso y catastrófica sobre el ruidoso. Esto deja una restricción dura
para el rediseño de la reflexión:

- **Una lección sobre un atacante, escrita como prioridad global, se convierte en ceguera sobre
  el otro.** El esquema de la lección tiene que llevar su alcance dentro: a qué perfil aplica y
  qué no autoriza a dejar de hacer.
- **El crédito no puede ser de un solo objetivo.** Si la utilidad de una lección se mide solo
  por detección del sigiloso, esta lección sale perfecta y es la peor de todas en hosts
  comprometidos y en victorias.

## 7. Lo que estos resultados no dicen

- **No dicen que la memoria episódica no sirva en general.** Dicen que *esta* memoria, con *este*
  modelo, *este* prompt y *esta* forma de recuperar (k = 3, tope de 600 tokens) no mejora *esta*
  métrica en un sandbox de 10 hosts y 40 turnos.
- **No dicen que C sea peor que A.** Eso era el borrador anterior, con el contador roto. Con el
  contador arreglado, p = 0,156 en la métrica principal: C no le gana a A, y punto.
- **El contador de crédito estuvo roto en la primera corrida de C y el efecto fue grave.**
  `veces_recuperada` subía una vez por **turno** (se recupera en los turnos 0, 3 y 10) mientras
  `veces_util` sube una vez por **episodio**, así que `utilidad` tenía un techo de 1/3 = 0,333,
  apenas por encima del umbral de archivado de 0,30; y `minimo_recuperada = 5` se alcanzaba ya
  en el segundo episodio. Resultado medido en la memoria vieja: **29 de 31 lecciones
  archivadas**, con utilidades de 0,00 a 0,24. La memoria no acumulaba, se autodestruía. Con el
  arreglo, la memoria de la corrida nueva tiene **24 lecciones vivas y 9 archivadas de 33**, con
  utilidad media 0,46 y rango completo de 0,00 a 1,00. **B no estuvo afectada**: guarda
  resúmenes crudos, no lecciones, y nunca pasa por el archivado.
- El tope de 600 tokens del bloque de memoria iguala el presupuesto de contexto de B y C, así
  que la diferencia entre las dos no es cuántos tokens leen, sino qué leen. Pero también
  significa que C nunca ve más de unas pocas lecciones, por buenas que sean.
- **El camino del sigiloso es casi fijo entre semillas.** Eso refuerza el resultado negativo
  —hay un solo hecho que aprender y es el mismo en todas las semillas, así que no aprenderlo es
  un fallo claro— pero también habría debilitado un resultado positivo: generalizar una
  trayectoria única no es generalizar.
- 6 semillas son pocas. Todo p de 0,031 aquí es el mínimo alcanzable, es decir «todas las
  semillas apuntan al mismo lado», no una estimación fina del tamaño del efecto.

## 8. Decisiones que estos resultados cierran

- **No se corren las semillas retenidas (100 a 105).** Estaban condicionadas a que B y C se
  separaran en la métrica principal, y no se separan (p = 0,219). Medir si «lo aprendido»
  transfiere no tiene sentido cuando lo aprendido no mejora nada en casa. Ahorro: ~0,8 M de
  tokens.
- **Las secuencias de 10 episodios no se repiten.** Todo el efecto está en el paso 0 → 1; los
  ocho episodios siguientes son presupuesto sin señal.
- **Las ablaciones de PLAN.md paso 4** (sin reranker, k = 1, defensor Bolt E4B) **bajan de
  prioridad**: sin un efecto positivo que explicar, ablacionarlo no aporta.
- **Sí tiene sentido rediseñar la reflexión**, porque el techo demuestra que el defensor
  aprovecha una lección buena casi hasta el límite del entorno.

## 9. Qué cambió en la próxima vuelta, que fue la fase 4b

Las cosas que el diagnóstico de la fase 4 señalaba, en orden de cuánto cambiarían el resultado
por token gastado. Se escribieron antes de correr nada; **las cuatro se construyeron y se
corrieron como la condición C2**, y la sección 10 dice qué pasó. Quedan aquí tal cual para que
se vea qué se predijo y qué se midió después.

1. **Cambiar el esquema de la lección para que condicione sobre lo que varía, no sobre lo que
   está siempre.** El tipo de alerta no distingue nada (59 de 60 episodios tienen los seis
   tipos). Lo que sí varía entre un episodio con sigiloso y uno sin él: el rol del host, la
   subred, el orden y la separación temporal entre alertas, la repetición en el mismo host y la
   tasa de fondo de alertas falsas. Y la lección tiene que declarar su alcance: a qué perfil
   aplica y qué no autoriza a dejar de hacer (sección 6).
2. **Separar «qué distinguió al atacante» de «qué haría yo», y recuperar solo lo primero.** La
   parte imperativa es la que el defensor obedece a ciegas: 31 de las 32 lecciones con forma de
   regla mandan aislar.
3. **Medir el crédito con más de un objetivo.** La lección del techo es óptima en detección del
   sigiloso y la peor de todas en hosts comprometidos y en victorias. Un crédito de un solo eje
   premiaría exactamente el fallo.
4. **Cambiar la rejilla a 2 episodios por semilla y 12 a 15 semillas.** Mismo gasto, y el p
   mínimo alcanzable baja de 0,031 a menos de 0,001 (con 12 semillas, 2/2¹² = 0,0005).


## 10. Fase 4b: la condición C2, y por qué también sale nula

La sección 9 prescribía cuatro cambios. `C2_patron` los implementa los cuatro:

1. **La lección condiciona sobre lo que varía**: ya no es texto libre sino un patrón de 1 a 3
   eslabones (`memory/patron.py`), cada uno con tipo de alerta y subred, más `mismo_host` y una
   separación máxima de turnos. El orden y la ventana temporal entran en el esquema.
2. **Se recupera la señal y no la orden**: `accion_sugerida` se guarda en la base pero **no**
   entra al prompt del defensor. Lo que se le inyecta es qué distinguió al atacante.
3. **El crédito es de cuatro ejes** contra el episodio 0 de la misma semilla, y se archiva la
   lección que empeore cualquiera de los cuatro (`memory/store_v2.py`).
4. **La rejilla es de 12 semillas × 2 episodios**, con lo que el p mínimo alcanzable baja de
   0,031 a 0,0005.

Y, sobre todo, C2 añade una vara: antes de guardarse, el patrón se mide contra las alertas del
propio episodio (`memory/schema_v2.py`). Tiene que acertar al menos una vez, con precisión ≥
0,50, y además **al menos el doble de la precisión que daría disparar sobre cualquier host con
alguna alerta en las mismas subredes que el patrón nombra**. Ese último factor es el que cierra
el agujero que encontró `docs/sonda_vara.py`: sin él, cualquier patrón que mencionara la subred
del atacante —que es el mapa fijo del escenario— se llevaba el factor 2 de regalo.

### El resultado

**Nulo, y esta vez no por falta de potencia.** 12 semillas × 2 episodios, 24 episodios, 5
minutos de reloj. Los registros suman 1.086.000 tokens (976.000 del defensor más 111.000 de
reflexión), pero 495 de las 599 llamadas (83%) las sirvió la caché por hash, así que el gasto
real de API fueron **253.000 tokens**. Los JSONL anotan los tokens de la respuesta aunque venga
de caché; es justo lo que hace que dos episodios replicados parezcan haber costado lo mismo.

| Métrica | Episodio 0 | Episodio 1 | dif | d_z | p | p mínimo |
|---|---|---|---|---|---|---|
| 1ª detección sigiloso (censurada) | 7,92 | 10,67 | −2,75 | −0,30 | 0,500 | 0,0005 |
| Hosts comprometidos | 1,25 | 1,75 | −0,50 | −0,43 | 0,500 | 0,0005 |
| Falsos positivos | 7,00 | 6,00 | +1,00 | +0,26 | 1,000 | 0,0005 |

La columna del p mínimo es la que distingue esto de la fase 4: con 12 semillas la rejilla **sí**
podía llegar a p < 0,05 en cualquiera de las tres métricas. No llegó. Y las dos primeras filas
apuntan en contra: el episodio 1 detecta más tarde y deja más hosts comprometidos que el 0.

Cuidado con la comparación fácil contra las otras condiciones. En la tabla general C2 parece
ganar a C (9,00 contra 12,88) y a B (16,63), pero eso está confundido por el número de
episodios: C2 tiene 2 por semilla y C y B tienen 10, y como se verá enseguida casi ningún
episodio 1 de C2 recibió lección, su media es en la práctica la de un defensor sin memoria.
Esa comparación mide «episodio 0 contra la media de una secuencia de 10», no si la memoria
sirvió. La comparación válida es la de la tabla de arriba, dentro de la condición.

### Por qué sale nula: el modelo casi nunca pasa la vara

De los 24 episodios, **4 produjeron una lección válida (17%)**; en llamadas al modelo, 4 de 44
(9%), porque cada reflexión rechazada se reintenta una vez con el motivo del rechazo delante.
Y de las que de verdad importan al diseño —la del episodio 0, que es la única que alimenta al
episodio 1— pasaron **2 de 12 semillas**.

En las otras diez, el episodio 1 arranca con la memoria vacía. Su prompt es entonces idéntico al
del episodio 0 y la caché por hash le devuelve el episodio entero: mismas métricas, mismos
tokens, misma traza. De ahí que 10 de los 12 pares sean byte-idénticos.

| semilla | ep 0 (det / compr / falsos+) | ep 1 | lección del ep 0 |
|---|---|---|---|
| 0 | 21 / 0 / 5 | idéntico (caché) | rechazada |
| 1 | 15 / 2 / 12 | idéntico (caché) | rechazada |
| 2 | 11 / 0 / 7 | idéntico (caché) | rechazada |
| 3 | 2 / 5 / 12 | idéntico (caché) | rechazada |
| 4 | 2 / 2 / 14 | idéntico (caché) | rechazada |
| 5 | 3 / 0 / 0 | idéntico (caché) | rechazada |
| 6 | 9 / 0 / 1 | idéntico (caché) | rechazada |
| 7 | 11 / 0 / 3 | idéntico (caché) | rechazada |
| **8** | **2 / 0 / 0** | **3 / 3 / 1** | **válida** |
| **9** | **8 / 3 / 16** | **nunca / 6 / 3** | **válida** |
| 10 | 4 / 0 / 1 | idéntico (caché) | rechazada |
| 11 | 7 / 3 / 13 | idéntico (caché) | rechazada |

Los veinte rechazos caen en tres familias, y las tres dicen algo distinto:

| Familia | Casos | Qué escribió el modelo |
|---|---|---|
| Dispara sobre el ruido de fondo | 12 | El patrón se cumple en 1 a 3 hosts y en **ninguno** que el atacante comprometiera. Precisión 0,00. |
| No dispara nunca | 6 | Patrón tan específico que no se cumple en ningún host del episodio, así que no describe lo que pasó. |
| Acierta, pero trivialmente | 2 | Precisión 1,00 con 2 aciertos de 2, pero disparar sobre cualquier host con alerta en esas mismas subredes ya daría 0,75, y la vara exige 1,50. |

La tercera familia es la interesante. El motivo que la vara le devuelve al modelo en la semilla 7
es, textual:

> Acota el patrón por lo que HIZO el atacante, no por donde vive: añade un eslabón o cierra la
> ventana de turnos

Es decir, el modelo escribe «alertas en la subred de usuarios», que es geografía del escenario,
no comportamiento del atacante. La vara detecta exactamente eso y se lo dice, y el reintento
sigue sin corregirlo.

**La brecha que es el resultado.** `docs/sonda_vara.py` midió que en el 93-97% de los episodios
**existe** un patrón del catálogo que pasa la vara. El modelo encuentra uno en el 9% de sus
intentos. La vara es satisfacible; el modelo no la satisface. Ese hueco —entre «hay señal
aprendible» y «este modelo la escribe»— es el hallazgo de la fase 4b, y no se arregla ajustando
la tubería.

### Contra A, que es la comparación que pide el plan

| Pareja | n | C2 | A | dif | d_z | p |
|---|---|---|---|---|---|---|
| 1ª detección del sigiloso (censurada) | 12 | 9,29 | 7,92 | +1,38 | +0,30 | 0,500 |
| Falsos positivos | 12 | 6,50 | 7,00 | −0,50 | −0,26 | 1,000 |
| Hosts comprometidos | 12 | 1,50 | 1,25 | +0,25 | +0,43 | 0,500 |

Tampoco separa de A, y el signo de la métrica principal vuelve a ir en contra.

**La coherencia que lo cierra: el episodio 0 de C2 _es_ A, en las 12 semillas.** Comparados
episodio a episodio sobre turnos, victoria, hosts comprometidos, falsos positivos, turno de
detección y tokens de entrada y salida, los doce coinciden exactamente. Tiene que ser así por
diseño —con la memoria vacía el prompt del episodio 0 es el de A y la caché por hash lo sirve
entero— y que se cumpla es la mejor evidencia de que la tubería está sana y de que el nulo no
viene de un fallo de montaje.

Puesto junto al resto, el resumen de la fase 4b en una línea es: **C2 degeneró en A en 10 de las
12 semillas, y en las 2 en que no degeneró, salió peor.**

### La tasa de rechazo, que el plan pide al lado de la tabla

| | Episodios | Lecciones válidas | Rechazo |
|---|---|---|---|
| Todos los episodios | 24 | 4 | 83 % |
| Llamadas al modelo (con el reintento) | 44 | 4 | 91 % |
| **Episodio 0, la única que alimenta al 1** | **12** | **2** | **83 %** |

`PLAN.md` fijó antes de correr la regla de reportar la métrica principal **sobre todas las
semillas**, con la memoria vacía incluida, y el subconjunto que sí produjo lección aparte, porque
quedarse solo con el subconjunto sería escoger las semillas cuyo episodio 0 admitió un buen
patrón —que pueden ser justo las fáciles—. Las tablas de arriba son sobre las 12. El subconjunto
son las semillas 8 y 9, y está en la tabla de las dos lecciones válidas: con n = 2 no admite
prueba, y las dos empeoraron.

Ese riesgo estaba anotado en el plan como el principal de la fase 4b —«que el modelo no encuentre
ningún patrón que pase la vara y la tasa de rechazo se coma el experimento»— y es exactamente lo
que pasó. Lo que el plan no anticipó es que se pudiera medir tan barato: la medición del patrón
rechazado se guarda igual en `motivo`, así que las tres familias de fallo salen de los JSONL sin
una sola llamada extra.

### Las dos lecciones que sí pasaron, y las dos hicieron daño

| Semilla | Patrón aprendido | En su propio episodio | En el siguiente |
|---|---|---|---|
| 8 | LOGIN_FALLIDO en usuarios → TRANSFERENCIA_GRANDE en usuarios, hosts distintos, ≤ 2 turnos | precisión 1,00 (trivial 0,25), dispara 1 turno antes de la detección real | detección 2 → 3, hosts comprometidos 0 → 3 |
| 9 | TRANSFERENCIA_GRANDE en servidores → ESCANEO_RED en servidores, hosts distintos, ≤ 15 turnos | precisión 1,00 (trivial 0,25), dispara 6 turnos antes de la detección real | detección 8 → nunca, hosts comprometidos 3 → 6 |

Las dos se veían inmejorables dentro de la muestra —precisión perfecta, cuatro veces la trivial,
y disparando antes de que el defensor detectara nada— y las dos empeoraron el episodio
siguiente. Dos casos no son una tendencia, pero refuerzan el hallazgo de la sección 6: **una
lección correcta en su episodio puede ser peor que ninguna en el siguiente.** El crédito de
cuatro ejes habría archivado ambas, pero el crédito se cobra después, y con 2 episodios por
secuencia no hay un tercero que se beneficie del archivado.

Un agujero concreto de la vara que esto destapa: mide precisión, pero **no exige que el patrón
dispare antes**. La lección válida de la semilla 1 (episodio 1) tiene `adelanto = −5`: se cumple
cinco turnos **después** de que el defensor ya había detectado al sigiloso, y aun así pasó. Un
patrón que solo confirma lo ya sabido no puede ayudar, y la vara lo deja entrar.

### Lo que el pre-vuelo no podía ver

`docs/prevuelo_c2.py` pasó las tres semillas con los seis sellos en verde antes de lanzar: prompt
renderizado con las subredes dentro, `validar()` contra alertas reales, la lección escrita en la
tabla `lecciones`, la recuperación en el episodio 1, `accion_sugerida` fuera del prompt, y los
cuatro ejes de crédito. Y la corrida confirma que esa tubería funciona: en las semillas 8 y 9 el
episodio 1 recuperó su lección en los turnos 0, 3 y 10, con 483 y 548 caracteres inyectados.

Lo que el pre-vuelo no podía comprobar es lo único que falló. Su doble hace de **modelo ideal**:
`mejor_patron` elige el mejor patrón del catálogo del propio episodio, por construcción uno que
pasa la vara. Validó que el camino feliz existe; nunca que el modelo real lo encuentre. La
lección metodológica es que un pre-vuelo con un doble ideal mide la tubería y da una falsa
sensación de cobertura sobre la capacidad del modelo, que es justo la variable del experimento.

### Qué cierra y qué abre

- **No tiene sentido repetir C2 con más semillas.** El efecto no es pequeño, es inexistente en
  10 de 12 semillas porque no hay nada que inyectar. Más semillas compran más episodios
  idénticos.
- **Aflojar la vara no es la salida.** Las dos familias mayoritarias de rechazo (18 de 20) son
  patrones con precisión 0,00 o que no disparan nunca; no son casos limítrofes que un umbral más
  laxo rescataría. Y la tercera familia es precisamente la que la vara existe para rechazar.
- **La hipótesis viva es que el problema es de búsqueda, no de formato.** El modelo tiene que
  inventar el patrón mirando un informe del episodio. Darle en cambio un catálogo de patrones
  candidatos ya medidos sobre el episodio y pedirle que elija es una tarea de selección, no de
  generación, y la sonda dice que la respuesta correcta está en ese catálogo el 93-97% de las
  veces. Eso convierte la pregunta en «¿sabe el modelo reconocer una señal útil cuando la ve?»,
  que es más barata de responder y más cercana a lo que el techo de la sección 6 ya demostró:
  el defensor sabe aprovechar una lección buena.
- **La vara necesita un eje más antes de cualquier corrida nueva**: exigir `adelanto > 0`, que el
  patrón dispare antes de la detección real. Es un cambio de métrica, así que no se toca sin
  volver a correr lo que se vaya a comparar.


## 11. Dónde queda el estudio

Esta sección cierra el documento. Lo de abajo no añade ninguna cifra nueva: resume las que ya
están arriba, cada una con la sección donde se mide.

### Lo que quedó medido

| Pregunta | Respuesta | Dónde |
|---|---|---|
| ¿La memoria cruda mejora la defensa? | No. 16,6 turnos de detección contra 9,0 sin memoria | §3 |
| ¿La reflexión en prosa mejora la defensa? | No. 12,9 turnos, y el triple de falsas alarmas (p = 0,031) | §3, §4 |
| ¿Aprende dentro de la secuencia? | No. Pendiente de C en detección −0,015 turnos por episodio, p = 1,00 | §5 |
| ¿El cuello de botella es el defensor? | No. Con una lección sembrada a mano baja a 3,8 turnos, a 1,8 del piso | §6 |
| ¿Lo arregla volver la lección un patrón medido? | No. 9,29 contra 7,92, p = 0,500 con p mínimo 0,0005 | §10 |
| ¿Dónde está, entonces? | En escribir la lección: el modelo acierta el 9 % de las veces, y una lección válida existe en el 93-97 % de los episodios | §10 |

Tres resultados negativos y un techo. El valor del estudio no es que la reflexión funcione
—no funciona— sino que el cuello de botella quedó acotado por eliminación, con una condición
de control por cada escalón: el entorno (línea base por reglas), el defensor (techo con oráculo),
el esquema de la lección (C2) y el formato (la vara de discriminación).

### Lo que no se puede concluir de aquí

Está en la sección 7 y sigue vigente entero. En corto: un modelo, un entorno, dos atacantes
guionizados, vulnerabilidades ficticias y observaciones sin ruido de clasificación. Nada de esto
dice que la reflexión no sirva en general; dice que no sirvió **así**, y por qué.

### La pregunta que queda viva

Una sola, y está formulada para ser barata: **¿el modelo reconoce una señal útil cuando se la
ponen delante, aunque no sepa inventarla?** Hoy tiene que mirar un informe del episodio y
redactar el patrón. Darle en cambio un catálogo de patrones candidatos ya medidos sobre ese
episodio y pedirle que elija convierte la tarea en selección en vez de generación, y la sonda
dice que la respuesta correcta está en ese catálogo el 93-97 % de las veces. Si acierta, el
cuello es la escritura y hay un camino; si tampoco acierta eligiendo, el cuello es el criterio y
el camino se cierra. Las dos respuestas son publicables y ninguna cuesta más de ~0,3 M de tokens.

No está corrida y **no es necesaria para cerrar este estudio**: es la vuelta siguiente, no una
pieza que falte en esta. Antes de correrla hay que exigirle a la vara el eje que le falta
(`adelanto > 0`, el patrón tiene que disparar antes que la detección real), y eso es un cambio
de métrica: obliga a volver a correr lo que se vaya a comparar.
