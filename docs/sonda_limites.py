"""Sonda 2: lista completa, embed, rerank y limite real de llamadas por minuto."""
import json, os, time, httpx
from concurrent.futures import ThreadPoolExecutor
import pathlib
from dotenv import load_dotenv
load_dotenv(pathlib.Path(__file__).resolve().parents[1] / ".env")
H = {"Authorization": f"Bearer {os.environ['NVIDIA_API_KEY']}", "Accept": "application/json"}
BASE = "https://integrate.api.nvidia.com/v1"

print("=== los 32 modelos invocables ===")
ids = sorted(m["id"] for m in httpx.get(f"{BASE}/models", headers=H, timeout=60).json()["data"])
for i in ids: print(" ", i)

print("\n=== embeddings ===")
r = httpx.post(f"{BASE}/embeddings", headers=H, timeout=120, json={
    "model": "nvidia/nemotron-3.5-embed-8b", "input": ["srv-db con logins fallidos"],
    "input_type": "passage", "encoding_format": "float", "truncate": "END"})
print(f"HTTP {r.status_code}", f"dim={len(r.json()['data'][0]['embedding'])}" if r.status_code == 200 else r.text[:200])

print("\n=== reranking (otro host) ===")
for mod in ("nemotron-3.5-rerank-8b", "nemotron-3.5-rerank-1b", "llama-3_2-nv-rerankqa-1b-v2"):
    url = f"https://ai.api.nvidia.com/v1/retrieval/nvidia/{mod}/reranking"
    try:
        r = httpx.post(url, headers=H, timeout=120, json={
            "model": f"nvidia/{mod}", "query": {"text": "logins fallidos en srv-db"},
            "passages": [{"text": "aislar hosts de usuarios"}, {"text": "investigar srv-db primero"}]})
        print(f"  {mod:30s} HTTP {r.status_code} {str(r.json())[:130] if r.status_code==200 else r.text[:130]}")
    except Exception as e:
        print(f"  {mod:30s} ERROR {str(e)[:120]}")

print("\n=== limite de llamadas por minuto (rafaga, max_tokens=1) ===")
cuerpo = {"model": "nvidia/nemotron-3.5-lightning-30b-a3b", "max_tokens": 1, "temperature": 0.2,
          "messages": [{"role": "user", "content": "ok"}],
          "chat_template_kwargs": {"thinking": False, "enable_thinking": False}}
t0 = time.monotonic()
def una(n):
    try:
        r = httpx.post(f"{BASE}/chat/completions", json=cuerpo, headers=H, timeout=60)
        return (n, r.status_code, round(time.monotonic() - t0, 2),
                r.headers.get("retry-after") or r.headers.get("x-ratelimit-limit-requests") or "")
    except Exception as e:
        return (n, type(e).__name__, round(time.monotonic() - t0, 2), "")
with ThreadPoolExecutor(max_workers=12) as ex:
    res = list(ex.map(una, range(90)))
ok = [r for r in res if r[1] == 200]
err = [r for r in res if r[1] != 200]
print(f"  enviadas=90  ok={len(ok)}  fallidas={len(err)}  tiempo total={round(time.monotonic()-t0,1)}s")
if err:
    for r in err[:6]: print(f"    #{r[0]} -> {r[1]} a los {r[2]}s  cabecera={r[3]!r}")
    print(f"  primer fallo a los {min(r[2] for r in err)}s tras {len([o for o in ok if o[2] < min(r[2] for r in err)])} exitos")
else:
    print("  ningun 429: el limite esta por encima de 90 llamadas en ese lapso")
