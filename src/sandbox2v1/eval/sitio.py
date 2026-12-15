"""Sitio estatico publico del sandbox: portada, informe, tablas y episodios navegables.

Regla que manda sobre todo lo demas en este modulo: **se construye solo con lo que viaja
en el repositorio**. Nada de `runs/`, que esta en `.gitignore` y solo existe en el portatil
del experimentador, y nada de llamar a un modelo. Las fuentes son tres y se pueden
auditar:

- `docs/datos/episodios.csv`, una fila por episodio corrido, para las tablas y las curvas.
- `docs/datos/episodios_ejemplo/*.jsonl`, cuatro episodios enteros, para los visores.
- `docs/datos/agresividad_200.json`, la sonda de dificultad de la fase 1.

Mas un episodio que se corre aqui mismo con el defensor por reglas, que no gasta API y es
determinista por semilla, para las figuras de linea de tiempo y mapa de red.

Por eso el sitio se puede reconstruir en un clon limpio y la pagina publicada no puede
contener una cifra que no este respaldada en el repositorio.

Uso:  PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.sitio
      PYTHONPATH=src .venv/bin/python -m sandbox2v1.eval.sitio --salida /tmp/sitio
"""

from __future__ import annotations

import argparse
import html
import json
import shutil
from pathlib import Path

from ..env.network import RAIZ, cargar_escenario
from . import replay, report
from .export import metricas_de_csv
from .metrics import resumen
from .metrics import tabla as tabla_metricas
from .stats import comparar, pendiente_de_aprendizaje, tabla_pendientes
from .stats import tabla as tabla_stats

SALIDA_POR_DEFECTO = RAIZ / "sitio"
SONDA = RAIZ / "docs" / "datos" / "agresividad_200.json"
EJEMPLOS = RAIZ / "docs" / "datos" / "episodios_ejemplo"
REPO = "https://github.com/thomaszambrano/Self-ImprovementAgent"

# Los cuatro episodios navegables, en el orden en que cuentan algo. Los dos de C van
# seguidos a proposito: el 00 escribe la leccion al final y el 01 la recupera al empezar,
# que es el bucle entero del proyecto en dos pestanas.
EPISODIOS = [
    (
        "episodio-c-00.html",
        "C_reflexion/ep_0000_00.jsonl",
        "C \u00b7 episodio 0",
        "Primer episodio de la secuencia: la memoria está vacía. Al final el defensor "
        "escribe la lección.",
    ),
    (
        "episodio-c-01.html",
        "C_reflexion/ep_0000_01.jsonl",
        "C · episodio 1",
        "La misma semilla, un episodio después. Ahora arranca leyendo la lección que el "
        "anterior dejó escrita.",
    ),
    (
        "episodio-a.html",
        "A_sin_memoria/ep_0000.jsonl",
        "A · sin memoria",
        "El control: mismo defensor LLM, misma red, misma semilla, sin nada que recordar.",
    ),
    (
        "episodio-reglas.html",
        "base_reglas/ep_0000.jsonl",
        "Línea base por reglas",
        "El suelo: un defensor de reglas fijas, sin LLM. Dice si el modelo está jugando o "
        "adivinando.",
    ),
]

