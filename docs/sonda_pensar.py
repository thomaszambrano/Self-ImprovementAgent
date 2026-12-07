"""Sonda: se puede apagar el razonamiento de nemotron-3.5-lightning?"""
import pathlib, sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))
from sandbox2v1.agents.llm_client import ClienteNVIDIA, cargar_config, modelo_de_rol

cli = ClienteNVIDIA(cargar_config())
MOD = modelo_de_rol("defensor")
SYS = ('Eres el defensor de una red simulada. Responde SOLO con JSON: '
       '{"accion": ..., "objetivo": ..., "razon": ...}. '
       'accion en: investigar_host, aislar_host, restaurar_host, bloquear_conexion, parchear_vuln, no_hacer_nada.')
USR = "Turno 4. Alertas: ALERTA_LOGIN_FALLIDO en srv-db (x6); CONEXION_SALIENTE_RARA desde pc-03."

def base(**extra):
    c = {"model": MOD, "temperature": 0.2, "max_tokens": 400, "top_p": 0.95, "stream": False,
         "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": USR}],
         "response_format": {"type": "json_object"}}
    c.update(extra); return c

pruebas = {
    "A sin cambios, 400 tok": base(),
    "B chat_template_kwargs thinking=false": base(chat_template_kwargs={"thinking": False}),
    "C /no_think en el system": base(messages=[{"role": "system", "content": "/no_think\n" + SYS},
                                               {"role": "user", "content": USR}]),
    "D sin cambios, 1500 tok": base(max_tokens=1500),
}
for etiqueta, cuerpo in pruebas.items():
    try:
        r = cli._pedir(f"{cli.base_url}/chat/completions", cuerpo)
        el = r["choices"][0]; msg = el["message"]; uso = r.get("usage", {})
        raz = msg.get("reasoning_content") or ""
        print(f"\n### {etiqueta}")
        print(f"  fin={el.get('finish_reason')} salida={uso.get('completion_tokens')} razonamiento={len(raz)}ch")
        print(f"  content={ (msg.get('content') or '').strip()[:220]!r}")
    except Exception as exc:
        print(f"\n### {etiqueta}\n  ERROR: {str(exc)[:220]}")
