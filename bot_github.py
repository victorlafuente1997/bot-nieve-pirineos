import json
import os
import re
import time
from datetime import datetime
import requests
from playwright.sync_api import sync_playwright

# ==========================================
# 1. CONFIGURACIÓN DESDE GITHUB SECRETS
# ==========================================
TELEGRAM_TOKEN = os.environ.get("TELEGRAM_TOKEN", "")
CHAT_IDS = [
    cid.strip() for cid in os.environ.get("CHAT_IDS", "").split(",") if cid.strip()
]

ARCHIVO_ESTADO = "estado_nieve.json"

# ==========================================
# 2. ESTACIONES FÍSICAS METEOCAT (XEMA REAL)
# ==========================================
ESTACIONES_METEOCAT = [
    {"codigo": "Z6", "nombre": "Sasseuva (2.226m) - Val d'Aran"},
    {"codigo": "Z2", "nombre": "Bonaigua (2.266m) - Baqueira"},
    {"codigo": "Z1", "nombre": "Lac Redon (2.247m) - Val d'Aran"},
    {"codigo": "Z5", "nombre": "Boí (2.535m) - Boí Taüll"},
    {"codigo": "Z3", "nombre": "Certascan (2.400m) - Tavascan"},
    {"codigo": "Z7", "nombre": "Salòria (2.451m) - Pallars/Alt Urgell"},
    {"codigo": "Z9", "nombre": "Cadí Nord / Prat d'Aguiló (2.143m)"},
    {"codigo": "W9", "nombre": "Malniu (2.230m) - Cerdanya"},
    {"codigo": "DG", "nombre": "Núria (1.971m) - Vall de Núria"},
    {"codigo": "WM", "nombre": "Ulldeter (2.410m) - Vallter"},
    {"codigo": "Z8", "nombre": "Espot (2.519m) - Zona Amitges"},
]

# ==========================================
# 3. PUNTOS PARA PREVISIÓN 48H (OPEN-METEO AROME)
# ==========================================
PUNTOS_PREVISION = [
    {"cmd": "/baqueira", "nombre": "Baqueira Beret (1800m)", "lat": 42.6992, "lon": 0.9344, "alt": 1800},
    {"cmd": "/bonaigua", "nombre": "Baqueira - Bonaigua (2072m)", "lat": 42.6625, "lon": 0.9803, "alt": 2072},
    {"cmd": "/boi", "nombre": "Boí Taüll (2020m)", "lat": 42.4783, "lon": 0.8700, "alt": 2020},
    {"cmd": "/espot", "nombre": "Espot / Refugi d'Amitges (2365m)", "lat": 42.5872, "lon": 0.9917, "alt": 2365},
    {"cmd": "/portaine", "nombre": "Port Ainé (2000m)", "lat": 42.4278, "lon": 1.2117, "alt": 2000},
    {"cmd": "/tavascan", "nombre": "Tavascan (1750m)", "lat": 42.6758, "lon": 1.2233, "alt": 1750},
    {"cmd": "/lamolina", "nombre": "La Molina / Tosa d'Alp (2537m)", "lat": 42.3211, "lon": 1.8928, "alt": 2537},
    {"cmd": "/masella", "nombre": "Masella (1600m)", "lat": 42.3508, "lon": 1.9022, "alt": 1600},
    {"cmd": "/nuria", "nombre": "Vall de Núria (1964m)", "lat": 42.3972, "lon": 2.1536, "alt": 1964},
    {"cmd": "/vallter", "nombre": "Vallter / Ulldeter (2220m)", "lat": 42.4239, "lon": 2.2519, "alt": 2220},
    {"cmd": "/portdelcomte", "nombre": "Port del Comte (1700m)", "lat": 42.1731, "lon": 1.5619, "alt": 1700},
    {"cmd": "/lles", "nombre": "Lles / Aransa (1986m)", "lat": 42.4358, "lon": 1.6664, "alt": 1986},
]

CODIGOS_NIEVE_WMO = {71, 73, 75, 77, 85, 86}