_ESTILO = """
:root{color-scheme:light;--tinta:#1d2433;--gris:#6b7280;--borde:#e9ebf2;--fondo:#fbfbfd;
 --acento:#5b57c7;--verde:#1f7a73;--ambar:#b45309}
*{box-sizing:border-box}
body{margin:0;background:var(--fondo);color:var(--tinta);
 font:400 16px/1.65 ui-sans-serif,system-ui,-apple-system,"Segoe UI",sans-serif;
 -webkit-font-smoothing:antialiased}
main{max-width:860px;margin:0 auto;padding:0 20px 88px}
a{color:var(--acento);text-decoration-thickness:1px;text-underline-offset:2px}
h1{font-size:34px;line-height:1.2;margin:0 0 10px;letter-spacing:-.02em}
h2{font-size:21px;margin:44px 0 14px;letter-spacing:-.01em}
h3{font-size:15px;margin:0 0 6px;letter-spacing:-.005em}
p{margin:0 0 14px}
.sub{color:var(--gris);font-size:15px;margin:0 0 4px}
header{padding:56px 0 0}
.etiqueta{display:inline-block;font-size:12px;letter-spacing:.08em;text-transform:uppercase;
 color:var(--gris);border:1px solid var(--borde);background:#fff;border-radius:999px;
 padding:3px 11px;margin:0 0 20px}
.tarjeta{background:#fff;border:1px solid var(--borde);border-radius:14px;padding:22px 24px;
 margin:0 0 18px}
.cifras{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:4px 22px;
 margin:0 0 4px}
.cifra{padding:12px 0}
.cifra b{display:block;font-size:27px;font-weight:600;letter-spacing:-.02em;line-height:1.15}
.cifra span{display:block;font-size:13px;color:var(--gris);margin-top:3px}
.rejilla{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:14px;
 margin:0 0 18px}
.rejilla.ancha{grid-template-columns:repeat(auto-fit,minmax(330px,1fr))}
.enlace-tarjeta{display:block;background:#fff;border:1px solid var(--borde);border-radius:14px;
 padding:18px 20px;text-decoration:none;color:inherit;transition:border-color .15s,transform .15s}
.enlace-tarjeta:hover{border-color:var(--acento);transform:translateY(-1px)}
.enlace-tarjeta p{font-size:13.5px;color:var(--gris);margin:0}
.enlace-tarjeta h3{color:var(--acento)}
pre{background:#fff;border:1px solid var(--borde);border-radius:12px;padding:16px;
 overflow-x:auto;font-size:12px;line-height:1.5;margin:0 0 16px}
code{background:#f3f4f8;padding:1px 5px;border-radius:4px;font-size:13.5px}
pre code{background:none;padding:0;font-size:inherit}
.nota{color:var(--gris);font-size:13.5px}
.aviso{border-left:3px solid var(--ambar);background:#fffbf3;border-radius:0 10px 10px 0;
 padding:14px 18px;margin:0 0 18px;font-size:14.5px}
footer{border-top:1px solid var(--borde);margin-top:56px;padding-top:22px;color:var(--gris);
 font-size:13.5px}
nav.migas{padding:22px 0 0;font-size:13.5px;color:var(--gris)}
table{border-collapse:collapse;width:100%;font-size:13.5px;margin:0 0 16px}
th,td{text-align:right;padding:7px 9px;border-bottom:1px solid var(--borde)}
th:first-child,td:first-child{text-align:left}
th{color:var(--gris);font-weight:600;font-size:12.5px}
@media (max-width:620px){h1{font-size:27px}.cifra b{font-size:23px}}
"""


def _esc(t: object) -> str:
    return html.escape(str(t), quote=True)


def _pagina(titulo: str, cuerpo: str, *, migas: str = "", ancho: bool = False) -> str:
    arriba = f'<nav class="migas">{migas}</nav>' if migas else ""
    # Las tablas del estudio son de ancho fijo y miden ~130 columnas: con el ancho de
    # lectura normal se cortan y hay que arrastrarlas de lado.
    extra = "<style>main{max-width:1080px}</style>" if ancho else ""
    return (
        '<!DOCTYPE html>\n<html lang="es"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{_esc(titulo)}</title>"
        '<meta name="description" content="Sandbox académico y defensivo: dos atacantes '
        'guionizados contra un defensor LLM que escribe una reflexión tras cada episodio '
        'y la recupera en el siguiente.">'
        f"<style>{_ESTILO}</style>{extra}</head><body>"
        f"<main>{arriba}{cuerpo}"
        "<footer>Proyecto académico y defensivo. Todo es simulado: las vulnerabilidades "
        "son ficticias (un identificador, una probabilidad y un efecto) y los agentes "
        "eligen de un catálogo cerrado. No hay exploits, payloads, comandos reales ni "
        "tráfico fuera del simulador."
        f'<br><br><a href="{REPO}">Código y datos en GitHub</a> · '
        'Esta página se genera con <code>-m sandbox2v1.eval.sitio</code> a partir del CSV '
        "y los episodios que viajan en el repositorio."
        "</footer></main></body></html>\n"
    )


# --- la figura del bucle -------------------------------------------------------------


