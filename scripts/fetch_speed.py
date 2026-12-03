#!/usr/bin/env python3
"""
Mide la velocidad de la portada de sastrephoto.com con la API de PageSpeed
Insights de Google (Lighthouse, en movil y en escritorio) y anade una fila
por medida a speed_history.csv. Corre una vez por semana en weekly-report.yml,
justo antes de analyze_metrics.py, que lee el historico y cuenta en el
reporte si la web va igual, mas rapida o mas lenta que la semana anterior.

Por que PageSpeed y no Speed Insights de Vercel: la API de metricas de Vercel
no devuelve datos en el plan actual (probado el 2026-12-04).

Son medidas "de laboratorio": Google carga la pagina una vez desde sus
servidores, simulando un movil con 4G lento. Varian unos puntos de una vez a
otra, asi que solo un cambio grande y que se mantenga significa algo.

Nunca hace fallar el workflow: si la API no responde (sin clave, cupo
agotado, caida), se avisa en el log y se sale con codigo 0. El reporte sale
igual, sin la parte de velocidad.

Variables de entorno opcionales:
    PAGESPEED_API_KEY  - clave de la API de PageSpeed Insights (Google Cloud,
                         gratuita). Sin clave se usa el cupo compartido de
                         Google, que a menudo esta agotado.
    SPEED_URL          - pagina a medir (por defecto https://www.sastrephoto.com/)
"""

import csv
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parent.parent
SPEED_CSV = REPO_ROOT / "speed_history.csv"
API_URL = "https://www.googleapis.com/pagespeedonline/v5/runPagespeed"
URL_POR_DEFECTO = "https://www.sastrephoto.com/"
ESTRATEGIAS = ("mobile", "desktop")
COLUMNAS = ["date_utc", "strategy", "url", "score", "lcp_ms", "fcp_ms", "cls", "tbt_ms", "field_lcp_p75_ms"]
INTENTOS = 3


def extraer_medidas(datos: dict) -> dict:
    """Saca de la respuesta de PageSpeed lo que se guarda (puro, sin red)."""
    lh = datos["lighthouseResult"]
    audits = lh["audits"]

    def num(audit: str):
        valor = audits.get(audit, {}).get("numericValue")
        return round(valor) if isinstance(valor, (int, float)) else ""

    cls = audits.get("cumulative-layout-shift", {}).get("numericValue")
    score = lh.get("categories", {}).get("performance", {}).get("score")
    # Datos reales de Chrome (CrUX): solo existen si la web tiene bastante
    # trafico; en una web pequena lo normal es que no vengan.
    campo = datos.get("loadingExperience", {}).get("metrics", {}).get("LARGEST_CONTENTFUL_PAINT_MS", {})
    return {
        "score": round(score * 100) if isinstance(score, (int, float)) else "",
        "lcp_ms": num("largest-contentful-paint"),
        "fcp_ms": num("first-contentful-paint"),
        "cls": round(cls, 3) if isinstance(cls, (int, float)) else "",
        "tbt_ms": num("total-blocking-time"),
        "field_lcp_p75_ms": campo.get("percentile", ""),
    }


def medir(url: str, estrategia: str, clave: str) -> dict | None:
    params = {"url": url, "strategy": estrategia, "category": "performance"}
    if clave:
        params["key"] = clave
    for intento in range(1, INTENTOS + 1):
        try:
            resp = requests.get(API_URL, params=params, timeout=150)
            if resp.ok:
                return extraer_medidas(resp.json())
            mensaje = resp.json().get("error", {}).get("message", resp.text)[:200]
            print(f"PageSpeed ({estrategia}) respondio {resp.status_code}: {mensaje}")
            if resp.status_code in (400, 403):
                return None  # clave o URL mal: reintentar no sirve
        except (requests.RequestException, KeyError, ValueError) as e:
            print(f"PageSpeed ({estrategia}), intento {intento}: {e}")
        if intento < INTENTOS:
            time.sleep(20 * intento)
    return None


def main():
    url = os.environ.get("SPEED_URL", "").strip() or URL_POR_DEFECTO
    clave = os.environ.get("PAGESPEED_API_KEY", "").strip()
    if not clave:
        print("Aviso: sin PAGESPEED_API_KEY se usa el cupo compartido de Google y puede fallar.")

    hoy = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    filas = []
    for estrategia in ESTRATEGIAS:
        medidas = medir(url, estrategia, clave)
        if medidas is None:
            print(f"No se ha podido medir {estrategia}; el reporte saldra sin ese dato.")
            continue
        filas.append({"date_utc": hoy, "strategy": estrategia, "url": url, **medidas})
        print(f"{estrategia}: {medidas}")

    if not filas:
        return
    nuevo = not SPEED_CSV.exists()
    with SPEED_CSV.open("a", newline="", encoding="utf-8") as f:
        escritor = csv.DictWriter(f, fieldnames=COLUMNAS)
        if nuevo:
            escritor.writeheader()
        escritor.writerows(filas)
    print(f"{len(filas)} medida(s) anadida(s) a {SPEED_CSV.name}")


if __name__ == "__main__":
    main()
