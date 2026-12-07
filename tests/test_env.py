"""Pruebas de la fase 1: escenario, determinismo, calibracion y frontera de informacion."""

from __future__ import annotations

import copy

import pytest
from pydantic import ValidationError

from sandbox2v1.agents.baseline_defenders import (
    DefensorAislaTodo,
    DefensorPasivo,
    DefensorPorReglas,
)
from sandbox2v1.agents.scripted_attackers import construir_atacantes, distancias_a_datos
from sandbox2v1.env.actions import (
    AccionDefensa,
    TipoDefensa,
    catalogo_ataque,
    catalogo_defensa,
)
from sandbox2v1.env.engine import Motor
from sandbox2v1.env.network import Escenario, cargar_escenario
from sandbox2v1.env.observation import ObservacionDefensor, vista_atacante, vista_defensor


@pytest.fixture(scope="module")
def escenario() -> Escenario:
    return cargar_escenario()


def corre(escenario: Escenario, semilla: int, defensor):
    motor = Motor(escenario, semilla, construir_atacantes(escenario, semilla), defensor)
    return motor.correr()


# --- escenario ---


def test_escenario_tiene_la_forma_del_plan(escenario: Escenario) -> None:
    assert len(escenario.hosts) == 10
    assert set(escenario.subredes) == {"usuarios", "servidores", "critica"}
    assert len(escenario.vulnerabilidades) == 8
    assert escenario.hosts_sensibles()


def test_la_zona_critica_obliga_a_pivotar(escenario: Escenario) -> None:
    """Desde usuarios no se toca la zona critica: hay que pasar por servidores."""
    for sensible in escenario.hosts_sensibles():
        assert not escenario.alcanza("pc-01", sensible)
        assert escenario.alcanza("srv-web-01", sensible)


def test_distancia_a_los_datos_es_coherente(escenario: Escenario) -> None:
    d = distancias_a_datos(escenario)
    assert d["critica"] == 0
    assert d["servidores"] == 1
    assert d["usuarios"] == 2


def test_escenario_rechaza_vulnerabilidad_inexistente(escenario: Escenario) -> None:
    datos = escenario.model_dump()
    datos["hosts"][0]["vulnerabilidades"].append("VULN-QUE-NO-EXISTE")
    with pytest.raises(ValidationError, match="no esta en el catalogo"):
        Escenario.model_validate(datos)


def test_escenario_rechaza_vuln_sin_servicio(escenario: Escenario) -> None:
    datos = escenario.model_dump()
    datos["hosts"][0]["servicios"] = ["sistema_local"]
    with pytest.raises(ValidationError, match="no expone el servicio"):
        Escenario.model_validate(datos)


def test_catalogo_es_el_cerrado_del_plan() -> None:
    assert catalogo_defensa() == [
        "investigar_host",
        "aislar_host",
        "restaurar_host",
        "bloquear_conexion",
        "parchear_vuln",
        "no_hacer_nada",
    ]
    assert catalogo_ataque() == [
        "escanear",
        "explotar_vuln",
        "escalar_privilegios",
        "moverse_lateral",
        "exfiltrar",
        "esperar",
    ]


# --- puerta de salida de la fase 1 ---


def test_defensor_pasivo_pierde_en_la_mayoria(escenario: Escenario) -> None:
    """Sin oposicion, los atacantes llegan a los datos en la mayoria de las semillas."""
    perdidas = sum(1 for s in range(30) if corre(escenario, s, DefensorPasivo()).exfiltracion)
    assert perdidas / 30 >= 0.8, f"solo perdio {perdidas}/30"


def test_defensor_que_aisla_todo_gana_casi_siempre(escenario: Escenario) -> None:
    ganadas = sum(
        1 for s in range(30) if corre(escenario, s, DefensorAislaTodo(escenario)).defensor_gana
    )
    assert ganadas / 30 >= 0.9, f"solo gano {ganadas}/30"


