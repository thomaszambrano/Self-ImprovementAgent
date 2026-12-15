# CLAUDE.md · Sandbox 2v1 con defensor que se automejora

## Qué es
Sandbox académico y defensivo: 2 atacantes guionizados (sigiloso y ruidoso) contra 1 defensor LLM, en una red simulada de ~10 hosts. Tras cada episodio el defensor escribe una reflexión, la guarda en memoria y la recupera en el siguiente. Pregunta: ¿la reflexión (C) mejora la defensa frente a sin memoria (A) y memoria cruda (B)?

## Fuente de verdad
- Lee `PLAN.md` antes de construir. Trabaja una fase a la vez (0 a 5) y no pases a la siguiente sin cumplir su "Terminado cuando".
- Si algo contradice el plan, pregunta antes de cambiarlo.

## Alcance (no negociable)
- Vulnerabilidades ficticias (nombre, probabilidad, efecto) y acciones de un catálogo cerrado. Nada de exploits, payloads, comandos reales ni tráfico fuera del simulador.
- El estado verdadero nunca llega al defensor; solo ve lo que entrega `observation.py`.

## Convenciones técnicas
- Python 3.11, Pydantic, pytest. Paquete `src/sandbox2v1/` con la estructura de carpetas de `PLAN.md`; escenarios y experimentos en `configs/` (YAML).
- Semilla fija en todo experimento; la memoria nunca cruza semillas ni condiciones.
- Cada episodio se guarda en `runs/` (JSONL) con semilla, modelo exacto, versión de prompt y turnos. Prompts versionados en `prompts/`.

## Modelos y claves
- Endpoints de NVIDIA (build.nvidia.com, compatibles con OpenAI) vía `llm_client.py`, con caché y reintentos. Modelo siempre como parámetro de configuración (`configs/modelos.yaml`).
- Los Nemotron 3.5 razonan por defecto y eso cuesta ~14× más tokens de salida. Las llamadas van con `pensar=False` salvo que haya una razón medida para lo contrario (ver `docs/modelos_nvidia.md`).
- Clave en la variable de entorno `NVIDIA_API_KEY` (`.env`, ignorado por git). Nunca en el código ni en commits.

