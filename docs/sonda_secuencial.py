"""Sonda 3: ritmo secuencial sostenido, que es como correran los episodios."""
import os, time, httpx
import pathlib
from dotenv import load_dotenv
load_dotenv(pathlib.Path(__file__).resolve().parents[1] / ".env")
H = {"Authorization": f"Bearer {os.environ['NVIDIA_API_KEY']}", "Accept": "application/json"}
URL = "https://integrate.api.nvidia.com/v1/chat/completions"
SYS = 'Responde SOLO con JSON: {"accion": ..., "objetivo": ...}. accion en: investigar_host, aislar_host, no_hacer_nada.'

cuerpo = lambda n: {"model": "nvidia/nemotron-3.5-lightning-30b-a3b", "max_tokens": 80,
    "temperature": 0.2, "response_format": {"type": "json_object"},
    "chat_template_kwargs": {"thinking": False, "enable_thinking": False},
    "messages": [{"role": "system", "content": SYS},
                 {"role": "user", "content": f"Turno {n}. Alerta: ALERTA_LOGIN_FALLIDO en srv-db (x{n})."}]}

t0 = time.monotonic(); ok = r429 = otros = 0; lat = []; salida = 0
for n in range(45):
    t1 = time.monotonic()
    r = httpx.post(URL, json=cuerpo(n), headers=H, timeout=90)
    lat.append(time.monotonic() - t1)
    if r.status_code == 200:
        ok += 1; salida += r.json()["usage"]["completion_tokens"]
    elif r.status_code == 429: r429 += 1
    else: otros += 1
tot = time.monotonic() - t0
lat.sort()
print(f"45 llamadas secuenciales sin limitador, sin pausas")
print(f"  ok={ok}  429={r429}  otros={otros}")
print(f"  tiempo total      : {tot:.1f}s  -> {45/tot*60:.1f} llamadas/minuto reales")
print(f"  latencia mediana  : {lat[len(lat)//2]:.2f}s   p90: {lat[int(len(lat)*0.9)]:.2f}s   max: {lat[-1]:.2f}s")
print(f"  tokens de salida  : {salida} en {ok} respuestas -> {salida/max(ok,1):.1f} por decision")
print(f"\nProyeccion fase 4 (10 000 llamadas secuenciales a este ritmo): {10000/(45/tot)/3600:.1f} horas")