def diagrama_del_bucle() -> str:
    """El bucle de reflexion dibujado a mano, que es lo que el proyecto pone a prueba.

    No lleva ninguna cifra: es el mecanismo, no un resultado. Por eso puede ser estatico
    sin romper la regla de que nada se dibuja sin episodios detras.
    """
    cajas = [
        (16, "Episodio", "dos atacantes contra el defensor, 40 turnos"),
        (216, "Reflexión", "el defensor lee lo que pasó y escribe una lección"),
        (416, "Memoria", "se guarda con su embedding, deduplicada"),
        (616, "Recuperación", "las k más parecidas entran al prompt siguiente"),
    ]
    piezas = []
    for x, titulo, pie in cajas:
        piezas.append(
            f'<rect x="{x}" y="34" width="168" height="74" rx="11" fill="#fff" '
            f'stroke="#e9ebf2"/>'
            f'<text x="{x + 16}" y="60" font-size="14" font-weight="600" fill="#1d2433" '
            f'font-family="ui-sans-serif,system-ui,sans-serif">{_esc(titulo)}</text>'
        )
        palabras, linea, lineas = pie.split(), "", []
        for p in palabras:
            if len(linea) + len(p) > 24:
                lineas.append(linea)
                linea = p
            else:
                linea = f"{linea} {p}".strip()
        lineas.append(linea)
        for i, l in enumerate(lineas[:3]):
            piezas.append(
                f'<text x="{x + 16}" y="{78 + i * 14}" font-size="11" fill="#6b7280" '
                f'font-family="ui-sans-serif,system-ui,sans-serif">{_esc(l)}</text>'
            )
    for x in (184, 384, 584):
        piezas.append(
            f'<path d="M{x} 71 L{x + 26} 71" stroke="#5b57c7" stroke-width="1.6" '
            f'marker-end="url(#pf)"/>'
        )
    # La vuelta: de la recuperacion al episodio siguiente, que es el unico tramo que la
    # condicion A no tiene.
    piezas.append(
        '<path d="M700 108 L700 136 Q700 146 690 146 L110 146 Q100 146 100 136 L100 112" '
        'stroke="#5b57c7" stroke-width="1.6" fill="none" stroke-dasharray="5 4" '
        'marker-end="url(#pf)"/>'
    )
    piezas.append(
        '<text x="400" y="164" font-size="11.5" fill="#5b57c7" text-anchor="middle" '
        'font-family="ui-sans-serif,system-ui,sans-serif">el episodio siguiente, misma '
        "semilla y misma red</text>"
    )
    return (
        '<svg viewBox="0 0 800 178" width="100%" role="img" aria-label="El bucle: '
        'episodio, reflexión, memoria, recuperación y vuelta al episodio siguiente">'
        '<defs><marker id="pf" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="5" '
        'markerHeight="5" orient="auto"><path d="M0 0 L10 5 L0 10 z" fill="#5b57c7"/>'
        "</marker></defs>" + "".join(piezas) + "</svg>"
    )


# --- las paginas ---------------------------------------------------------------------


def _cifra(valor: str, pie: str, color: str = "var(--tinta)") -> str:
    return f'<div class="cifra"><b style="color:{color}">{_esc(valor)}</b><span>{_esc(pie)}</span></div>'


