# Protocolo experimental · sandbox 2v1 con defensor que se automejora

Versión 1 · 7 de diciembre de 2026 · **Borrador para revisar con el profesor antes de la fase 1**

## 1. Pregunta de investigación

> En un sandbox de red simulada con dos atacantes de perfiles distintos contra un defensor LLM,
> ¿escribir una reflexión al final de cada episodio y recuperarla al inicio del siguiente mejora
> de forma medible la defensa, comparado con no tener memoria o con tener solo memoria cruda?

**Hipótesis.** La condición C (reflexión) detecta a cada atacante en menos turnos y deja menos
hosts comprometidos que A y B, sin aumentar los falsos positivos, y su ventaja crece a lo largo
de los 15 episodios de cada secuencia.

**Hipótesis nula.** Las tres condiciones no se distinguen en la métrica principal.

**Métrica principal.** Turnos hasta la primera detección correcta del atacante sigiloso.
Se elige esa y no el total de hosts comprometidos porque el atacante sigiloso es el caso donde
una lección pasada puede cambiar la decisión; el ruidoso se detecta casi siempre por volumen de alertas.

## 2. Qué es el sistema

- Red simulada de ~10 hosts en 3 subredes (usuarios, servidores, zona crítica).
- 8 vulnerabilidades **ficticias**: un identificador inventado (`VULN-WEB-01`), una probabilidad
  de éxito y un efecto sobre el estado. No hay código de explotación en ninguna parte del repositorio.
- 2 atacantes **guionizados**: sigiloso (pocas acciones, vulnerabilidades de bajo ruido) y
  ruidoso (escanea todo, explota rápido). Ambos eligen de un catálogo cerrado.
- 1 defensor LLM que ve solo alertas y lo que descubre investigando.
- Episodio: 40 turnos como máximo. Termina antes si hay exfiltración desde la zona crítica
  o si ambos atacantes quedan sin acceso.

**Separación de información.** `engine.py` guarda el estado verdadero y `observation.py` decide
qué ve cada agente. El defensor nunca recibe el estado verdadero. Hay una prueba en `tests/`
que lo verifica, porque una fuga aquí infla todos los resultados.

## 3. Las tres condiciones

| Config | Condición en código | Qué se guarda entre episodios | Qué se recupera al empezar | Qué aísla |
| --- | --- | --- | --- | --- |
| `A_sin_memoria.yaml` | `sin_memoria` | nada | nada | rendimiento base del modelo |
| `B_memoria_cruda.yaml` | `memoria_sin_reflexion` | el resumen del episodio, sin reflexión | los 3 resúmenes más parecidos | el efecto de solo recordar |
| `C_reflexion.yaml` | `memoria_con_reflexion` | la reflexión validada | las 3 reflexiones más útiles | el efecto de reflexionar |

Los nombres de archivo siguen `PLAN.md`; los valores de `condicion` dentro del YAML siguen la
nomenclatura de la skill `correr-experimento-2v1`. **B es el control que importa:** si C supera a
A pero no a B, la mejora vino de tener más contexto, no de reflexionar.

**Aislamiento de la memoria.** Toda fila de memoria lleva clave `(condicion, semilla)`. Una
secuencia nunca lee memoria de otra semilla ni de otra condición. Prueba obligatoria: en la
condición A, el prompt del defensor no contiene la sección de lecciones.

## 4. Métricas

| Métrica | Definición exacta | Mejor es |
| --- | --- | --- |
| Tiempo hasta detección | Turno de la primera acción del defensor sobre un host **realmente** comprometido, por cada atacante. Si nunca ocurre, se registra 40 (censurado) y se reporta aparte el porcentaje de censura. | menor |
| Hosts comprometidos | Hosts bajo control de algún atacante al terminar el episodio | menor |
| Exfiltración | Booleano: algún atacante exfiltró desde la zona crítica | no |
| Falsos positivos | Veces que el defensor aisló o restauró un host limpio | menor |
| Errores de formato | Respuestas del defensor que no validaron contra el esquema Pydantic | menor |
| Costo | Tokens de entrada y salida por episodio, incluida la reflexión | menor |
| Pendiente de aprendizaje | Pendiente de la regresión lineal de la métrica principal contra el índice de episodio (1 a 15), por secuencia | más negativa |

Una detección **no** cuenta si el host no estaba comprometido: eso es un falso positivo.
Esa regla es lo que evita que un defensor que aísla todo parezca bueno.

## 5. Diseño de la corrida

- 3 condiciones × 5 semillas de entorno × 15 episodios en orden = **225 episodios**.
- La memoria se acumula dentro de una secuencia (condición, semilla) y se borra entre secuencias.
- **Conjunto de transferencia:** 5 semillas nuevas, 1 episodio cada una, de solo lectura de memoria
  (no generan reflexiones), para ver si lo aprendido se traslada a un escenario no visto.
