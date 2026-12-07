"""Sonda 1: lista autoritativa de modelos y verificacion del interruptor de razonamiento."""
import json, os, httpx
import pathlib
from dotenv import load_dotenv
load_dotenv(pathlib.Path(__file__).resolve().parents[1] / ".env")
H = {"Authorization": f"Bearer {os.environ['NVIDIA_API_KEY']}", "Accept": "application/json"}
BASE = "https://integrate.api.nvidia.com/v1"

r = httpx.get(f"{BASE}/models", headers=H, timeout=60)
print(f"GET /v1/models -> HTTP {r.status_code}")
if r.status_code == 200:
    ids = sorted(m["id"] for m in r.json().get("data", []))
    print(f"modelos invocables con esta clave: {len(ids)}")
    for clave in ("nemotron-3.5", "embed", "rerank", "minimax"):
        hits = [i for i in ids if clave in i.lower()]
        print(f"\n  contiene '{clave}' ({len(hits)}):")
        for i in hits: print(f"    {i}")
else:
    print(r.text[:400])

print("\n" + "=" * 60)
MOD = "nvidia/nemotron-3.5-lightning-30b-a3b"
SYS = 'Responde SOLO con JSON: {"accion": ...}. accion en: investigar_host, aislar_host, no_hacer_nada.'
USR = "Turno 4. Alerta: ALERTA_LOGIN_FALLIDO en srv-db (x6)."

def probar(etiqueta, **extra):
    cuerpo = {"model": MOD, "temperature": 0.2, "max_tokens": 400, "stream": False,
              "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": USR}],
              "response_format": {"type": "json_object"}, **extra}
    r = httpx.post(f"{BASE}/chat/completions", json=cuerpo, headers=H, timeout=180)
    if r.status_code != 200:
        print(f"{etiqueta:38s} HTTP {r.status_code}: {r.text[:120]}"); return
    d = r.json(); el = d["choices"][0]; msg = el["message"]
    raz = len(msg.get("reasoning_content") or "")
    print(f"{etiqueta:38s} fin={el.get('finish_reason'):6s} salida={d['usage']['completion_tokens']:4d} "
          f"razon={raz:5d}ch content={'SI' if (msg.get('content') or '').strip() else 'VACIO'}")

print("Interruptor de razonamiento:")
probar("(control) sin parametro")
probar("thinking=false",        chat_template_kwargs={"thinking": False})
probar("enable_thinking=false", chat_template_kwargs={"enable_thinking": False})
probar("ambos=false",           chat_template_kwargs={"thinking": False, "enable_thinking": False})
probar("enable_thinking=true",  chat_template_kwargs={"enable_thinking": True})