def portada(datos: dict) -> str:
    """La portada. Cada cifra sale de `datos`, que viene del CSV, nunca escrita a mano."""
    c, b, techo = datos["C"], datos["B"], datos["techo"]
    pr = datos["principal"]
    fa = datos["falsas"]
    c2 = datos["c2"]
    enlaces = "".join(
        f'<a class="enlace-tarjeta" href="{archivo}"><h3>{_esc(titulo)} &rarr;</h3>'
        f"<p>{_esc(pie)}</p></a>"
        for archivo, _, titulo, pie in EPISODIOS
    )
    return _pagina(
        "Sandbox 2v1 · un defensor que escribe lo que aprendió",
        f"""
<header>
  <span class="etiqueta">investigación · todo simulado</span>
  <h1>Un defensor que escribe lo que aprendió<br>y vuelve a leerlo</h1>
  <p class="sub">Dos atacantes guionizados —uno sigiloso, uno ruidoso— contra un defensor
  LLM en una red simulada de diez hosts. Tras cada episodio el defensor escribe una
  reflexión, la guarda y la recupera en el siguiente.
  <strong>La pregunta era si eso mejora la defensa.</strong></p>
</header>

<h2>El resultado, corto: no</h2>
<div class="tarjeta">
  <div class="cifras">
    {_cifra(f"{c['principal']:.2f}", "turnos hasta detectar al sigiloso · con reflexión (C)", "var(--acento)")}
    {_cifra(f"{b['principal']:.2f}", "los mismos turnos · con memoria cruda (B)")}
    {_cifra(f"p = {pr:.3f}", "la prueba emparejada por semilla no las separa", "var(--gris)")}
  </div>
  <p class="nota">Reflexionar no detectó antes. Lo que sí cambió fue el gatillo: la
  reflexión dispara <strong>{c['falsos']:.1f} falsas alarmas por episodio contra
  {b['falsos']:.1f}</strong> de la memoria cruda, y esa diferencia sí aguanta la prueba
  (p = {fa:.3f}). Ninguna de las dos condiciones mejora a lo largo de los episodios.</p>
</div>

<div class="aviso"><strong>Lo interesante es el diagnóstico.</strong> Si en vez de dejar
que el modelo escriba la lección se le siembra una escrita a mano, la detección baja a
<strong>{techo:.2f} turnos</strong> —a menos de dos del piso del propio entorno—. El
defensor <em>sí</em> sabe usar una buena lección. El cuello de botella es escribirla.</div>

<h2>La segunda vuelta, y dónde se atascó</h2>
<p>Ese diagnóstico se llevó a una condición nueva. En vez de dejar que el defensor escriba
la lección en prosa, ahora tiene que escribir un <strong>patrón</strong> —de uno a tres
eslabones de «esta alerta, en esta subred, y luego esta otra, dentro de tantos turnos»— y
el patrón se mide contra las alertas del episodio antes de guardarse. Si no acierta más de
lo que acertaría disparar a bulto en las mismas subredes, se descarta y no se guarda nada.</p>
<div class="tarjeta">
  <div class="cifras">
    {_cifra(f"{c2['ep0']:.2f}", "turnos hasta detectar · episodio 0, sin memoria")}
    {_cifra(f"{c2['ep1']:.2f}", "los mismos turnos · episodio 1, con la lección", "var(--acento)")}
    {_cifra(f"{c2['con_leccion']} de {c2['semillas']}", "semillas cuyo patrón pasó el filtro", "var(--gris)")}
  </div>
  <p class="nota">El episodio 1 detecta <strong>más tarde</strong>, no antes
  (p = {c2['p']:.3f}). Y la razón está en la tercera cifra: en
  {c2['repetidas']} de las {c2['semillas']} semillas el modelo no escribió ningún patrón
  que pasara el filtro, así que el episodio 1 arrancó con la memoria vacía, su prompt salió
  idéntico al del episodio 0 y la caché le devolvió la traza entera. Esta vez la rejilla
  <em>sí</em> daba para detectar un efecto —el p más bajo alcanzable era
  {c2['p_minima']:.4f}—, así que es un cero de verdad y no un cero por falta de datos.</p>
</div>
<div class="aviso"><strong>El hallazgo no es que la idea falle, es dónde falla.</strong> Un
sondeo sobre los episodios ya corridos muestra que en casi todos <em>existe</em> un patrón
que pasaría el filtro; el modelo rara vez da con uno. La señal está ahí y es aprendible, y
lo que falla es escribirla. Los rechazos lo dicen con detalle: casi todos los patrones
describen el ruido de fondo, o nombran la subred donde vive el atacante en vez de lo que
hizo. El recuento de patrones rechazados sale de los registros de cada episodio y no del
CSV, así que vive en
<a href="{REPO}/blob/main/docs/resultados.md">el documento de resultados</a> y no en esta
página, donde cada cifra se recalcula al construirla.</div>

<h2>El bucle que se puso a prueba</h2>
<div class="tarjeta">{diagrama_del_bucle()}
  <p class="nota">Las tres condiciones comparten atacantes, red, semillas y presupuesto;
  lo único que cambia es ese tramo punteado. <strong>A</strong> no lo tiene.
  <strong>B</strong> arrastra el registro crudo del episodio anterior.
  <strong>C</strong> arrastra la reflexión. El defensor nunca ve el estado verdadero de la
  red: solo lo que le entrega la capa de telemetría.</p>
</div>

<h2>Mira un episodio por dentro</h2>
<p>Cuatro episodios reales, reproducidos turno a turno desde su registro: se ven las
alertas que llegan, lo que el defensor decide y lo que estaba pasando de verdad al mismo
tiempo. Se reproducen con la barra o con las flechas del teclado, y nada se recalcula al
abrirlos.</p>
<div class="rejilla ancha">{enlaces}</div>

<h2>Las cifras completas</h2>
<div class="rejilla ancha">
  <a class="enlace-tarjeta" href="tabla.html"><h3>Tabla del estudio &rarr;</h3>
  <p>Las seis condiciones, la prueba de permutación y las pendientes de aprendizaje,
  rehechas desde el CSV.</p></a>
  <a class="enlace-tarjeta" href="informe.html"><h3>Informe gráfico &rarr;</h3>
  <p>Curva de dificultad, línea de tiempo, mapa de red y curva de aprendizaje de A, B y
  C.</p></a>
</div>

<h2>Qué es y qué no es</h2>
<p>Es un sandbox académico y defensivo. Las vulnerabilidades son ficticias —un
identificador, una probabilidad de éxito y un efecto sobre el estado— y los dos atacantes
eligen de un catálogo cerrado de seis acciones abstractas. No hay exploits, payloads,
comandos reales ni tráfico fuera del simulador, y no los va a haber: es una condición de
diseño del proyecto, no una limitación pendiente.</p>
<p class="nota">{datos['n']} episodios corridos y {datos['tokens']:.1f} M de tokens de API
—{datos['n_archivada']} de esos episodios son una primera vuelta de C que quedó archivada
por un contador roto y no entra en ninguna cifra publicada, pero los tokens se gastaron
igual—. Cada cifra de esta página sale de
<a href="{REPO}/blob/main/docs/datos/episodios.csv">un CSV en el repositorio</a>, con el
sha256 de cada registro del que salió. Reconstruir la página entera desde un clon limpio
es un comando y no necesita clave de API.</p>
""",
    )


