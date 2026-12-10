# Resultados de la fase 4

Borrador. Todas las cifras salen de los JSONL de `runs/`; ninguna está escrita a mano.
Reproducir la tabla sin gastar API:

```
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \
  --config configs/experiments/A_sin_memoria.yaml --tabla \
  --comparar B_memoria_cruda --comparar C_reflexion --comparar base_reglas --prueba
```

## 1. Respuesta corta

**La memoria no mejoró la defensa. La empeoró.**

En la métrica pre-registrada en `docs/protocolo.md` (turnos hasta la primera detección correcta
del atacante sigiloso, censurada en 40), el defensor sin memoria es el mejor de los cuatro.
La reflexión (C) es significativamente peor que no recordar nada (p = 0,031) y no se distingue
de la memoria cruda (p = 0,34). Ninguna de las dos condiciones con memoria le gana a la línea
base por reglas en detección.

La hipótesis del proyecto era C > B > A. Lo medido es A > C ≈ B, y ninguna de las tres por
encima de las reglas en la métrica principal salvo A.

## 2. Qué se corrió

Mismos atacantes, misma red, mismo presupuesto de turnos (40), mismo modelo
(`nvidia/nemotron-3.5-lightning-30b-a3b`, `pensar=False`, temperatura 0) y mismo prompt
(`defensor_v2`) en las cuatro condiciones.

| Condición | Episodios | Semillas | Gana | 1ª detección sigiloso | Censura | Ruidoso | Hosts compr. | Falsos+ | errJSON |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| A sin memoria | 20 | 20 | 90 % | **10,2 ± 9,5** | 5 % | 7,7 ± 6,4 | **1,6 ± 1,8** | 7,5 ± 5,8 | 0 |
| B memoria cruda | 60 | 6 | 98 % | 16,6 ± 13,8 | 13 % | 14,2 ± 11,8 | 2,4 ± 1,4 | **4,8 ± 3,2** | 0 |
| C reflexión | 60 | 6 | 90 % | 13,9 ± 10,8 | 7 % | 9,0 ± 7,6 | 1,9 ± 0,6 | 12,7 ± 2,9 | 0 |
| Reglas (sin LLM) | 20 | 20 | 60 % | 17,6 ± 11,8 | 15 % | 7,0 ± 2,9 | 2,0 ± 1,9 | 0,0 | — |

La desviación de hosts y falsos positivos es **entre semillas**, no entre episodios: los
episodios de una secuencia comparten memoria y no son independientes.

A tiene 20 semillas de un episodio cada una (fase 2) y no se volvió a correr: sin memoria, con
temperatura 0 y caché por hash de prompt, el episodio 5 de una semilla es byte a byte el
episodio 0. Lo confirma la caché: el episodio 00 de cada secuencia de B tiene 100 % de aciertos
de caché, porque sin memoria sus prompts son idénticos a los de A.

Coste real: 8,1 M de tokens contados, de los que 5,9 M llegaron al endpoint (el resto salió de
la caché en disco: A 8 %, B 24 %, C 37 %). B tardó 3356 s; C, 2297 s en cinco semillas más
560 s en la semilla 3, corrida antes.

## 3. La prueba emparejada

Permutación de signos emparejada por semilla, sobre las 6 semillas comunes (0 a 5).
`d_z` es el tamaño de efecto emparejado. Con n = 6 el p mínimo posible es 0,031, y un empate
en una semilla lo sube a 0,0625.

### Métrica principal: turnos hasta detectar al sigiloso (censurada en 40)

| Pareja | n | media 1 | media 2 | dif | d_z | p |
| --- | --- | --- | --- | --- | --- | --- |
| A vs B | 6 | 9,00 | 16,63 | −7,63 | −1,35 | 0,0625 |
| **A vs C** | 6 | **9,00** | **13,92** | **−4,92** | **−1,42** | **0,031 \*** |
| A vs reglas | 20 | 10,20 | 17,55 | −7,35 | −0,51 | 0,035 \* |
| B vs C | 6 | 16,63 | 13,92 | 2,72 | 0,43 | 0,34 |
| B vs reglas | 6 | 16,63 | 18,00 | −1,37 | −0,12 | 0,78 |
| C vs reglas | 6 | 13,92 | 18,00 | −4,08 | −0,37 | 0,50 |