## Comandos
- Instalar: `uv venv --python 3.11 && uv pip install -e ".[dev]"` (listo, fase 0)
- Probar: `.venv/bin/python -m pytest` (listo, fase 0). Las mismas pruebas corren en GitHub Actions (`.github/workflows/pruebas.yml`) en cada push y pull request a `main`: Python 3.11, sin secretos y sin llamar a ningún modelo. El CI **nunca** corre episodios: una secuencia cuesta ~450.000 tokens de API y se lanza a mano. Si una prueba nueva necesita `NVIDIA_API_KEY` de verdad, está mal escrita
- Prueba de humo del cliente LLM: `PYTHONPATH=src .venv/bin/python -m sandbox2v1.agents.llm_client` (listo, fase 0)
- Calibrar el entorno: `PYTHONPATH=src .venv/bin/python docs/sonda_calibracion.py 200` (listo, fase 1)
- Medir la dificultad por nivel de atacante: `PYTHONPATH=src .venv/bin/python docs/sonda_agresividad.py 200` (listo, fase 1)
- Informe gráfico: `PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.report` (listo, fase 1; escribe `runs/informe.html`)
- Correr un experimento: `PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode --config configs/experiments/A_sin_memoria.yaml` (listo, fase 2; `--seed N` repetible para una sola semilla; una corrida larga va con `caffeinate -i`, porque si el Mac se suspende el proceso se para sin dar error)
- Línea base sin LLM: `PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode --config configs/experiments/base_reglas.yaml` (listo, fase 2; no gasta API)
- Ver un episodio turno a turno: `PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.replay runs/base_reglas/ep_0007.jsonl` (listo, fase 2; `--ver` en el runner lo genera y lo abre al acabar la corrida)
- Condiciones B y C: `... --config configs/experiments/B_memoria_cruda.yaml` y `C_reflexion.yaml` (listo, fase 3; `--episodios N` manda sobre `episodios_por_secuencia` del YAML). B y C ya están corridas completas: 6 semillas × 10 episodios cada una, en `runs/B_memoria_cruda/` y `runs/C_reflexion/`. Una secuencia de 10 episodios cuesta ~450.000 tokens, así que pide confirmación antes de lanzar cualquiera
- Rejilla de la fase 4, corrida y cerrada: **6 semillas (0 a 5) × 10 episodios en B y C**, más las 20 semillas de la fase 2 como A. A no se volvió a correr (sin memoria y con caché por hash, repetir una semilla devuelve el mismo episodio: el episodio 00 de cada secuencia de B dio 100% de aciertos de caché). Resultados en `docs/resultados.md`. C está corrida dos veces, la segunda tras arreglar el contador de crédito; ninguna métrica separa las dos corridas y la vieja queda en `runs/C_reflexion_v1_contador_roto/`. Las retenidas 100-105 **no se corren**: estaban condicionadas a que B y C se separaran en la métrica principal y salió p = 0,219. Tampoco se repiten secuencias de 10 episodios: todo el efecto de la memoria está en el salto del episodio 0 al 1 y los ocho siguientes son presupuesto sin señal
- Rehacer el estudio sin tener `runs/`: `... --tabla --desde-csv` lee `docs/datos/episodios.csv` en vez de los JSONL y da **exactamente** el mismo resumen (`tests/test_export.py` lo comprueba resumen a resumen, y tambien que una celda vacia sea "nunca" y no el turno 0). Es el unico camino para quien clona el repositorio, porque `runs/` esta en `.gitignore`; funciona con `--comparar` y `--prueba`. Hay cuatro episodios completos en `docs/datos/episodios_ejemplo/` para que `eval.replay` tenga algo que reproducir en un clon limpio
- Respaldar las cifras: `PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.export` escribe `docs/datos/episodios.csv` (una fila por episodio) y `docs/datos/MANIFIESTO.md` (sha256 de cada JSONL). `runs/` esta en `.gitignore` y solo existe en este portatil, asi que ese extracto es el unico respaldo de `docs/resultados.md` dentro del repo. **Tras cualquier corrida nueva hay que reexportar y commitear**; `--verificar` avisa si se quedo viejo y `tests/test_export.py` comprueba que las medias publicadas salen del CSV
- Sondear la vara de la fase 4b sin gastar API: `PYTHONPATH=src .venv/bin/python docs/sonda_vara.py [perfil]` enumera patrones sobre los episodios de `runs/` y cuenta cuantos pasan la prueba de discriminacion; con `--solo-transferencia` mide si un patron que paso en el episodio i sigue discriminando en el i+1. Resultados del 14-dic-2026 en `docs/bitacora.md`: la vara se cumple en el 93-97% de los episodios y transferir vale 5,7-6,9x la tasa base. Ese sondeo encontro que la vara regalaba el factor 2 a cualquier patron que nombrara la subred del atacante (el mapa fijo del escenario), asi que la precision trivial se mide **dentro del ambito del patron**
- Pre-vuelo de C2 sin gastar API: `PYTHONPATH=src .venv/bin/python docs/prevuelo_c2.py [semillas...]` corre el camino entero de C2 sobre el entorno real con `destilar` de produccion y solo las llamadas de red en falso; el doble hace de modelo ideal (toma el mejor patron del catalogo del propio episodio) para que haya camino feliz que inspeccionar. Comprueba seis sellos: prompt de reflexion renderizado con las subredes dentro, `validar()` contra alertas reales, la leccion en la tabla `lecciones`, la recuperacion en el episodio 1, que `accion_sugerida` no entre al prompt, y los cuatro ejes de credito. Sale 1 si alguna semilla falla. **Correrlo antes de lanzar C2**: encontro que una leccion valida podia quedar escrita en el JSONL y no en la base si el embedding fallaba, porque `_cerrar_episodio` guarda solo si hay vector y el `except` se traga el error
- Fase 4b, la condicion C2: `... --config configs/experiments/C2_patron.yaml` (construida, **sin correr**). La leccion es un patron de 1 a 3 alertas (`memory/patron.py`) que `memory/schema_v2.py` mide contra las alertas del propio episodio antes de guardarla; se recupera la señal y no la orden (`accion_sugerida` se guarda pero no entra al prompt); el credito es de cuatro ejes contra el episodio 0 de la semilla y se archiva lo que empeora cualquiera (`memory/store_v2.py`). Rejilla: 12 semillas × 2 episodios, ~0,8 M de tokens — **pide confirmacion antes de lanzarla**. Los modulos de la v1 (`schema.py`, `reflect.py`, `store.py`, `retrieve.py`) quedan intactos para que las corridas de la fase 4 se sigan leyendo
- Repetir una corrida: correr sobre semillas que ya tienen episodios **falla a propósito**; `--rehacer` borra sus JSONL y su memoria antes de correr (listo, fase 4)
- Comparar condiciones sin gastar API: `... --tabla --comparar base_reglas --prueba` (listo, fase 4). `--prueba` hace la permutación de signos emparejada por semilla de `eval/stats.py`; `--desde N` descarta los primeros N episodios de cada secuencia. **Con 5 semillas el p mínimo posible es 0,0625**, así que la rejilla de `PLAN.md` no puede dar un resultado significativo: hacen falta 6 o más (más episodios no sirven, el n son las semillas)
- Prueba del techo (diagnóstico, **no** una condición del estudio): `PYTHONPATH=src .venv/bin/python docs/sembrar_oraculo.py` siembra en `runs/techo_oraculo/memoria.sqlite` una lección escrita a mano por el experimentador (una por semilla), y luego `... --config configs/experiments/techo_oraculo.yaml` corre 6 semillas × 1 episodio con esa memoria congelada (~0,39 M de tokens, 8 min). Hace trampa a propósito: fija el límite superior. Corrida el 10-dic-2026, resultado en `docs/resultados.md` sección 6 — detección 3,83 turnos, a 1,8 del piso del entorno, así que el cuello de botella es la reflexión y no el defensor. El sembrador se niega a sobrescribir una memoria que ya existe
- Generalización: `... --config .../C_reflexion.yaml --retenidas 101 --retenidas 102` (listo, fase 4) evalúa la memoria entrenada en semillas nuevas sin escribir nada; sale en `runs/<nombre>_retenidas/`. Es el único camino en que la memoria cruza semillas y hay que pedirlo a mano