def cargar_estado():
    if os.path.exists(ARCHIVO_ESTADO):
        try:
            with open(ARCHIVO_ESTADO, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass
    return {"nevando": {}, "precip_acumulada": {}, "grosor_nieve": {}, "prevision": {}}


def guardar_estado(estado):
    with open(ARCHIVO_ESTADO, "w", encoding="utf-8") as f:
        json.dump(estado, f, indent=2, ensure_ascii=False)


def enviar_telegram(mensaje):
    url = f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage"
    for chat_id in CHAT_IDS:
        payload = {"chat_id": chat_id, "text": mensaje, "parse_mode": "HTML"}
        try:
            r = requests.post(url, json=payload, timeout=10)
            if r.status_code != 200:
                print(f"[ERROR Telegram {chat_id}]: {r.text}")
        except Exception as e:
            print(f"[EXCEPCIÓN Telegram]: {e}")


def parsear_texto_estacion(texto_pagina):
    titulo_est = None
    m_tit = re.search(r"Dades de l'estació automàtica\s+([^\n]+)", texto_pagina)
    if m_tit:
        titulo_est = m_tit.group(1).strip()

    t_med = None
    m_tmed = re.search(r"Temperatura mitjana\s+(-?\d+(?:[.,]\d+)?)\s*°C", texto_pagina)
    if m_tmed:
        t_med = float(m_tmed.group(1).replace(",", "."))

    t_min = None
    m_tmin = re.search(r"Temperatura mínima\s+(-?\d+(?:[.,]\d+)?)\s*°C", texto_pagina)
    if m_tmin:
        t_min = float(m_tmin.group(1).replace(",", "."))

    precip_acum = 0.0
    m_precip = re.search(r"Precipitació acumulada\s+(\d+(?:[.,]\d+)?)\s*mm", texto_pagina)
    if m_precip:
        precip_acum = float(m_precip.group(1).replace(",", "."))

    grosor = None
    m_grosor = re.search(r"Gruix de neu(?: màxim)?\s+(\d+(?:[.,]\d+)?)\s*cm", texto_pagina)
    if m_grosor:
        grosor = float(m_grosor.group(1).replace(",", "."))

    return {
        "titulo_real": titulo_est,
        "t_med": t_med,
        "t_min": t_min,
        "precip_acum": precip_acum,
        "grosor": grosor
    }


def consultar_todas_meteocat_real():
    resultados = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        context = browser.new_context(
            user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36",
            locale="ca-ES"
        )
        page = context.new_page()

        for est in ESTACIONES_METEOCAT:
            cod = est["codigo"]
            nombre_config = est["nombre"]
            url = f"https://www.meteo.cat/observacions/xema/dades?codi={cod}"
            try:
                page.goto(url, wait_until="domcontentloaded", timeout=15000)
                page.wait_for_timeout(2500)
                texto = page.inner_text("body")
                datos = parsear_texto_estacion(texto)
                nombre_mostrar = datos["titulo_real"] or nombre_config

                if datos["t_med"] is not None or datos["t_min"] is not None:
                    datos["ok"] = True
                    datos["nombre"] = nombre_mostrar
                    resultados.append(datos)
            except Exception as e:
                print(f"[Aviso lectura {cod}]: {e}")

        browser.close()
    return resultados


def consultar_open_meteo_prevision():
    lats = ",".join(str(p["lat"]) for p in PUNTOS_PREVISION)
    lons = ",".join(str(p["lon"]) for p in PUNTOS_PREVISION)
    alts = ",".join(str(p["alt"]) for p in PUNTOS_PREVISION)

    url = "https://api.open-meteo.com/v1/forecast"
    params = {
        "latitude": lats,
        "longitude": lons,
        "elevation": alts,
        "models": "meteofrance_seamless",
        "hourly": "temperature_2m,precipitation,snowfall,weather_code",
        "forecast_days": 3,
        "timezone": "Europe/Madrid"
    }
    resp = requests.get(url, params=params, timeout=20)
    resp.raise_for_status()
    datos = resp.json()
    return [datos] if isinstance(datos, dict) else datos


def es_nieve_modelo(temp, precip, snowfall, wmo):
    if (snowfall or 0.0) > 0.0 or (wmo in CODIGOS_NIEVE_WMO):
        return True
    if (precip or 0.0) > 0.0 and temp is not None and temp <= 0.5:
        return True
    return False


def analizar_prevision_horas(horas_iso, temps, precips, nevadas_cm, codigos_wmo):
    bloques = []
    inicio = None
    total_cm = 0.0
    limite = min(48, len(horas_iso))

    for i in range(limite):
        cm = nevadas_cm[i] or 0.0
        precip = precips[i] or 0.0
        temp = temps[i]
        code = codigos_wmo[i]

        if es_nieve_modelo(temp, precip, cm, code):
            if inicio is None:
                inicio = horas_iso[i]
            total_cm += cm if cm > 0 else round(precip, 1)
        else:
            if inicio is not None:
                bloques.append((inicio, horas_iso[i - 1], round(total_cm, 1)))
                inicio = None
                total_cm = 0.0

    if inicio is not None:
        bloques.append((inicio, horas_iso[limite - 1], round(total_cm, 1)))

    return bloques


def formatear_fecha_corta(iso_str):
    dt = datetime.fromisoformat(iso_str)
    dias = ["Lun", "Mar", "Mié", "Jue", "Vie", "Sáb", "Dom"]
    return f"{dias[dt.weekday()]} {dt.strftime('%d/%m %H:%M')}"


def ejecutar_una_pasada():
    estado = cargar_estado()
    ahora_ts = time.time()

    lecturas = consultar_todas_meteocat_real()
    empieza_nevar = []
    sigue_nevando = []
    deja_nevar = []

    for est in lecturas:
        nombre = est["nombre"]
        t_med = est["t_med"]
        t_min = est["t_min"]
        temp_ref = t_min if t_min is not None else t_med
        precip_acum = est["precip_acum"]
        grosor = est["grosor"]

        precip_previa = estado.setdefault("precip_acumulada", {}).get(nombre)
        sube_precip = False
        incremento_mm = 0.0
        if precip_previa is not None and precip_acum > precip_previa:
            sube_precip = True
            incremento_mm = round(precip_acum - precip_previa, 1)
        estado["precip_acumulada"][nombre] = precip_acum

        grosor_previo = estado.setdefault("grosor_nieve", {}).get(nombre)
        sube_grosor = False
        if grosor is not None:
            if grosor_previo is not None and grosor > grosor_previo:
                sube_grosor = True
            estado["grosor_nieve"][nombre] = grosor

        nevando_ahora = (sube_precip and temp_ref is not None and temp_ref <= 1.5) or (
            sube_grosor and temp_ref is not None and temp_ref <= 1.5
        )
        registro_nieve = estado["nevando"].get(nombre)
        txt_grosor = f" | Espesor: {int(grosor)} cm" if grosor is not None else ""
        detalle = f"Mín {t_min}°C / Med {t_med}°C | +{incremento_mm} mm (hoy: {precip_acum} mm){txt_grosor}"

        if nevando_ahora:
            if registro_nieve is None:
                estado["nevando"][nombre] = {"inicio_ts": ahora_ts, "ultimo_aviso_ts": ahora_ts}
                empieza_nevar.append(f"• <b>{nombre}</b> ({detalle})")
            else:
                if ahora_ts - registro_nieve["ultimo_aviso_ts"] >= 3500:
                    horas_lleva = round((ahora_ts - registro_nieve["inicio_ts"]) / 3600, 1)
                    estado["nevando"][nombre]["ultimo_aviso_ts"] = ahora_ts
                    sigue_nevando.append(f"• <b>{nombre}</b>: lleva ~{horas_lleva}h ({detalle})")
        else:
            if registro_nieve is not None:
                duracion_min = int((ahora_ts - registro_nieve["inicio_ts"]) / 60)
                horas = duracion_min // 60
                mins = duracion_min % 60
                duracion_txt = f"{horas}h {mins}m" if horas > 0 else f"{mins} min"
                del estado["nevando"][nombre]
                deja_nevar.append(f"• <b>{nombre}</b> (duración: {duracion_txt} | Acum. hoy: {precip_acum} mm{txt_grosor})")

    nuevas_previsiones = []
    try:
        datos_prev = consultar_open_meteo_prevision()
        for idx, punto in enumerate(PUNTOS_PREVISION):
            nombre = punto["nombre"]
            horario = datos_prev[idx]["hourly"]
            bloques = analizar_prevision_horas(
                horario["time"],
                horario["temperature_2m"],
                horario["precipitation"],
                horario["snowfall"],
                horario["weather_code"]
            )
            if bloques:
                primer_bloque = bloques[0]
                firma_prevision = f"{primer_bloque[0]}_{primer_bloque[1]}"
                if estado["prevision"].get(nombre) != firma_prevision:
                    estado["prevision"][nombre] = firma_prevision
                    txt_bloques = []
                    for b_ini, b_fin, b_cm in bloques:
                        acum = f" (~{b_cm} cm)" if b_cm > 0 else " (débil)"
                        txt_bloques.append(
                            f"   ↳ {formatear_fecha_corta(b_ini)} a {formatear_fecha_corta(b_fin)}{acum}"
                        )
                    nuevas_previsiones.append(f"• <b>{nombre}</b>\n" + "\n".join(txt_bloques))
            else:
                estado["prevision"].pop(nombre, None)
    except Exception as e:
        print(f"[ERROR previsión Open-Meteo]: {e}")

    guardar_estado(estado)

    if empieza_nevar:
        enviar_telegram("❄️ <b>¡EMPIEZA A NEVAR! (Sensores Meteocat)</b>\n\n" + "\n".join(empieza_nevar))
    if sigue_nevando:
        enviar_telegram("🌨️ <b>PARTE HORARIO: SIGUE NEVANDO</b>\n\n" + "\n".join(sigue_nevando))
    if deja_nevar:
        enviar_telegram("🌤️ <b>HA DEJADO DE NEVAR</b>\n\n" + "\n".join(deja_nevar))
    if nuevas_previsiones:
        enviar_telegram("📅 <b>NUEVA PREVISIÓN DE NIEVE (48h)</b>\n\n" + "\n".join(nuevas_previsiones))


if __name__ == "__main__":
    ejecutar_una_pasada()