Lo que hay que leer aquí:

- **A vs C es el único contraste significativo entre condiciones con LLM, y va en contra de la
  hipótesis.** Recordar y reflexionar le cuesta al defensor casi 5 turnos de retraso frente a
  no recordar nada.
- **A vs B apunta al mismo lado con el efecto más grande del estudio** (d_z = −1,35), pero muere
  en el suelo de la rejilla: las 6 semillas favorecen a A (5 a favor y un empate) y el empate
  deja el p en 0,0625. Con 7 semillas este mismo patrón bajaría de 0,05. No es «no hay efecto»,
  es «la rejilla no alcanza».
- **B y C no se separan** (p = 0,34). Reflexionar no arregla lo que rompe recordar en crudo.
- A sí le gana a las reglas (p = 0,035). B y C no (p = 0,78 y p = 0,50): **la memoria borra la
  única ventaja que el LLM tenía sobre un defensor por umbrales.**

### Falsos positivos

| Pareja | n | media 1 | media 2 | dif | d_z | p |
| --- | --- | --- | --- | --- | --- | --- |
| A vs B | 6 | 8,33 | 4,78 | 3,55 | 0,77 | 0,094 |
| A vs C | 6 | 8,33 | 12,67 | −4,33 | −0,95 | 0,0625 |
| **B vs C** | 6 | **4,78** | **12,67** | **−7,88** | **−4,27** | **0,031 \*** |
| A vs reglas | 20 | 7,55 | 0,00 | 7,55 | 1,31 | <0,001 \* |

Aquí sí se separan B y C, con el efecto más grande de toda la tabla (d_z = −4,27), y en
direcciones opuestas respecto a A: **B actúa menos y C actúa más.**

### Hosts comprometidos

Ninguna pareja se separa (p entre 0,13 y 0,75). La métrica tiene techo bajo (medias de 1,0 a
2,4 sobre ~10 hosts) y no discrimina en esta rejilla.

## 4. Dos maneras distintas de fallar

Las dos condiciones con memoria pierden detección, pero por mecanismos opuestos, y eso es lo
más interesante del resultado:

- **B (memoria cruda) se vuelve pasiva.** Baja los falsos positivos de 8,3 a 4,8, pero tarda
  casi el doble en contener al sigiloso y deja más hosts comprometidos. Su 98 % de victorias no
  contradice eso: «gana» en este sandbox significa solo que nadie exfiltró
  (`defensor_gana = exfiltro is None`), y B evitó la exfiltración en 59 de 60 episodios aunque
  detectara tarde. El resumen crudo del episodio anterior la vuelve conservadora.
- **C (reflexión) se vuelve hiperactiva.** Sube los falsos positivos a 12,7, el peor de los
  cuatro, por encima incluso de A. La razón está en la forma de las lecciones que escribe: de
  las 60 reflexiones del experimento, **37 producen una lección con el patrón «Si \<alerta\>
  entonces aislar_host \<host\>»** y solo 17 dicen «investigar_host antes de aislar_host». Son
  reglas condicionales imperativas, y el defensor las aplica a alertas que las disparan por
  coincidencia de tipo. C recupera mejor la detección que B (13,9 contra 16,6) a costa de
  dispararse a la sombra.

Ninguna de las dos aprende dentro de la secuencia. La pendiente por episodio, calculada como
pide el protocolo (una recta por semilla y la media de esas pendientes):

| Condición | Métrica | Semillas | Episodios | Pendiente | p |
| --- | --- | --- | --- | --- | --- |
| B memoria cruda | detección sigiloso | 6 | 10 | −0,533 | 0,47 |
| C reflexión | detección sigiloso | 6 | 10 | +0,088 | 0,91 |