def bloque_de_c2(filas: list) -> str:
    """La fase 4b en la pagina de tablas: la unica comparacion valida es la de dentro."""
    d = _datos_de_c2(filas)
    return f"""
<h2>La fase 4b: la condición del patrón</h2>
<p>C2 cambia la forma de la lección: un patrón de uno a tres eslabones, medido contra las
alertas del propio episodio antes de guardarse. La rejilla es de {d['semillas']} semillas
× 2 episodios, que es lo que hace alcanzable un p por debajo de 0,001.</p>
<table>
  <thead><tr><th>Métrica</th><th>Episodio 0</th><th>Episodio 1</th><th>p</th>
  <th>p mínimo alcanzable</th></tr></thead>
  <tbody><tr><td>1ª detección del sigiloso (censurada en 40)</td>
  <td>{d['ep0']:.2f}</td><td>{d['ep1']:.2f}</td><td>{d['p']:.3f}</td>
  <td>{d['p_minima']:.4f}</td></tr></tbody>
</table>
<p class="nota"><strong>Por qué esta es la única comparación válida de C2.</strong> En la
tabla de arriba C2 parece ganar a C y a B en detección, pero esa lectura está confundida
por el número de episodios: C2 tiene 2 por semilla y C y B tienen 10. En
{d['repetidas']} de las {d['semillas']} semillas el patrón no pasó el filtro, así que el
episodio 1 arrancó sin memoria y repitió el episodio 0 entero —misma traza, mismos
tokens—; la media de C2 es por tanto, en la práctica, la de un defensor sin memoria.
Comparar eso con la media de una secuencia de diez episodios mide la longitud de la
secuencia, no la memoria. Emparejado episodio contra episodio dentro de la condición, el
efecto es nulo y de signo contrario al esperado.</p>
"""