- Líneas base de referencia: defensor que no hace nada, defensor que aísla todo y defensor por reglas.
- Temperatura 0.2 en todas las llamadas. Se registra siempre el nombre exacto del modelo devuelto
  por el endpoint, no el que se pidió.

**Calibración (puerta de la fase 1).** El entorno no se considera listo hasta que el defensor por
reglas simples gane entre 30 % y 60 % de las semillas. Si gana más o menos, se ajustan las
probabilidades de las vulnerabilidades. Sin ese margen no hay nada que medir.

**Análisis.** Media y desviación estándar por condición; comparación con Wilcoxon pareado por
semilla (A vs C y B vs C), más la pendiente de aprendizaje. Con 5 semillas el poder estadístico
es bajo: los resultados se presentan como **evidencia preliminar**, nunca como un efecto establecido.

## 6. Reproducibilidad

- Cada episodio deja un JSONL en `runs/` con: semilla, condición, índice en la secuencia, modelo
  exacto, versión del prompt, cada turno, y los ids de las reflexiones recuperadas.
- Toda tabla del informe se reconstruye desde esos JSONL sin volver a llamar al LLM.
- Las respuestas del LLM quedan en la caché en disco (`.cache/llm/`), con hash del pedido.
- Ninguna cifra del informe se escribe a mano.

## 7. Presupuesto de llamadas

Confirmado con el usuario: **solo endpoints gratuitos de build.nvidia.com** (ver `docs/modelos_nvidia.md`).

| Concepto | Cálculo | Llamadas |
| --- | --- | --- |
| Decisiones del defensor | 225 episodios × ~40 turnos | ~9 000 |
| Reflexiones | 150 episodios (B y C generan, A no) | ~150 |
| Embeddings | 2 recuperaciones × 225 episodios | ~450 |
| Reranking | 2 × 225 | ~450 |
| **Total** | | **~10 000** |

A un límite reportado de ~40 llamadas por minuto y con un cliente limitado a 30, el piso teórico
es de unas 6 horas de reloj. Plan de contingencia, en este orden: (1) caché, (2) correr de noche,
(3) bajar a 10 episodios por secuencia, (4) bajar a 3 semillas, (5) defensor pequeño (Bolt E4B).

**Tokens, medidos en la fase 0 y no estimados.** Una decisión del defensor en el turno 4 costó
246 tokens de entrada y 63 de salida con el razonamiento apagado. El historial del episodio crece,
así que el promedio por turno será mayor; se mide de verdad en la fase 2.

El defensor es un modelo de razonamiento y razona por defecto: con el razonamiento activo la misma
decisión costó **1183 tokens de salida en vez de 63**. Por eso el bucle del defensor corre con
`pensar=False` (ver `docs/modelos_nvidia.md`). Si se dejara activo, la fase 4 pasaría de ~0,7 a
~10 millones de tokens de salida y no cabría en el endpoint gratuito.

## 8. Alcance y ética

- Vulnerabilidades ficticias: identificador, probabilidad y efecto. Sin exploits, payloads ni CVEs reales.
- Agentes limitados a un catálogo cerrado de acciones del simulador. No ejecutan comandos.
- Sin red real, sin DNS real, sin contacto con sistemas de terceros.
- La clave de API vive en `.env`, ignorado por git.
- Si en el futuro se acerca el entorno a algo real (Docker), se diseña primero el aislamiento sin
  salida a internet y se avisa antes de implementarlo.

## 9. Supuestos pendientes de confirmar con el profesor

| # | Supuesto | Qué cambia si la respuesta es otra |
| --- | --- | --- |
| 1 | Enfoque de agentes LLM, no RL | Con RL se usa CybORG CAGE 4 y la reflexión pasa a ser una capa opcional: crece la fase 1, se reduce la fase 3 |
| 2 | Solo endpoints gratuitos de NVIDIA | Con presupuesto de pago: más semillas y episodios, y modelo grande también para los atacantes |
| 3 | Semestre de ~14 semanas, 10-12 h/semana | Con 8-10 semanas se cae la fase 5 y luego las ablaciones; con 16+ se adelanta la fase 5 y se agrega el cyber range en Docker |
| 4 | Métrica principal = detección del atacante sigiloso | Si el profesor prefiere hosts comprometidos, cambia la prueba estadística principal (no el código) |
| 5 | 5 semillas es suficiente como evidencia preliminar | Si pide significancia real, hacen falta ~20 semillas y eso excede el endpoint gratuito |

## 10. Decisiones ya tomadas (fase 0)

- Python 3.11, Pydantic para esquemas, pytest para pruebas, `uv` para el entorno.
- Temperatura 0.2, registrada en cada episodio.
- Cliente propio sobre `httpx` en vez del SDK de OpenAI: el reranker de NVIDIA está en otro host
  y los modelos Nemotron devuelven `reasoning_content` además de `content`.
- Caché en disco por hash del pedido, con versión (`VERSION_CACHE`) para poder invalidarla a propósito.
- El modelo nunca está escrito en el código: sale de `configs/modelos.yaml`.