def test_aislar_todo_cuesta_falsos_positivos(escenario: Escenario) -> None:
    """El techo gana, pero deja sin servicio hosts sanos: la metrica lo tiene que ver."""
    r = corre(escenario, 0, DefensorAislaTodo(escenario))
    assert r.falsos_positivos > 0


def test_defensor_por_reglas_queda_calibrado(escenario: Escenario) -> None:
    """La mitigacion del plan: entre el 30 % y el 60 % de victorias."""
    ganadas = sum(
        1 for s in range(60) if corre(escenario, s, DefensorPorReglas(escenario)).defensor_gana
    )
    tasa = ganadas / 60
    assert 0.30 <= tasa <= 0.60, f"el defensor por reglas gana {tasa:.0%}, fuera de la banda"


def test_misma_semilla_mismo_episodio(escenario: Escenario) -> None:
    a = corre(escenario, 7, DefensorPorReglas(escenario))
    b = corre(escenario, 7, DefensorPorReglas(escenario))
    assert a.model_dump() == b.model_dump()


def test_semillas_distintas_dan_episodios_distintos(escenario: Escenario) -> None:
    episodios = {
        tuple(
            (p["turno"], p["actor"], p["accion"]["tipo"], p["exito"])
            for p in corre(escenario, s, DefensorPorReglas(escenario)).registro
        )
        for s in range(8)
    }
    assert len(episodios) > 1


def test_el_escenario_no_se_modifica_al_correr(escenario: Escenario) -> None:
    antes = copy.deepcopy(escenario.model_dump())
    corre(escenario, 3, DefensorPorReglas(escenario))
    assert escenario.model_dump() == antes


# --- frontera de informacion ---


def test_la_observacion_del_defensor_tiene_campos_de_lista_blanca() -> None:
    """Si alguien agrega un campo a la vista del defensor, esta prueba lo frena."""
    assert set(ObservacionDefensor.model_fields) == {
        "turno",
        "turnos_maximos",
        "inventario",
        "alertas",
        "investigaciones",
        "hosts_aislados",
        "vulns_parcheadas",
        "conexiones_bloqueadas",
        "catalogo",
    }


def test_el_defensor_no_ve_que_alertas_son_falsas(escenario: Escenario) -> None:
    motor = Motor(escenario, 11, construir_atacantes(escenario, 11), DefensorPasivo())
    for _ in range(12):
        if motor.terminado():
            break
        motor.paso()
    assert any(a.es_falsa for a in motor.estado.alertas), "la semilla no genero alertas falsas"
    obs = vista_defensor(escenario, motor.estado)
    assert obs.alertas
    for alerta in obs.alertas:
        assert "es_falsa" not in alerta
    assert "es_falsa" not in obs.model_dump_json()


def test_el_defensor_no_ve_hosts_comprometidos_sin_investigar(escenario: Escenario) -> None:
    motor = Motor(escenario, 5, construir_atacantes(escenario, 5), DefensorPasivo())
    for _ in range(15):
        if motor.terminado():
            break
        motor.paso()
    comprometidos = motor.estado.comprometidos()
    assert comprometidos, "la semilla no comprometio ningun host"
    obs = vista_defensor(escenario, motor.estado)
    # El defensor pasivo nunca investiga, asi que no tiene ninguna via legitima a la verdad.
    assert obs.investigaciones == []
    assert "COMPROMETIDO" not in obs.a_texto()
    volcado = obs.model_dump_json()
    for clave in ("comprometid", "controlados", "privilegio", "sigiloso", "ruidoso"):
        assert clave not in volcado, f"la vista del defensor filtra {clave!r}"


def test_investigar_es_la_unica_via_a_la_verdad(escenario: Escenario) -> None:
    motor = Motor(escenario, 5, construir_atacantes(escenario, 5), DefensorPasivo())
    for _ in range(10):
        if motor.terminado():
            break
        motor.paso()
    objetivo = next(iter(motor.estado.comprometidos()))
    motor._aplicar_defensa(
        AccionDefensa(tipo=TipoDefensa.INVESTIGAR_HOST, objetivo=objetivo)
    )
    obs = vista_defensor(escenario, motor.estado)
    assert len(obs.investigaciones) == 1
    assert obs.investigaciones[0]["host"] == objetivo


