"""El sitio publico: que se construya sin `runs/`, sin API, y sin cifras a mano.

Lo que estas pruebas cuidan es una sola cosa, que es la que hace peligroso publicar: que
la pagina diga algo que los datos del repositorio no respaldan. Por eso las cifras de la
portada se vuelven a calcular aqui desde el CSV y se buscan en el HTML, en vez de
comprobar que la pagina "tiene un numero".
"""

from __future__ import annotations

import re

import pytest

from sandbox2v1.eval import sitio
from sandbox2v1.eval.export import CSV
from sandbox2v1.eval.metrics import resumen
from sandbox2v1.eval.stats import comparar

pytestmark = pytest.mark.skipif(
    not CSV.exists(), reason=f"falta {CSV}: reexporta con -m sandbox2v1.eval.export"
)


@pytest.fixture(scope="module")
def construido(tmp_path_factory) -> dict[str, str]:
    """Construye el sitio entero una vez y devuelve {nombre: html}."""
    destino = tmp_path_factory.mktemp("sitio")
    paginas = sitio.construir(destino)
    return {p.name: p.read_text(encoding="utf-8") for p in paginas}


def test_el_sitio_se_construye_entero(construido):
    esperadas = {"index.html", "tabla.html", "informe.html"} | {e[0] for e in sitio.EPISODIOS}
    assert esperadas <= set(construido)
    for nombre, html in construido.items():
        assert html.startswith("<!DOCTYPE html>"), nombre
        assert html.rstrip().endswith("</html>"), nombre


def test_las_cifras_de_la_portada_salen_del_csv(construido):
    """Si una cifra de la portada deja de coincidir con el CSV, esto falla.

    Es la prueba que justifica publicar: nadie puede escribir a mano un resultado mas
    favorable en la pagina sin que el CSV lo respalde.
    """
    from sandbox2v1.eval.export import metricas_de_csv

    por_condicion = {
        n: metricas_de_csv(n)
        for n in ("C_reflexion", "B_memoria_cruda", "techo_oraculo")
    }
    r = {k: resumen(v) for k, v in por_condicion.items()}
    pareja = {k: por_condicion[k] for k in ("C_reflexion", "B_memoria_cruda")}

    portada = construido["index.html"]
    assert f"{r['C_reflexion']['principal']['media']:.2f}" in portada
    assert f"{r['B_memoria_cruda']['principal']['media']:.2f}" in portada
    assert f"{r['techo_oraculo']['principal']['media']:.2f}" in portada
    for metrica in ("deteccion_sigiloso_censurada", "falsos_positivos"):
        p = comparar(pareja, metrica)[0].p
        assert f"{p:.3f}" in portada, metrica


def test_ninguna_pagina_filtra_claves_ni_rutas_del_portatil(construido):
    """Lo que se publica sale de este portatil: nada de claves ni de /Users/."""
    prohibido = re.compile(r"nvapi-|sk-[A-Za-z0-9]|Bearer |/Users/|/home/|NVIDIA_API_KEY")
    for nombre, html in construido.items():
        encontrado = prohibido.search(html)
        assert encontrado is None, f"{nombre}: {encontrado.group(0) if encontrado else ''}"


def test_las_paginas_son_autocontenidas(construido):
    """Sin CDN, sin fuentes remotas y sin analitica: se abren con el wifi apagado.

    Los unicos enlaces que salen del sitio apuntan al repositorio, y estan a la vista.
    """
    for nombre, html in construido.items():
        for url in re.findall(r'(?:src|href)="(https?://[^"]+)"', html):
            assert url.startswith(sitio.REPO), f"{nombre} apunta fuera: {url}"
        assert "<script src=" not in html, nombre


def test_los_enlaces_internos_existen(construido):
    for nombre, html in construido.items():
        for destino in re.findall(r'href="(?!https?:|#)([^"]+)"', html):
            assert destino in construido, f"{nombre} enlaza a {destino}, que no se escribe"


def test_la_portada_enlaza_los_cuatro_episodios(construido):
    portada = construido["index.html"]
    for archivo, _, titulo, _ in sitio.EPISODIOS:
        assert f'href="{archivo}"' in portada
        assert titulo in portada


def test_el_visor_publicado_sigue_siendo_jugable(construido):
    """El episodio no es una captura: lleva su registro dentro y los mandos del visor."""
    html = construido["episodio-c-01.html"]
    assert "window.__EPISODIO__" in html
    assert 'id="rp-barra"' in html and 'id="rp-play"' in html


def test_el_informe_no_dice_que_sale_de_runs(construido):
    """`runs/` no viaja en el repositorio: la copia publicada se arma del CSV."""
    assert "generado desde runs/" not in construido["informe.html"]
    assert "docs/datos/" in construido["informe.html"]


def test_las_cifras_de_c2_en_el_sitio_salen_del_csv(construido):
    """Como la prueba de la portada, pero para la fase 4b.

    Las tres cifras que publican la portada y la pagina de tablas —las dos medias del
    episodio 0 y el 1, y el p emparejado— se recalculan aqui desde el CSV. Si el HTML dice
    otra cosa, una de las dos esta mal.
    """
    from sandbox2v1.eval.export import metricas_de_csv

    filas = metricas_de_csv("C2_patron")
    por_ep = {i: [m for m in filas if m.indice_en_secuencia == i] for i in (0, 1)}
    c = comparar({"ep0": por_ep[0], "ep1": por_ep[1]}, "deteccion_sigiloso_censurada")[0]
    for pagina in ("index.html", "tabla.html"):
        html = construido[pagina]
        assert f"{c.media_a:.2f}" in html, pagina
        assert f"{c.media_b:.2f}" in html, pagina
        assert f"{c.p:.3f}" in html, pagina
        assert f"{c.p_minima:.4f}" in html, pagina


def test_el_sitio_no_publica_c2_como_si_le_ganara_a_las_otras(construido):
    """El guardia contra la lectura facil de la tabla.

    C2 sale en la tabla por condicion con la mejor deteccion de todas, y esa cifra esta
    confundida por el numero de episodios. La pagina tiene que decirlo donde se ve la
    tabla, no solo en el documento de resultados.
    """
    html = construido["tabla.html"]
    assert "confundida" in html
    assert "2 por semilla" in html and "10" in html


def test_limpiar_no_se_lleva_el_enlace_con_vercel(tmp_path):
    """`--limpiar` borraba la carpeta entera, `.vercel/` incluido.

    Sin ese enlace `vercel deploy --prod` no falla: crea un proyecto nuevo con otra URL y
    deja la pagina publicada vieja sin avisar. Paso una vez el 15-dic-2026.
    """
    salida = tmp_path / "sitio"
    salida.mkdir()
    (salida / ".vercel").mkdir()
    (salida / ".vercel" / "project.json").write_text('{"projectName":"sandbox-2v1"}')
    (salida / ".gitignore").write_text("*\n")
    (salida / "viejo.html").write_text("sobra")
    (salida / "restos").mkdir()

    sitio.main(["--salida", str(salida), "--limpiar"])

    assert (salida / ".vercel" / "project.json").exists(), "se perdio el enlace con Vercel"
    assert (salida / ".gitignore").exists()
    assert not (salida / "viejo.html").exists(), "no limpio lo que sobraba"
    assert not (salida / "restos").exists()
    assert (salida / "index.html").exists()
