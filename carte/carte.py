"""Génère carte.pdf : recto invitation, verso fond IGN avec le tracé vers les lacs Jovet.
Usage : python3 carte.py            (verso seulement si les serveurs de l'IGN répondent)
Options (env) : REFUGE="nom du refuge"  PRENOM="..."
"""
import base64, heapq, io, json, math, os, subprocess, urllib.parse, urllib.request
from html import escape

REFUGE = os.environ.get("REFUGE", "Refuge des Prés")
PRENOM = os.environ.get("PRENOM", "Laureline")
HUT = (45.763128, 6.701588)                    # Refuge des Prés (géocodage IGN)
BBOX = (45.740, 6.690, 45.800, 6.750)          # sud, ouest, nord, est
START = (45.79530, 6.71798)                    # parking de Notre-Dame de la Gorge (géocodage IGN)
UA = {"User-Agent": "carte-rando/1.0"}

def get(url, data=None):
    return urllib.request.urlopen(urllib.request.Request(url, data=data, headers=UA), timeout=90).read()

def dist(a, b):
    return 6371000 * math.hypot(math.radians(b[0]-a[0]), math.radians(b[1]-a[1]) * math.cos(math.radians(a[0])))

def ign(couche):
    s, w, n, e = BBOX
    q = urllib.parse.urlencode({"SERVICE": "WFS", "VERSION": "2.0.0", "REQUEST": "GetFeature", "TYPENAMES": "BDTOPO_V3:" + couche,
                                "OUTPUTFORMAT": "application/json", "SRSNAME": "CRS:84", "COUNT": 5000,
                                "BBOX": f"{s},{w},{n},{e},urn:ogc:def:crs:EPSG::4326"})
    return json.loads(get("https://data.geopf.fr/wfs/ows?" + q))["features"]

def points(geom):
    c = geom["coordinates"]
    while isinstance(c[0][0], list): c = [p for part in c for p in part]
    return [(round(p[1], 5), round(p[0], 5)) for p in c]

def route():
    graph = {}
    for f in ign("troncon_de_route"):
        pts = points(f["geometry"])
        for a, b in zip(pts, pts[1:]):
            graph.setdefault(a, []).append(b); graph.setdefault(b, []).append(a)
    lacs = [points(f["geometry"]) for f in ign("plan_d_eau") if "Jovet" in str(f["properties"].get("toponyme"))]
    pts = min(lacs, key=lambda l: min(dist(START, p) for p in l))      # le premier lac atteint
    lake = (sum(p[0] for p in pts)/len(pts), sum(p[1] for p in pts)/len(pts))
    def leg(a, b):
        src = min(graph, key=lambda p: dist(a, p))
        best, prev, todo = {src: 0}, {}, [(0, src)]
        while todo:
            d, n = heapq.heappop(todo)
            for m in graph[n]:
                nd = d + dist(n, m)
                if nd < best.get(m, 1e12):
                    best[m], prev[m] = nd, n; heapq.heappush(todo, (nd, m))
        dst = min(best, key=lambda p: dist(b, p))
        print(f"départ à {dist(a, src):.0f} m, arrivée à {dist(b, dst):.0f} m du point visé")
        path = [dst]
        while path[-1] != src: path.append(prev[path[-1]])
        return path[::-1], best[dst]
    return leg(START, HUT), leg(HUT, lake)