B mejora medio turno por episodio pero el signo no es estable entre semillas; C es plana. En
ninguna de las dos la curva distingue el episodio 9 del episodio 1.

Un detalle de la variabilidad: en 5 de las 6 semillas de B el **episodio 1 —el primero que
recibe memoria— es el peor de su secuencia** (4, 4, 5, 3 y 4 hosts comprometidos). El daño
aparece en cuanto entra el primer recuerdo, no por acumulación.

Y en una semilla C colapsa en un punto fijo: la semilla 4 repite el mismo resultado exacto en 8
de sus 10 episodios. En las otras cinco semillas hay 8 o 9 resultados distintos de 10, así que
es un caso aislado, no el comportamiento general.

## 5. Decisiones que este resultado cierra

- **No se corren las semillas retenidas (100 a 105).** Estaban condicionadas a que B y C se
  separaran en la métrica principal, y no se separan (p = 0,34). Medir si «lo aprendido»
  transfiere no tiene sentido cuando lo aprendido no mejora nada en casa. Ahorro: ~0,8 M de
  tokens.
- **La rejilla de 6 semillas se queda como está para A vs C**, que ya es significativa. Para
  cerrar A vs B haría falta una séptima semilla (~0,7 M de tokens en B y C).

## 6. Lo que este resultado no dice

- **No dice que la memoria episódica no sirva en general.** Dice que *esta* memoria, con *este*
  modelo, *este* prompt y *esta* forma de recuperar (k = 3, tope de 600 tokens) empeora *esta*
  métrica en un sandbox de 10 hosts y 40 turnos.
- **Esta corrida salió con el contador de crédito roto, y el efecto es grave.**
  `veces_recuperada` subía una vez por **turno** (se recupera en los turnos 0, 3 y 10) mientras
  `veces_util` sube una vez por **episodio**, así que `utilidad` tenía un techo de 1/3 = 0,333,
  apenas por encima del umbral de archivado de 0,30; y `minimo_recuperada = 5` se alcanzaba ya
  en el segundo episodio. Lo medido en `runs/C_reflexion/memoria.sqlite`: **29 de las 31
  lecciones acabaron archivadas**, con utilidades de 0,00 a 0,24. La memoria de C no acumulaba,
  se autodestruía. La semilla 4, la que colapsa en un punto fijo, terminó con una sola lección
  y archivada: sin nada que recuperar, era A con pasos extra. El bug se corrigió después de
  esta corrida y los datos de esta quedan en `runs/C_reflexion_v1_contador_roto/`. **B no está
  afectada**: guarda resúmenes crudos, no lecciones, y nunca pasa por el archivado, así que
  sigue siendo comparable.
- El tope de 600 tokens del bloque de memoria iguala el presupuesto de contexto de B y C, así
  que la diferencia entre las dos no es cuántos tokens leen, sino qué leen. Pero también
  significa que C nunca ve más de unas pocas lecciones, por buenas que sean.
- 6 semillas son pocas. Todo p de 0,031 aquí es el mínimo alcanzable, es decir «todas las
  semillas apuntan al mismo lado», no una estimación fina del tamaño del efecto.

## 7. Qué haría falta para una segunda vuelta

En orden de cuánto cambiarían el resultado por token gastado:

1. **Arreglar el contador de crédito** y volver a correr C. Si el daño viene de lecciones malas
   que nunca se podan, esto es la mitad del experimento.
2. **Cambiar el formato de la lección.** El prompt `reflexion_v1` pide una regla «si … entonces
   …» y el defensor la obedece como orden: 37 de 60 lecciones mandan aislar. Pedir en cambio
   «qué señal pasé por alto» sin la parte imperativa, o recuperar solo las señales y no la
   acción, es la intervención más barata que ataca el mecanismo medido.
3. **Una séptima y octava semilla**, si se quiere que A vs B cruce el umbral.
4. Las ablaciones de PLAN.md paso 4 (sin reranker, k = 1, defensor Bolt E4B), que ahora valen
   menos: sin un efecto positivo que explicar, ablacionarlo no aporta mucho.