def pagina_de_tablas(por_condicion: dict, datos: dict) -> str:
    resumenes = [resumen(f) for f in por_condicion.values()]
    for r, nombre in zip(resumenes, por_condicion):
        r["condicion"] = nombre

    comparables = {
        k: v
        for k, v in por_condicion.items()
        if k in ("C_reflexion", "B_memoria_cruda", "A_sin_memoria")
    }
    cmp_principal = comparar(comparables, "deteccion_sigiloso_censurada")
    cmp_falsas = comparar(comparables, "falsos_positivos")

    secuencias = {
        k: v for k, v in por_condicion.items() if len({m.indice_en_secuencia for m in v}) > 1
    }
    pendientes = tabla_pendientes(
        [
            pendiente_de_aprendizaje(f, "deteccion_sigiloso_censurada", condicion=k)
            for k, f in secuencias.items()
        ]
    )

    return _pagina(
        "Tabla del estudio · sandbox 2v1",
        f"""
<header><h1>La tabla del estudio</h1>
<p class="sub">Rehecha desde <code>docs/datos/episodios.csv</code>, {datos['n']} episodios.
Es el mismo resumen que da el runner leyendo los registros originales: hay una prueba que
compara los dos caminos y falla si se separan.</p></header>

<h2>Por condición</h2>
<pre><code>{_esc(tabla_metricas(resumenes))}</code></pre>
<p class="nota">La columna <code>sigiloso</code> es la métrica principal, preregistrada
antes de correr: turnos hasta la primera detección correcta del atacante sigiloso,
censurada en 40 cuando no ocurre, con el porcentaje censurado al lado. La desviación de
<code>compr</code> y <code>falsos+</code> es entre semillas, no entre episodios: los
episodios de una secuencia comparten memoria y no son independientes.</p>

<h2>La métrica principal</h2>
<pre><code>{_esc(tabla_stats(cmp_principal))}</code></pre>

<h2>Falsas alarmas</h2>
<pre><code>{_esc(tabla_stats(cmp_falsas))}</code></pre>
<p class="nota">Permutación de signos emparejada por semilla. Con seis semillas la p más
baja que la rejilla permite alcanzar es 0,031, así que ese valor es el suelo y no una
coincidencia: la columna <code>p_min</code> está para que ninguna p se lea sin saber qué
tan lejos podía llegar.</p>

<h2>Aprendizaje dentro de la secuencia</h2>
<pre><code>{_esc(pendientes)}</code></pre>
<p class="nota">Una recta por semilla y la media de esas pendientes, no una recta sobre
todos los episodios juntos. Si la memoria sirviera, la pendiente de C sería negativa.</p>
{bloque_de_c2(por_condicion["C2_patron"])}
<h2>Reproducirlo</h2>
<pre><code>git clone {REPO}
uv venv --python 3.11 &amp;&amp; uv pip install -e ".[dev]"
PYTHONPATH=src .venv/bin/python -m sandbox2v1.runner.episode \\
    --config configs/experiments/C_reflexion.yaml --tabla --desde-csv \\
    --comparar B_memoria_cruda --comparar A_sin_memoria --prueba</code></pre>
<p class="nota">Sin clave de API: <code>--desde-csv</code> lee el CSV commiteado en vez de
los registros, que pesan 16 MB y no viajan en el repositorio.</p>
""",
        migas='<a href="index.html">&larr; portada</a>',
        ancho=True,
    )


# --- construccion --------------------------------------------------------------------


#: Las columnas que describen lo que paso dentro de un episodio. Si los dos episodios de una
#: semilla coinciden en todas, es la misma traza: el episodio 1 no recibio leccion, su prompt
#: salio identico al del 0 y la cache por hash lo devolvio entero.
_IGUALDAD = (
    "turnos",
    "defensor_gana",
    "hosts_comprometidos",
    "falsos_positivos",
    "turno_deteccion",
    "tokens_entrada",
    "tokens_salida",
)


