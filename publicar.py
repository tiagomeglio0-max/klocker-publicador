"""Publicador automático de Instagram para Klocker Eventos.

Lee la cola (cola.csv), publica lo que ya venció y lo marca como publicado.
Usa la API oficial de Instagram ("Instagram API with Instagram Login": no necesita página de Facebook).

Variables de entorno (en GitHub van como Secrets):
  IG_USER_ID      ID de la cuenta profesional de Instagram
  IG_TOKEN        token de acceso de larga duración
  MEDIA_BASE_URL  URL pública donde están los archivos (ej. GitHub Pages)
  GRAPH_VERSION   versión de la API (opcional, por defecto v23.0)
  DRY_RUN         "1" para simular sin publicar

Formato de cola.csv (separador coma, UTF-8):
  id,fecha_hora,tipo,archivos,texto,estado,resultado
  - fecha_hora: ISO con zona, ej. 2026-12-10T19:00:00-03:00
  - tipo: POST | CARRUSEL | REEL | HISTORIA
  - archivos: nombres separados por "|" (carrusel: en orden)
  - estado: pendiente | publicado | error | pausado
"""
import csv
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

COLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "cola.csv")
CAMPOS = ["id", "fecha_hora", "tipo", "archivos", "texto", "estado", "resultado"]
VIDEO_EXT = (".mp4", ".mov")
MAX_POR_CORRIDA = 3  # evita ráfagas si el motor estuvo caído varias horas


def env(nombre, defecto=None, obligatoria=True):
    v = os.environ.get(nombre, defecto)
    if obligatoria and not v:
        sys.exit(f"Falta la variable {nombre}")
    return v


DRY = os.environ.get("DRY_RUN") == "1"
if not DRY and not os.environ.get("IG_TOKEN"):
    print("Todavía no hay token de Instagram configurado: no se publica nada.")
    sys.exit(0)
VER = env("GRAPH_VERSION", "v23.0")
IG = env("IG_USER_ID", obligatoria=not DRY) or "IG_USER_ID"
TOKEN = env("IG_TOKEN", obligatoria=not DRY) or "TOKEN"
BASE = env("MEDIA_BASE_URL", obligatoria=not DRY) or "https://ejemplo/media"
# graph.instagram.com = "Instagram API with Instagram Login" (no requiere página de Facebook)
HOST = os.environ.get("GRAPH_HOST") or "graph.instagram.com"
API = f"https://{HOST}/{VER}"


def llamar(metodo, ruta, params):
    params = dict(params, access_token=TOKEN)
    datos = urllib.parse.urlencode(params).encode()
    if metodo == "GET":
        req = urllib.request.Request(f"{API}/{ruta}?{datos.decode()}")
    else:
        req = urllib.request.Request(f"{API}/{ruta}", data=datos, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.load(r)
    except urllib.error.HTTPError as e:
        detalle = e.read().decode(errors="replace")
        raise RuntimeError(f"HTTP {e.code} en {ruta}: {detalle[:500]}") from None


def url(archivo):
    return f"{BASE.rstrip('/')}/{urllib.parse.quote(archivo)}"


def es_video(archivo):
    return archivo.lower().endswith(VIDEO_EXT)


def esperar_listo(contenedor, tope_seg=600):
    """Los videos tardan en procesarse: hay que esperar FINISHED antes de publicar."""
    inicio = time.time()
    while time.time() - inicio < tope_seg:
        st = llamar("GET", contenedor, {"fields": "status_code,status"})
        code = st.get("status_code")
        if code == "FINISHED":
            return
        if code in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Contenedor {contenedor}: {st}")
        time.sleep(10)
    raise RuntimeError(f"Contenedor {contenedor} no terminó de procesarse")


def contenedor_simple(archivo, tipo, texto, en_carrusel=False):
    p = {}
    if es_video(archivo):
        p["video_url"] = url(archivo)
        p["media_type"] = "STORIES" if tipo == "HISTORIA" else ("VIDEO" if en_carrusel else "REELS")
    else:
        p["image_url"] = url(archivo)
        if tipo == "HISTORIA":
            p["media_type"] = "STORIES"
    if en_carrusel:
        p["is_carousel_item"] = "true"
    elif tipo != "HISTORIA" and texto:
        p["caption"] = texto
    if tipo == "REEL":
        p["share_to_feed"] = "true"
    cid = llamar("POST", f"{IG}/media", p)["id"]
    if es_video(archivo):
        esperar_listo(cid)
    return cid


def publicar(fila):
    tipo = fila["tipo"].strip().upper()
    archivos = [a.strip() for a in fila["archivos"].split("|") if a.strip()]
    texto = fila["texto"]
    if not archivos:
        raise RuntimeError("Fila sin archivos")
    if DRY:
        return f"simulado: {tipo} con {len(archivos)} archivo(s)"
    if tipo == "CARRUSEL":
        if not 2 <= len(archivos) <= 10:
            raise RuntimeError("Un carrusel lleva entre 2 y 10 archivos")
        hijos = [contenedor_simple(a, tipo, "", en_carrusel=True) for a in archivos]
        cid = llamar("POST", f"{IG}/media", {
            "media_type": "CAROUSEL", "children": ",".join(hijos), "caption": texto})["id"]
        esperar_listo(cid)
    elif tipo in ("POST", "REEL", "HISTORIA"):
        cid = contenedor_simple(archivos[0], tipo, texto)
    else:
        raise RuntimeError(f"Tipo desconocido: {tipo}")
    media_id = llamar("POST", f"{IG}/media_publish", {"creation_id": cid})["id"]
    return f"publicado id={media_id}"


def main():
    with open(COLA, newline="", encoding="utf-8") as f:
        filas = list(csv.DictReader(f))
    ahora = dt.datetime.now(dt.timezone.utc)
    hechas = 0
    for fila in sorted(filas, key=lambda r: r["fecha_hora"]):
        if fila["estado"].strip().lower() != "pendiente":
            continue
        cuando = dt.datetime.fromisoformat(fila["fecha_hora"])
        if cuando > ahora:
            continue
        if hechas >= MAX_POR_CORRIDA:
            break
        try:
            fila["resultado"] = publicar(fila)
            fila["estado"] = "publicado"
            print(f"OK  {fila['id']}: {fila['resultado']}")
        except Exception as e:  # una pieza rota no frena al resto
            fila["estado"] = "error"
            fila["resultado"] = str(e)[:300]
            print(f"ERR {fila['id']}: {e}")
        hechas += 1
    if not DRY:
        with open(COLA, "w", newline="", encoding="utf-8") as f:
            w = csv.DictWriter(f, fieldnames=CAMPOS)
            w.writeheader()
            w.writerows(filas)
    print(f"Listo: {hechas} pieza(s) procesadas")


if __name__ == "__main__":
    main()