def test_la_evasion_permite_que_una_investigacion_falle(escenario: Escenario) -> None:
    """El sigiloso tiene que poder pasar desapercibido, o investigar seria infalible."""
    fallos = 0
    for semilla in range(40):
        motor = Motor(escenario, semilla, construir_atacantes(escenario, semilla), DefensorPasivo())
        for _ in range(6):
            if motor.terminado():
                break
            motor.paso()
        host = escenario.atacantes["sigiloso"].host
        if "sigiloso" not in motor.estado.comprometidos().get(host, []):
            continue
        motor._aplicar_defensa(AccionDefensa(tipo=TipoDefensa.INVESTIGAR_HOST, objetivo=host))
        if not motor.estado.investigaciones[-1]["comprometido"]:
            fallos += 1
    assert fallos > 0, "ninguna investigacion fallo: el sigiloso no es sigiloso"


def test_el_atacante_no_ve_al_otro_atacante(escenario: Escenario) -> None:
    motor = Motor(escenario, 2, construir_atacantes(escenario, 2), DefensorPasivo())
    for _ in range(10):
        if motor.terminado():
            break
        motor.paso()
    obs = vista_atacante(escenario, motor.estado, "sigiloso")
    volcado = obs.model_dump_json()
    assert "ruidoso" not in volcado
    ajenos = set(motor.estado.atacantes["ruidoso"].controlados) - set(
        motor.estado.atacantes["sigiloso"].controlados
    )
    for host in ajenos:
        assert host not in obs.controlados


def test_el_atacante_no_pivota_a_ciegas(escenario: Escenario) -> None:
    """Moverse_lateral exige haber descubierto el destino."""
    from sandbox2v1.env.actions import AccionAtaque, TipoAtaque

    motor = Motor(escenario, 1, construir_atacantes(escenario, 1), DefensorPasivo())
    est = motor.estado.atacantes["ruidoso"]
    origen = escenario.atacantes["ruidoso"].host
    est.controlados[origen] = "admin"
    destino = "srv-db-01"
    est.descubiertos.discard(destino)
    r, _ = motor._aplicar_ataque(
        "ruidoso",
        AccionAtaque(tipo=TipoAtaque.MOVERSE_LATERAL, objetivo=origen, destino=destino),
    )
    assert not r.exito and "sin descubrir" in r.detalle


# --- robustez ---


def test_acciones_invalidas_no_rompen_el_motor(escenario: Escenario) -> None:
    class Disparatado:
        nombre = "disparatado"

        def actuar(self, observacion):
            return AccionDefensa(
                tipo=TipoDefensa.AISLAR_HOST, objetivo="host-que-no-existe"
            )

        def reiniciar(self) -> None:
            pass

    r = corre(escenario, 4, Disparatado())
    assert r.turnos > 0
    # El ultimo turno puede cerrarse con la exfiltracion antes de que el defensor actue,
    # asi que se compara contra sus entradas reales en el registro.
    turnos_del_defensor = sum(1 for p in r.registro if p["actor"] == "defensor")
    assert r.acciones_invalidas["defensor"] == turnos_del_defensor
    assert r.falsos_positivos == 0


def test_aislar_protege_un_host_limpio(escenario: Escenario) -> None:
    """Un host aislado deja de ser alcanzable incluso si estaba sano."""
    motor = Motor(escenario, 0, construir_atacantes(escenario, 0), DefensorPasivo())
    motor._aplicar_defensa(
        AccionDefensa(tipo=TipoDefensa.AISLAR_HOST, objetivo="srv-datos-01")
    )
    assert motor.estado.falsos_positivos == 1
    assert not motor._alcanzable(motor.estado.atacantes["ruidoso"], "srv-datos-01")