def _datos_de_c2(filas: list) -> dict:
    """Las cifras de la fase 4b, derivadas del CSV y no escritas a mano.

    La unica comparacion valida en C2 es dentro de la condicion —episodio 0 contra episodio
    1, emparejada por semilla—. Contra C o B esta confundida por el numero de episodios: C2
    tiene 2 por semilla y C y B tienen 10, y como casi ningun episodio 1 recibio leccion, la
    media de C2 es en la practica la de un defensor sin memoria.
    """
    por_ep = {i: [m for m in filas if m.indice_en_secuencia == i] for i in (0, 1)}
    cmp_ = comparar({"ep0": por_ep[0], "ep1": por_ep[1]}, "deteccion_sigiloso_censurada")[0]

    por_semilla: dict[int, dict[int, object]] = {}
    for m in filas:
        por_semilla.setdefault(m.semilla, {})[m.indice_en_secuencia] = m
    divergen = [
        s
        for s, eps in por_semilla.items()
        if len(eps) == 2
        and any(getattr(eps[0], c) != getattr(eps[1], c) for c in _IGUALDAD)
    ]
    return {
        "ep0": cmp_.media_a,
        "ep1": cmp_.media_b,
        "p": cmp_.p,
        "p_minima": cmp_.p_minima,
        "semillas": len(por_semilla),
        "con_leccion": len(divergen),
        "repetidas": len(por_semilla) - len(divergen),
    }


def _datos_de_portada(por_condicion: dict) -> dict:
    """Las cifras de la portada, todas calculadas del CSV en el momento de construir."""
    r = {k: resumen(v) for k, v in por_condicion.items()}
    comparables = {k: por_condicion[k] for k in ("C_reflexion", "B_memoria_cruda")}
    pr = comparar(comparables, "deteccion_sigiloso_censurada")[0]
    fa = comparar(comparables, "falsos_positivos")[0]
    # El total es de todo lo corrido, la primera vuelta de C incluida: quedo archivada
    # con el contador de credito roto y no entra en ninguna cifra publicada, pero los
    # tokens se gastaron igual y esconderlos abarataria el estudio a la vista.
    archivada = "C_reflexion_v1_contador_roto"
    return {
        "C": {
            "principal": r["C_reflexion"]["principal"]["media"],
            "falsos": r["C_reflexion"]["entre_semillas"]["falsos_positivos"]["media"],
        },
        "B": {
            "principal": r["B_memoria_cruda"]["principal"]["media"],
            "falsos": r["B_memoria_cruda"]["entre_semillas"]["falsos_positivos"]["media"],
        },
        "techo": r["techo_oraculo"]["principal"]["media"],
        "principal": pr.p,
        "falsas": fa.p,
        "n": sum(len(f) for f in por_condicion.values()),
        "tokens": sum(r[k]["tokens_entrada"] + r[k]["tokens_salida"] for k in r) / 1e6,
        "n_archivada": len(por_condicion[archivada]),
        "c2": _datos_de_c2(por_condicion["C2_patron"]),
    }