def climb(path):
    step = max(1, len(path)//150)
    pts = path[::step] + [path[-1]]
    q = urllib.parse.urlencode({"lon": "|".join(str(p[1]) for p in pts), "lat": "|".join(str(p[0]) for p in pts),
                                "resource": "ign_rge_alti_wld", "zonly": "true"}, safe="|")
    z = json.loads(get("https://data.geopf.fr/altimetrie/1.0/calcul/alti/rest/elevation.json?" + q))["elevations"]
    return sum(max(0, b-a) for a, b in zip(z, z[1:])), z[0], z[-1]

def carte(montee, lacs, zoom=15):
    from PIL import Image, ImageDraw, ImageFont
    px = lambda p: ((p[1]+180)/360*256*2**zoom,
                    (1-math.asinh(math.tan(math.radians(p[0])))/math.pi)/2*256*2**zoom)
    xy = [px(p) for p in montee + lacs]
    xs, ys = zip(*xy)
    w, h = max(xs)-min(xs)+320, max(ys)-min(ys)+240
    ratio = 1.05                                   # largeur / hauteur du cadre
    w, h = max(w, h*ratio), max(h, w/ratio)
    x0, y0 = (max(xs)+min(xs)-w)/2, (max(ys)+min(ys)-h)/2
    img = Image.new("RGB", (int(w), int(h)), "white")
    for tx in range(int(x0//256), int((x0+w)//256)+1):
        for ty in range(int(y0//256), int((y0+h)//256)+1):
            url = ("https://data.geopf.fr/wmts?SERVICE=WMTS&VERSION=1.0.0&REQUEST=GetTile"
                   "&LAYER=GEOGRAPHICALGRIDSYSTEMS.PLANIGNV2&STYLE=normal&TILEMATRIXSET=PM&FORMAT=image/png"
                   f"&TILEMATRIX={zoom}&TILEROW={ty}&TILECOL={tx}")
            img.paste(Image.open(io.BytesIO(get(url))).convert("RGB"), (int(tx*256-x0), int(ty*256-y0)))
    d = ImageDraw.Draw(img)
    pix = lambda p: (px(p)[0]-x0, px(p)[1]-y0)
    for path, color in ((montee, "#e8730c"), (lacs, "#d7261e")):
        line = [pix(p) for p in path]
        d.line(line, fill="white", width=14, joint="curve"); d.line(line, fill=color, width=8, joint="curve")
    font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 26)
    for point, color, nom in ((montee[0], "#e8730c", "Parking"), (HUT, "#14264a", REFUGE), (lacs[-1], "#d7261e", "Lacs Jovet")):
        x, y = pix(point)
        d.ellipse((x-15, y-15, x+15, y+15), fill=color, outline="white", width=4)
        droite = nom != REFUGE
        d.text((x+24 if droite else x-24, y), nom, font=font, anchor="lm" if droite else "rm",
               fill="#14264a", stroke_width=5, stroke_fill="white")
    buf = io.BytesIO(); img.save(buf, "PNG")
    return base64.b64encode(buf.getvalue()).decode()

RECTO = f"""<section class="recto">
<svg viewBox="0 0 800 560" preserveAspectRatio="xMidYMid slice">
<rect width="800" height="560" fill="#14264a"/>
<g fill="#fff">{''.join(f'<circle cx="{(i*137)%800}" cy="{(i*59)%190}" r="{1+i%3*.6}"/>' for i in range(60))}</g>
<circle cx="680" cy="80" r="34" fill="#f6e9bd"/>
<path d="M0 370L130 200L215 300L345 140L470 310L560 220L800 390V560H0Z" fill="#6f86ad"/>
<path d="M345 140L392 204L365 192L345 216L322 188L299 200ZM130 200L164 240L143 233L128 252L106 232ZM560 220L604 251L574 250L558 266L532 247Z" fill="#fff"/>
<path d="M0 390Q200 330 420 390T800 370V560H0Z" fill="#eef4fb"/>
<ellipse cx="270" cy="460" rx="190" ry="44" fill="#a9d3e8"/>
<path d="M170 455l60 8 30-14 55 20M300 440l40 14 62-4" stroke="#fff" stroke-width="2" fill="none"/>
<g transform="translate(560 370)"><rect width="130" height="80" fill="#6b4329"/><path d="M-16 4L65 -52L146 4Z" fill="#fff"/>
<rect x="20" y="26" width="28" height="26" fill="#ffc95c"/><rect x="82" y="26" width="28" height="54" fill="#3a2417"/></g>
</svg>
<div class="titre"><p>{escape('Joyeux anniversaire ' + PRENOM) if PRENOM else 'Pour toi'}</p><h1>Une nuit en refuge<br>&amp; une fondue</h1>
<p class="date">Mardi 29 décembre 2026{' · ' + escape(REFUGE) if REFUGE else ''}</p></div>
<p class="bas">Au programme : rando avec vue panoramique sur les lacs Jovet gelés</p></section>"""

CSS = """@page{size:210mm 148mm;margin:0}*{margin:0;box-sizing:border-box}body{font-family:Georgia,serif}
section{width:210mm;height:148mm;position:relative;overflow:hidden;page-break-after:always}
.recto svg{position:absolute;inset:0;width:100%;height:100%}
.titre{position:absolute;top:9mm;left:12mm;color:#fff;text-shadow:0 1px 4px #000}
h1{font-size:29pt;line-height:1.1;margin:2mm 0}.date{font-size:13pt;color:#ffd98a}
.bas{position:absolute;bottom:5mm;left:0;right:0;text-align:center;color:#14264a;font-size:12pt;font-style:italic}
.verso{padding:7mm;display:flex;gap:6mm;background:#f7f3ea;color:#14264a}
.verso img{height:134mm;width:141mm;object-fit:cover;border:1mm solid #fff}
.verso h2{font-size:17pt;margin-bottom:5mm}.verso p{font-size:10.5pt;margin-bottom:4mm}small{font-size:7.5pt;color:#555}"""

def verso():
    etapes = route()
    img = carte(etapes[0][0], etapes[1][0])
    blocs = ""
    for titre, couleur, (path, length) in zip(("Parking → refuge", "Refuge → lacs Jovet"), ("#e8730c", "#d7261e"), etapes):
        up, z0, z1 = climb(path)
        km = f"{length/1000:.1f}".replace(".", ",")
        print(titre, km, "km", round(up), "m", round(z0), "->", round(z1))
        blocs += f'<p><b style="color:{couleur}">{titre}</b><br>{km} km · +{up:.0f} m<br>de {z0:.0f} m à {z1:.0f} m</p>'
    return f"""<section class="verso"><img src="data:image/png;base64,{img}"><div><h2>Notre itinéraire</h2>
{blocs}
<p><small>Itinéraire d'été. En hiver, à valider avec le refuge et le bulletin avalanche.</small></p>
<p><small>Fond : Plan IGN © IGN-Géoplateforme<br>Tracé : d'après la BD TOPO © IGN</small></p></div></section>"""

try:
    back = verso()
except OSError as e:
    print("Verso non généré (serveur injoignable) :", e); back = ""
open("carte.html", "w").write(f"<!doctype html><meta charset='utf-8'><style>{CSS}</style>{RECTO}{back}")
subprocess.run(["node", "-e", """const{chromium}=require('playwright');(async()=>{const b=await chromium.launch();const p=await b.newPage({viewport:{width:794,height:560},deviceScaleFactor:2});
await p.goto('file://'+process.cwd()+'/carte.html');await p.pdf({path:'carte.pdf',preferCSSPageSize:true,printBackground:true});
await p.screenshot({path:'apercu.png',fullPage:true});await b.close()})()"""], check=True)