- El mini cyber range en Docker (`PLAN.md` fase 5, paso 3) esta **diseñado y no construido**: `docs/fase2_docker.md`. No hay ningun `Dockerfile` ni `docker-compose.yml` en el repositorio y no debe haberlo sin que el usuario lo pida. Si lo pide, lo primero es confirmar la lista de aislamiento de la seccion 1 de ese documento (red `internal: true`, cero puertos publicados, cero credenciales reales, cero CVE con exploit funcional, `NVIDIA_API_KEY` fuera de los contenedores, sin volumenes entre corridas). El documento recomienda **no** construirlo: la pregunta que justificaria el range se puede atacar mas barato metiendole ruido controlado a `observation.py`

## Cómo trabajar
- Explica en español las decisiones de diseño. Pide confirmación antes de cambios grandes (estructura, esquemas, métricas, dependencias).
- Nunca inventes resultados de experimentos: toda cifra sale de un JSONL en `runs/`.

## Skills del proyecto
- `correr-experimento-2v1`: al lanzar o repetir corridas de condiciones × semillas y armar tablas.
- `bucle-reflexion-defensor`: al tocar reflexión, memoria, recuperación o utilidad de lecciones.
- `guardia-alcance-defensivo`: antes de añadir acciones, vulnerabilidades o atacantes, para verificar que siguen siendo abstractos.