def construir(salida: Path = SALIDA_POR_DEFECTO) -> list[Path]:
    """Escribe el sitio entero y devuelve las paginas, portada primero."""
    if not SONDA.exists():
        raise SystemExit(f"falta {SONDA.relative_to(RAIZ)}: la sonda de dificultad de la fase 1")
    salida.mkdir(parents=True, exist_ok=True)
    escritas: list[Path] = []

    nombres = (
        "base_reglas",
        "A_sin_memoria",
        "B_memoria_cruda",
        "C_reflexion",
        "C_reflexion_v1_contador_roto",
        "C2_patron",
        "techo_oraculo",
    )
    por_condicion = {n: metricas_de_csv(n) for n in nombres}
    faltan = [n for n, f in por_condicion.items() if not f]
    if faltan:
        raise SystemExit(f"el CSV no trae {', '.join(faltan)}: reexporta con -m sandbox2v1.eval.export")

    destino = salida / "index.html"
    destino.write_text(portada(_datos_de_portada(por_condicion)), encoding="utf-8")
    escritas.append(destino)

    destino = salida / "tabla.html"
    destino.write_text(
        pagina_de_tablas(por_condicion, {"n": sum(len(f) for f in por_condicion.values())}),
        encoding="utf-8",
    )
    escritas.append(destino)

    # El informe grafico necesita un episodio concreto para la linea de tiempo y el mapa
    # de red. Se corre aqui con el defensor por reglas: no gasta API y la semilla lo hace
    # identico en cualquier maquina, asi que la figura publicada es reproducible.
    from ..agents.baseline_defenders import DefensorPorReglas
    from ..agents.scripted_attackers import preparar
    from ..env.engine import Motor

    base = cargar_escenario()
    esc, atacantes = preparar(base, 7, agresividad=1)
    episodio = Motor(esc, 7, atacantes, DefensorPorReglas(esc)).correr()

    lineas_base = []
    for nombre in ("base_reglas", "A_sin_memoria"):
        r = resumen(por_condicion[nombre])
        r["etiqueta"] = nombre
        lineas_base.append(r)
    aprendizaje = {
        n: por_condicion[n]
        for n in ("A_sin_memoria", "B_memoria_cruda", "C_reflexion")
        if len({m.indice_en_secuencia for m in por_condicion[n]}) > 1
    }
    destino = salida / "informe.html"
    pagina_informe = report.informe(
        json.loads(SONDA.read_text(encoding="utf-8")),
        episodio,
        esc,
        aprendizaje=aprendizaje or None,
        lineas_base=lineas_base,
    ).replace(
        "<body><main>",
        '<body><main><nav style="font-size:13.5px;margin-bottom:18px">'
        '<a href="index.html">&larr; portada</a></nav>',
    )
    # El subtitulo del informe dice de donde salieron las cifras y en el sitio no es
    # `runs/`: la copia publicada se arma del CSV, que es lo que el visitante puede abrir.
    pagina_informe = pagina_informe.replace(
        "generado desde runs/, sin cifras a mano",
        "generado desde docs/datos/, sin cifras a mano",
    )
    destino.write_text(pagina_informe, encoding="utf-8")
    escritas.append(destino)

    for archivo, relativo, _, _ in EPISODIOS:
        origen = EJEMPLOS / relativo
        if not origen.exists():
            raise SystemExit(f"falta el episodio de ejemplo {origen.relative_to(RAIZ)}")
        ep = replay.leer_episodio(origen)
        visor = replay.visor(ep, replay._escenario_de(ep["cabecera"]))
        destino = salida / archivo
        destino.write_text(
            visor.replace(
                "<body><main>",
                '<body><main><nav style="font-size:13.5px;margin-bottom:18px">'
                '<a href="index.html">&larr; portada</a></nav>',
            ),
            encoding="utf-8",
        )
        escritas.append(destino)

    return escritas


#: Lo que `--limpiar` no toca: el enlace con el proyecto de Vercel y el .gitignore que
#: mantiene la carpeta fuera del repositorio.
_NO_BORRAR = frozenset({".vercel", ".gitignore"})


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--salida", default=None, help="carpeta a escribir (por omision sitio/)")
    p.add_argument(
        "--limpiar",
        action="store_true",
        help="borra el contenido de la carpeta antes de escribir (respeta .vercel/)",
    )
    a = p.parse_args(argv)
    salida = Path(a.salida) if a.salida else SALIDA_POR_DEFECTO
    if a.limpiar and salida.exists():
        # Borrar la carpeta entera se lleva por delante `.vercel/`, que es lo que la
        # enlaza con el proyecto de Vercel. Sin ese enlace, `vercel deploy --prod`
        # no falla: crea un proyecto nuevo con otra URL y la pagina publicada se
        # queda vieja sin que nadie se entere. Paso una vez; de ahi este rodeo.
        for hijo in salida.iterdir():
            if hijo.name in _NO_BORRAR:
                continue
            shutil.rmtree(hijo) if hijo.is_dir() else hijo.unlink()
    paginas = construir(salida)
    total = sum(x.stat().st_size for x in paginas)
    corto = salida.relative_to(RAIZ) if salida.is_relative_to(RAIZ) else salida
    print(f"{corto}/ · {len(paginas)} paginas, {total / 1024:.0f} KB, sin API ni runs/")
    for x in paginas:
        print(f"  {x.name:22s} {x.stat().st_size / 1024:6.0f} KB")


if __name__ == "__main__":  # pragma: no cover
    main()
