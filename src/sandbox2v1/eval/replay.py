"""Reproduccion animada de un episodio: la red como grafo, las acciones como pulsos.

La idea visual esta tomada de las animaciones de activacion de una red neuronal, porque
la estructura aqui es la misma: las subredes son capas en el orden real del ataque
(usuarios -> servidores -> critica), los hosts son nodos, las conexiones alcanzables son
aristas y cada accion es un pulso que viaja por una de ellas. Un host comprometido se
"enciende"; uno aislado queda con anillo.

Lo que esto **no** es: una simulacion en el navegador. Todo sale del JSONL ya grabado.
El visor no tira un solo dado ni recalcula un solo efecto, asi que lo que se ve es
exactamente lo que paso en esa semilla y no una version plausible de ello.

Las dos columnas de la vista son la frontera de informacion, que es la pieza central del
proyecto: a la izquierda la verdad (quien controla que), a la derecha solo lo que el
defensor recibio. Los hosts comprometidos que no estan en la vista del defensor se marcan
como punto ciego, y ese numero es el que explica por que pierde cuando pierde.

Un episodio corrido antes de que existiera la linea `estado` en el JSONL se reproduce
igual, pero solo con la capa de acciones: sin fotos no se puede dibujar el estado sin
inventarlo, y antes que dibujar algo inventado el visor lo dice.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from ..env.network import Escenario, cargar_escenario
from .report import _esc, pagina

RAIZ = Path(__file__).resolve().parents[3]
DIR_RUNS = RAIZ / "runs"

#: Severidad -> opacidad del halo de alerta en la vista del defensor.
PESO_SEVERIDAD = {"baja": 0.25, "media": 0.55, "alta": 0.9}

ACTORES = {
    "sigiloso": "#5b57c7",
    "ruidoso": "#c25a3a",
    "defensor": "#1f7a73",
}


def leer_episodio(ruta: Path) -> dict:
    """Separa el JSONL en sus cuatro clases de linea. No interpreta nada todavia."""
    cabecera: dict = {}
    turnos: list[dict] = []
    estados: list[dict] = []
    metricas: dict = {}
    with ruta.open(encoding="utf-8") as f:
        for linea in f:
            linea = linea.strip()
            if not linea:
                continue
            d = json.loads(linea)
            tipo = d.get("tipo")
            if tipo == "cabecera":
                cabecera = d
            elif tipo == "turno":
                turnos.append(d)
            elif tipo == "estado":
                estados.append(d)
            elif tipo == "metricas":
                metricas = d
    if not cabecera:
        raise ValueError(f"{ruta} no tiene linea de cabecera: no es un episodio valido")
    return {"cabecera": cabecera, "turnos": turnos, "estados": estados, "metricas": metricas}


def disposicion(escenario: Escenario) -> dict:
    """Coloca las subredes en capas y los hosts dentro de cada capa.

    La profundidad de una capa es su distancia, en saltos de alcance, desde donde los
    atacantes entran de verdad (`escenario.atacantes[*].host`). Es la unica ordenacion
    que hace que el movimiento lateral se lea siempre de izquierda a derecha: el alcance
    entre subredes es casi simetrico, asi que mirarlo sin un origen no distingue ida de
    vuelta. Una subred que nadie alcanza desde la entrada queda al final.
    """
    subredes = escenario.subredes
    entrada = {escenario.host(a.host).subred for a in escenario.atacantes.values()}
    profundidad = {sid: 0 for sid in entrada}
    frontera = list(entrada)
    while frontera:
        siguiente = []
        for sid in frontera:
            for destino in subredes[sid].alcanza:
                if destino not in profundidad:
                    profundidad[destino] = profundidad[sid] + 1
                    siguiente.append(destino)
        frontera = siguiente
    inalcanzable = 1 + max(profundidad.values(), default=0)
    for sid in subredes:  # sin camino desde la entrada: al fondo, no se pierde
        profundidad.setdefault(sid, inalcanzable)

    capas: dict[int, list[str]] = {}
    for sid in sorted(subredes, key=lambda s: (profundidad[s], s)):
        capas.setdefault(profundidad[sid], []).append(sid)

    ancho_capa = 260
    alto_nodo = 54
    nodos: dict[str, dict] = {}
    for i, nivel in enumerate(sorted(capas)):
        x = 90 + i * ancho_capa
        hosts_nivel = [h for sid in capas[nivel] for h in escenario.hosts if h.subred == sid]
        for j, h in enumerate(hosts_nivel):
            nodos[h.id] = {
                "id": h.id,
                "subred": h.subred,
                "x": x,
                "y": 86 + j * alto_nodo,
                "sensible": h.datos_sensibles,
                "servicios": h.servicios,
                "vulns": h.vulnerabilidades,
            }

    aristas = []
    for s in subredes.values():
        for destino in s.alcanza:
            if destino == s.id:
                continue
            for a in (h for h in escenario.hosts if h.subred == s.id):
                for b in (h for h in escenario.hosts if h.subred == destino):
                    aristas.append([a.id, b.id])

    etiquetas = [
        {"nombre": sid, "x": 90 + i * ancho_capa}
        for i, nivel in enumerate(sorted(capas))
        for sid in capas[nivel]
    ]
    hosts_por_capa = max(
        sum(1 for h in escenario.hosts if h.subred in capas[n]) for n in capas
    )
    alto = 72 + alto_nodo * hosts_por_capa
    return {
        "nodos": nodos,
        "aristas": aristas,
        "capas": etiquetas,
        "ancho": 90 + len(capas) * ancho_capa,
        "alto": max(alto, 260),
    }


def guion(episodio: dict, escenario: Escenario) -> dict:
    """Arma el guion turno a turno que consume el visor.

    Cada turno lleva sus acciones (con la razon que dio el agente) y, si el episodio las
    grabo, la foto del estado. Nada se deduce: lo que no esta en el archivo sale como
    desconocido y el visor lo dice en pantalla.
    """
    por_turno: dict[int, dict] = {}
    for e in episodio["turnos"]:
        t = por_turno.setdefault(e["turno"], {"turno": e["turno"], "acciones": [], "estado": None})
        t["acciones"].append(
            {
                "actor": e["actor"],
                "tipo": e["accion"]["tipo"],
                "objetivo": e["accion"].get("objetivo"),
                "destino": e["accion"].get("destino"),
                "vuln": e["accion"].get("vulnerabilidad"),
                "razon": (e["accion"].get("razon") or "")[:240],
                "exito": e["exito"],
                "detalle": e.get("detalle", ""),
                "datos": e.get("datos") or {},
            }
        )
    for s in episodio["estados"]:
        t = por_turno.setdefault(s["turno"], {"turno": s["turno"], "acciones": [], "estado": None})
        t["estado"] = {"verdad": s["verdad"], "defensor": s["defensor"]}

    cab = episodio["cabecera"]
    met = episodio["metricas"]
    return {
        "turnos": [por_turno[k] for k in sorted(por_turno)],
        "tiene_estado": bool(episodio["estados"]),
        "red": disposicion(escenario),
        "cabecera": {
            "experimento": cab.get("experimento", ""),
            "condicion": cab.get("condicion", ""),
            "semilla": cab.get("semilla"),
            "defensor": (cab.get("defensor") or {}).get("tipo", ""),
            "modelo": cab.get("modelo") or "(sin LLM)",
            "version_prompt": (cab.get("defensor") or {}).get("version_prompt", ""),
            "agresividad": cab.get("agresividad"),
            "motivo_fin": cab.get("motivo_fin", ""),
            "escenario": cab.get("escenario", ""),
        },
        "metricas": {
            "turnos": met.get("turnos"),
            "defensor_gana": met.get("defensor_gana"),
            "hosts_comprometidos": met.get("hosts_comprometidos"),
            "falsos_positivos": met.get("falsos_positivos"),
            "atacantes_detectados": met.get("atacantes_detectados"),
            "turno_deteccion": met.get("turno_deteccion") or {},
            "errores_de_formato": met.get("errores_de_formato"),
        },
    }


_ESTILO = """
main{max-width:1280px}
.rp{display:grid;grid-template-columns:minmax(0,1fr) 340px;gap:20px;align-items:start}
.rp-lienzo{background:#fff;border:1px solid #e3e6ec;border-radius:10px;padding:14px}
.rp-panel{display:flex;flex-direction:column;gap:12px}
.rp-caja{background:#fff;border:1px solid #e3e6ec;border-radius:10px;padding:12px 14px}
.rp-caja h4{margin:0 0 8px;font-size:12px;letter-spacing:.06em;text-transform:uppercase;color:#6b7280}
.rp-mandos{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin-bottom:10px}
.rp-mandos button{font:inherit;font-size:13px;padding:5px 11px;border:1px solid #d7dbe3;
 background:#fff;border-radius:7px;cursor:pointer;color:#1d2433}
.rp-mandos button:hover{background:#f3f5f9}
.rp-mandos button[aria-pressed=true]{background:#1f7a73;border-color:#1f7a73;color:#fff}
.rp-mandos input[type=range]{flex:1;min-width:120px}
.rp-reloj{font-variant-numeric:tabular-nums;font-size:13px;color:#6b7280;min-width:88px}
.rp-acc{font-size:12.5px;line-height:1.45;padding:6px 0;border-bottom:1px solid #f0f2f6}
.rp-acc:last-child{border-bottom:0}
.rp-acc b{font-weight:600}
.rp-razon{color:#6b7280;font-style:italic}
.rp-cifras{display:grid;grid-template-columns:1fr auto;gap:3px 10px;font-size:12.5px}
.rp-cifras span:nth-child(odd){color:#6b7280}
.rp-cifras span:nth-child(even){font-variant-numeric:tabular-nums;font-weight:600}
.rp-ciego{color:#c2410c;font-weight:600}
.rp-aviso{background:#fff7ed;border:1px solid #fed7aa;color:#9a3412;border-radius:8px;
 padding:9px 12px;font-size:12.5px;margin-bottom:12px}
text{font-family:inherit}
"""

_JS = r"""
(function(){
const D = window.__EPISODIO__;
const R = D.red, T = D.turnos;
const NS = 'http://www.w3.org/2000/svg';
const ACT = __ACTORES__;
const SEV = __SEVERIDAD__;
//: Cuanto conserva el calor de un host de un turno al siguiente.
const OLVIDO = 0.72;
const el = (t,a)=>{const n=document.createElementNS(NS,t);
  for(const k in (a||{})) n.setAttribute(k,a[k]); return n;};

let i = 0, tocando = false, vel = 1, timer = null;

const lienzo = document.getElementById('rp-svg');
const capaAristas = document.getElementById('rp-aristas');
const capaNodos = document.getElementById('rp-nodos');
const capaPulsos = document.getElementById('rp-pulsos');

// --- dibujo estatico -------------------------------------------------------
const nodos = R.nodos;
R.aristas.forEach(([a,b])=>{
  const A=nodos[a], B=nodos[b]; if(!A||!B) return;
  const l = el('line',{x1:A.x+54,y1:A.y,x2:B.x-54,y2:B.y,stroke:'#e3e6ec','stroke-width':1});
  capaAristas.appendChild(l);
});
const cajas = {};
for(const id in nodos){
  const n = nodos[id];
  const g = el('g',{transform:`translate(${n.x},${n.y})`});
  const rect = el('rect',{x:-54,y:-15,width:108,height:30,rx:7,fill:'#fff',
    stroke:'#d7dbe3','stroke-width':1.2});
  const txt = el('text',{x:0,y:4,'text-anchor':'middle','font-size':11.5,fill:'#1d2433'});
  txt.textContent = id + (n.sensible?' *':'');
  const halo = el('rect',{x:-58,y:-19,width:116,height:38,rx:9,fill:'none',
    stroke:'#c25a3a','stroke-width':3,opacity:0});
  g.appendChild(halo); g.appendChild(rect); g.appendChild(txt);
  capaNodos.appendChild(g);
  cajas[id] = {g, rect, txt, halo};
}

// --- pintar un turno -------------------------------------------------------
const investigados = {};   // host -> ultimo veredicto conocido por el defensor
const calor = {};          // host -> cuanta atencion merece ya, con olvido

function reiniciarAcumulados(hasta){
  for(const k in investigados) delete investigados[k];
  for(const k in calor) delete calor[k];
  for(let j=0;j<=hasta;j++){
    const e = T[j] && T[j].estado; if(!e) continue;
    // El olvido va antes de sumar: una alerta de hace diez turnos no pesa igual que la
    // de ahora. Sin esto el halo acaba encendido en toda la red y deja de decir nada.
    for(const k in calor){ calor[k] *= OLVIDO; if(calor[k] < 0.03) delete calor[k]; }
    (e.defensor.investigaciones||[]).forEach(v=>{investigados[v.host]=v;});
    (e.defensor.alertas||[]).forEach(a=>{
      calor[a.host] = Math.min(1, (calor[a.host]||0) + (SEV[a.severidad]||0.3));
    });
  }
}

function pintar(idx){
  const t = T[idx]; if(!t) return;
  reiniciarAcumulados(idx);
  const est = t.estado;
  const compr = est ? est.verdad.comprometidos : null;
  const aislados = est ? est.verdad.aislados : [];
  const ciegos = [];

  for(const id in cajas){
    const c = cajas[id];
    const atacantes = compr ? (compr[id]||[]) : null;
    const estaAislado = aislados.indexOf(id)>=0;
    if(atacantes===null){
      c.rect.setAttribute('fill','#fff');
      c.rect.setAttribute('stroke','#d7dbe3');
      c.txt.setAttribute('fill','#1d2433');
    } else if(atacantes.length){
      const col = ACT[atacantes[0]] || '#c25a3a';
      c.rect.setAttribute('fill', col);
      c.rect.setAttribute('stroke', col);
      c.txt.setAttribute('fill','#fff');
      const visto = estaAislado || (investigados[id] && investigados[id].comprometido);
      if(!visto) ciegos.push(id);
    } else {
      c.rect.setAttribute('fill','#fff');
      c.rect.setAttribute('stroke','#d7dbe3');
      c.txt.setAttribute('fill','#1d2433');
    }
    c.rect.setAttribute('stroke-dasharray', estaAislado ? '4 3' : '');
    c.rect.setAttribute('stroke-width', estaAislado ? 2.4 : 1.2);
    if(estaAislado){ c.rect.setAttribute('stroke','#1f7a73'); }
    // halo = lo unico que el defensor realmente recibe sobre ese host
    c.halo.setAttribute('opacity', calor[id] || 0);
    // un host en punto ciego se marca en el borde, no en el relleno
    if(ciegos.indexOf(id)>=0){
      c.rect.setAttribute('stroke','#f59e0b');
      c.rect.setAttribute('stroke-width',2.4);
      c.rect.setAttribute('stroke-dasharray','');
    }
  }

  capaPulsos.innerHTML='';
  t.acciones.forEach((a,k)=>{
    const destino = a.destino || a.objetivo;
    const origen = a.destino ? a.objetivo : null;
    const nd = nodos[destino];
    if(!nd) return;
    const col = ACT[a.actor] || '#6b7280';
    if(origen && nodos[origen]){
      const no = nodos[origen];
      const l = el('line',{x1:no.x,y1:no.y,x2:nd.x,y2:nd.y,stroke:col,
        'stroke-width':a.exito?2.6:1.4,'stroke-dasharray':a.exito?'':'4 4',opacity:.85});
      capaPulsos.appendChild(l);
    }
    const r = el('circle',{cx:nd.x,cy:nd.y,r:a.exito?9:6,fill:'none',stroke:col,
      'stroke-width':a.exito?3:1.6,opacity:.95});
    if(!a.exito) r.setAttribute('stroke-dasharray','3 3');
    capaPulsos.appendChild(r);
    const an = el('animate',{attributeName:'r',from:a.exito?9:6,to:a.exito?30:18,
      dur:'0.9s',begin:(k*0.12)+'s',repeatCount:'1',fill:'freeze'});
    const an2 = el('animate',{attributeName:'opacity',from:.95,to:0,dur:'0.9s',
      begin:(k*0.12)+'s',repeatCount:'1',fill:'freeze'});
    r.appendChild(an); r.appendChild(an2);
  });

  // --- panel de datos ------------------------------------------------------
  document.getElementById('rp-reloj').textContent = 'turno '+t.turno+'/'+T[T.length-1].turno;
  document.getElementById('rp-barra').value = idx;

  const log = t.acciones.map(a=>{
    const col = ACT[a.actor] || '#6b7280';
    const obj = [a.objetivo, a.destino?('→ '+a.destino):''].filter(Boolean).join(' ');
    const marca = a.exito ? '✓' : '✗';
    const vuln = a.vuln ? ' <span style="color:#6b7280">('+a.vuln+')</span>' : '';
    const razon = a.razon ? '<div class="rp-razon">«'+a.razon+'»</div>' : '';
    const det = a.detalle ? '<div style="color:#6b7280">'+a.detalle+'</div>' : '';
    return '<div class="rp-acc"><b style="color:'+col+'">'+a.actor+'</b> '+
      a.tipo+' <b>'+obj+'</b>'+vuln+' '+marca+det+razon+'</div>';
  }).join('');
  document.getElementById('rp-log').innerHTML = log || '<div class="rp-acc">sin acciones</div>';

  const nCompr = compr ? Object.keys(compr).length : null;
  const filas = [
    ['hosts comprometidos (verdad)', nCompr===null?'—':nCompr],
    ['de esos, sin ver el defensor', ciegos.length?('<span class="rp-ciego">'+ciegos.length+'</span>'):'0'],
    ['hosts aislados', est?aislados.length:'—'],
    ['falsos positivos', est?est.defensor.falsos_positivos:'—'],
    ['alertas este turno', est?est.defensor.alertas.length:'—'],
  ];
  document.getElementById('rp-cifras').innerHTML =
    filas.map(([k,v])=>'<span>'+k+'</span><span>'+v+'</span>').join('');
  document.getElementById('rp-ciegos').innerHTML = ciegos.length
    ? 'Punto ciego: <b>'+ciegos.join(', ')+'</b> — comprometidos y el defensor no lo sabe.'
    : (est ? 'Sin puntos ciegos en este turno.' : 'Este episodio no grabó el estado por turno.');
}

// --- mandos ----------------------------------------------------------------
function ir(n){ i = Math.max(0, Math.min(T.length-1, n)); pintar(i); }
function tic(){ if(i>=T.length-1){ parar(); return; } ir(i+1); }
function arrancar(){ if(tocando) return; tocando=true; sincronizar();
  timer=setInterval(tic, 1100/vel); }
function parar(){ tocando=false; clearInterval(timer); timer=null; sincronizar(); }
function sincronizar(){
  document.getElementById('rp-play').textContent = tocando ? '❚❚ pausa' : '▶ reproducir';
  document.querySelectorAll('[data-vel]').forEach(b=>
    b.setAttribute('aria-pressed', String(Number(b.dataset.vel)===vel)));
}
document.getElementById('rp-play').onclick = ()=> tocando?parar():(i>=T.length-1?(ir(0),arrancar()):arrancar());
document.getElementById('rp-prev').onclick = ()=>{parar(); ir(i-1);};
document.getElementById('rp-next').onclick = ()=>{parar(); ir(i+1);};
document.getElementById('rp-barra').oninput = (e)=>{parar(); ir(Number(e.target.value));};
document.querySelectorAll('[data-vel]').forEach(b=> b.onclick = ()=>{
  vel = Number(b.dataset.vel);
  if(tocando){ clearInterval(timer); timer=setInterval(tic, 1100/vel); }
  sincronizar();
});
document.addEventListener('keydown', e=>{
  if(e.key===' '){e.preventDefault(); document.getElementById('rp-play').click();}
  if(e.key==='ArrowRight'){e.preventDefault(); document.getElementById('rp-next').click();}
  if(e.key==='ArrowLeft'){e.preventDefault(); document.getElementById('rp-prev').click();}
});

document.getElementById('rp-barra').max = T.length-1;
sincronizar();
ir(0);
})();
"""


def _leyenda_red(red: dict) -> str:
    partes = []
    for c in red["capas"]:
        partes.append(
            f'<text x="{c["x"]}" y="46" text-anchor="middle" font-size="11" '
            f'fill="#6b7280" letter-spacing="0.06em">{_esc(c["nombre"].upper())}</text>'
        )
    return "".join(partes)


def visor(episodio: dict, escenario: Escenario) -> str:
    """Devuelve la pagina HTML completa, con el episodio incrustado."""
    g = guion(episodio, escenario)
    cab, met, red = g["cabecera"], g["metricas"], g["red"]

    aviso = ""
    if not g["tiene_estado"]:
        aviso = (
            '<div class="rp-aviso">Este episodio se corrió antes de que el JSONL guardara '
            "el estado por turno, así que solo se puede animar la capa de acciones: los "
            "nodos no se encienden y no hay puntos ciegos que marcar. Vuelve a correr la "
            "semilla para ver la red completa — el estado no se puede reconstruir sin "
            "inventarlo.</div>"
        )

    gana = met.get("defensor_gana")
    veredicto = "gana el defensor" if gana else "exfiltración"
    cuerpo = f"""
<div class="rp">
  <div class="rp-lienzo">
    {aviso}
    <div class="rp-mandos">
      <button id="rp-play">▶ reproducir</button>
      <button id="rp-prev">◀</button>
      <button id="rp-next">▶</button>
      <span class="rp-reloj" id="rp-reloj">turno 0</span>
      <input type="range" id="rp-barra" min="0" value="0" step="1">
      <button data-vel="0.5">0,5×</button>
      <button data-vel="1">1×</button>
      <button data-vel="2">2×</button>
      <button data-vel="4">4×</button>
    </div>
    <svg id="rp-svg" viewBox="0 0 {red["ancho"]} {red["alto"]}" width="100%"
         style="max-height:72vh" role="img"
         aria-label="Reproduccion del episodio: hosts como nodos y acciones como pulsos">
      {_leyenda_red(red)}
      <g id="rp-aristas"></g>
      <g id="rp-nodos"></g>
      <g id="rp-pulsos"></g>
    </svg>
    <div style="font-size:12px;color:#6b7280;margin-top:8px;line-height:1.5">
      Relleno = quién controla el host (verdad). Borde verde a trazos = aislado.
      <b style="color:#b45309">Borde ámbar</b> = comprometido y el defensor no lo sabe.
      Halo rojo = atención que el host merece para el defensor: sube con cada alerta recibida, más cuanto más severa, y se apaga si el host deja de dar señales.
      Pulso lleno = acción con éxito; punteado = intento fallido. * = datos sensibles.
      Espacio reproduce, ← → avanzan turno.
    </div>
  </div>
  <div class="rp-panel">
    <div class="rp-caja">
      <h4>Este turno</h4>
      <div id="rp-log"></div>
    </div>
    <div class="rp-caja">
      <h4>Estado</h4>
      <div class="rp-cifras" id="rp-cifras"></div>
      <div style="font-size:12px;margin-top:9px;line-height:1.45" id="rp-ciegos"></div>
    </div>
    <div class="rp-caja">
      <h4>Episodio</h4>
      <div class="rp-cifras">
        <span>semilla</span><span>{_esc(cab["semilla"])}</span>
        <span>defensor</span><span>{_esc(cab["defensor"])}</span>
        <span>prompt</span><span>{_esc(cab["version_prompt"] or "—")}</span>
        <span>agresividad</span><span>{_esc(cab["agresividad"])}</span>
        <span>turnos</span><span>{_esc(met["turnos"])}</span>
        <span>resultado</span><span>{_esc(veredicto)}</span>
        <span>falsos positivos</span><span>{_esc(met["falsos_positivos"])}</span>
        <span>errores JSON</span><span>{_esc(met["errores_de_formato"])}</span>
      </div>
      <div style="font-size:11.5px;color:#6b7280;margin-top:9px;line-height:1.45">
        modelo {_esc(cab["modelo"])}<br>fin: {_esc(cab["motivo_fin"] or "—")}
      </div>
    </div>
  </div>
</div>
"""
    js = _JS.replace("__ACTORES__", json.dumps(ACTORES)).replace(
        "__SEVERIDAD__", json.dumps(PESO_SEVERIDAD)
    )
    datos = json.dumps(g, ensure_ascii=False)
    script = (
        f'<script>window.__EPISODIO__ = {datos};</script>\n<script>{js}</script>'
    )
    html = pagina(
        f"Episodio {cab['experimento']} · semilla {cab['semilla']}",
        f"{cab['condicion']} · defensor {cab['defensor']} · {cab['modelo']} · "
        f"agresividad {cab['agresividad']} · reproducido desde el JSONL, sin recalcular nada",
        [cuerpo],
    )
    return html.replace("</head>", f"<style>{_ESTILO}</style></head>").replace(
        "</body>", f"{script}</body>"
    )


def _escenario_de(cabecera: dict) -> Escenario:
    ruta = cabecera.get("escenario") or "configs/scenarios/red_10_hosts.yaml"
    p = Path(ruta)
    if not p.is_absolute():
        p = RAIZ / p
    return cargar_escenario(p)


def construir(ruta_jsonl: Path, salida: Path | None = None) -> Path:
    ep = leer_episodio(ruta_jsonl)
    esc = _escenario_de(ep["cabecera"])
    destino = salida or ruta_jsonl.with_suffix(".html")
    destino.parent.mkdir(parents=True, exist_ok=True)
    destino.write_text(visor(ep, esc), encoding="utf-8")
    return destino


def main(argv: list[str] | None = None) -> None:
    p = argparse.ArgumentParser(description="Reproduce un episodio ya grabado.")
    p.add_argument("episodio", help="ruta a un runs/<experimento>/ep_NNNN.jsonl")
    p.add_argument("--salida", default=None, help="archivo HTML a escribir")
    a = p.parse_args(argv)
    ruta = Path(a.episodio)
    if not ruta.is_absolute():
        ruta = RAIZ / ruta
    destino = construir(ruta, Path(a.salida) if a.salida else None)
    print(f"{destino.relative_to(RAIZ) if destino.is_relative_to(RAIZ) else destino}")


if __name__ == "__main__":  # pragma: no cover
    main()
