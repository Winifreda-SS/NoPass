import os
import sys

# En el .exe, Playwright buscaría Chromium dentro del propio exe, se le indica que use el instalado en el equipo
if getattr(sys, 'frozen', False):
    os.environ.setdefault("PLAYWRIGHT_BROWSERS_PATH", os.path.join(
        os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"), "ms-playwright"))

# ==================================================================
# VENTANA DE TERMINAL INDEPENDIENTE ("MODO KIOSCO")
# ==================================================================
if len(sys.argv) == 1:
    # Si el monitor ya está corriendo de fondo, solo se le pide que muestre su ventana y no se abre otra terminal
    # (el puerto es el mismo de PUERTO_MONITOR, más abajo)
    try:
        import socket as _socket
        with _socket.create_connection(("127.0.0.1", 47653), timeout=0.6) as _conexion:
            _conexion.sendall(b"mostrar")
        sys.exit()
    except OSError:
        pass

    if getattr(sys, 'frozen', False):
        # El .exe ya trae su propia consola, se pinta ahí mismo y sigue, así no se descomprime dos veces
        os.system('title NoPass - TECNM AMBAR & color 0A')
    else:
        # Ejecución local con Python puro
        script_path = os.path.abspath(__file__)
        python_exe = sys.executable
        comando = f'start "NoPass - TECNM AMBAR" cmd /c "color 0A & "{python_exe}" "{script_path}" run"'
        os.system(comando)
        sys.exit()

# ==================================================================
# INICIO DEL SCRIPT REAL
# ==================================================================
import asyncio
import json
import queue
import re
import shutil
import socket
import subprocess
import threading
import time
import traceback
import urllib.request
from datetime import datetime
from playwright.async_api import async_playwright

try:
    import colorama
    colorama.init()
except ImportError:
    pass

# Si la salida no es una consola real, el banner con caracteres especiales no debe tumbar el programa
for _flujo in (sys.stdout, sys.stderr):
    try:
        _flujo.reconfigure(errors="replace")
    except Exception:
        pass

# Estilos de color ANSI
G = "\033[92m"  # Verde
C = "\033[96m"  # Cian
Y = "\033[93m"  # Amarillo
R = "\033[91m"  # Rojo
B = "\033[1m"   # Negrita
W = "\033[0m"   # Reset

def limpiar_pantalla():
    os.system('cls' if os.name == 'nt' else 'clear')

def banner():
    limpiar_pantalla()
    print(f"""{G}{B}
  ████████╗███████╗██████╗ ███╗   ██╗███╗   ███╗
  ╚══██╔══╝██╔════╝██╔════╝████╗  ██║████╗ ████║
     ██║   █████╗  ██║     ██╔██╗ ██║██╔████╔██║
     ██║   ██╔══╝  ██║     ██║╚██╗██║██║╚██╔╝██║
     ██║   ███████╗╚██████╗██║ ╚████║██║ ╚═╝ ██║
     ╚═╝   ╚══════╝ ╚═════╝╚═╝  ╚═══╝╚═╝     ╚═╝
  ███████╗███╗   ██╗███████╗███████╗███╗   ██╗█████╗ ██████╗  █████╗ 
  ██╔════╝████╗  ██║██╔════╝██╔════╝████╗  ██║██╔══██╗██╔══██╗██╔══██╗
  █████╗  ██╔██╗ ██║███████╗█████╗  ██╔██╗ ██║███████║██║  ██║███████║
  ██╔══╝  ██║╚██╗██║╚════██║██╔══╝  ██║╚██╗██║██╔══██║██║  ██║██╔══██║
  ███████╗██║ ╚████║███████║███████╗██║ ╚████║██║  ██║██████╔╝██║  ██║
  ╚══════╝╚═╝  ╚═╝╚══════╚══════╚═╝  ╚═╝╚═╝  ╚═╝╚═╝  ╚═╝  ╚═╝
{W}""")

def barra_progreso(actual, total, tarea="Procesando", ancho=30):
    porcentaje = actual / total if total > 0 else 1.0
    lleno = int(ancho * porcentaje)
    barra = "█" * lleno + "░" * (ancho - lleno)
    sys.stdout.write(f"\r{C}[*] {tarea:<32}: [{G}{barra}{C}] {int(porcentaje * 100):>3}%{W}")
    sys.stdout.flush()
    if actual >= total:
        print()

# ==================================================================
# CONFIGURACIÓN COMPARTIDA (terminal y monitor en segundo plano)
# ==================================================================
VERSION = "1.0.1"
REPO_GITHUB = "Winifreda-SS/NoPass"   # de aquí se buscan las actualizaciones
NOMBRE_EXE_ANTERIOR = "NoPass_anterior.exe"

URL_CALIFICACIONES = "https://ensenada.ambar.tecnm.mx/estudiantes/calificaciones"
URL_HORARIO = "https://ensenada.ambar.tecnm.mx/estudiantes/horario"
URL_LOGIN = (
    "https://ensenada.ambar.tecnm.mx/auth/Authorization/Login"
    "?ReturnUrl=%2Fauth%2Fconnect%2Fauthorize%3Fclient_id%3Destudiantes-spa"
    "%26redirect_uri%3Dhttps%253A%252F%252Fensenada.ambar.tecnm.mx%252Festudiantes%252Foidc-callback"
    "%26response_type%3Dcode%26scope%3Dopenid%2520profile%2520api-planteles%2520api-escolares%2520offline_access"
)
USER_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36"
ARGS_CHROMIUM = ["--no-sandbox", "--disable-setuid-sandbox", "--disable-blink-features=AutomationControlled"]

# velocidad de red -> (timeout_ms, pausa_ms, max_reintentos)
PERFILES_RED = {"1": (30000, 300, 3), "2": (60000, 600, 5), "3": (90000, 1200, 10)}

PUERTO_MONITOR = 47653      # puerto local, solo sirve para saber si el monitor ya está corriendo
MIN_INTERVALO_MIN = 15      # no tiene sentido (ni es amable con el servidor) revisar más seguido
REINTENTO_S = 300           # si falla una revisión, se reintenta a los 5 minutos
VACIAS = {"", "-", "--", "—", "–", "N/A", "S/C"}


async def abrir_navegador(p):
    browser = await p.chromium.launch(headless=True, args=ARGS_CHROMIUM)
    context = await browser.new_context(user_agent=USER_AGENT, viewport={"width": 1280, "height": 720})
    page = await context.new_page()
    return browser, page


async def en_mantenimiento(page):
    """AMBAR en mantenimiento manda todas sus rutas a "/" con una página fija: h2.titulo "Estamos en mantenimiento."
    (responde 200 como si todo estuviera bien, por eso se revisa el texto)."""
    try:
        texto = await page.locator("body").inner_text(timeout=3000)
    except Exception:
        return False
    return "en mantenimiento" in texto.lower()


async def login_ambar(page, numero_control, contraseña, timeout_ms, progreso=None, esperas=15):
    """Inicia sesión en AMBAR y regresa "ok", "credenciales" (AMBAR las rechazó), "tiempo" (no respondió a tiempo)
    o "mantenimiento" (AMBAR muestra su página de mantenimiento, no se manda ninguna credencial)."""
    def avisar(n, texto):
        if progreso:
            progreso(n, texto)

    avisar(1, "Conectando servidor AMBAR")
    await page.goto(URL_LOGIN, timeout=timeout_ms)
    if await en_mantenimiento(page):
        return "mantenimiento"

    avisar(2, "Inyectando credenciales")
    await page.locator("input").nth(0).fill(numero_control)
    await page.locator("input").nth(1).fill(contraseña)
    await page.get_by_role("button", name="Iniciar sesión").click()

    avisar(3, "Validando sesión OAuth2/OIDC")
    intentos_espera = 0
    while intentos_espera < esperas:
        if await page.locator("text=/incorrect|inválid|error|denegado/i").is_visible() or await page.locator(".validation-summary-errors").is_visible():
            return "credenciales"

        if "oidc-callback" in page.url or ("/estudiantes" in page.url and "Login" not in page.url):
            return "ok"

        await page.wait_for_timeout(500)
        intentos_espera += 1

    return "tiempo" if "Login" in page.url else "ok"


async def esperar_sesion(page, timeout_ms):
    """Deja que termine la redirección OIDC después del login, igual que hace el menú normal."""
    tiempo_redireccion = 0
    while ("oidc-callback" in page.url or "Login" in page.url) and tiempo_redireccion < 20:
        await page.wait_for_timeout(500)
        tiempo_redireccion += 1

    if not page.url.endswith("/estudiantes/") and not page.url.endswith("/estudiantes"):
        await page.goto("https://ensenada.ambar.tecnm.mx/estudiantes/", timeout=timeout_ms)
        await page.wait_for_load_state("networkidle", timeout=10000)


async def extraer_calificaciones(page, timeout_ms, pausa_ms, max_reintentos):
    """Abre la vista de calificaciones y regresa la lista de materias con sus notas, o None si no cargó."""
    datos_cargados = False
    for intento in range(max_reintentos):
        try:
            await page.goto(URL_CALIFICACIONES, timeout=timeout_ms)
            await page.wait_for_selector('[data-testid="contenedor-materias"]', timeout=timeout_ms)
            await page.wait_for_timeout(300)
            datos_cargados = True
            break
        except Exception:
            await page.wait_for_timeout(1000)

    if not datos_cargados:
        return None

    paneles = page.locator('[data-testid^="materias-"]')
    total_materias = await paneles.count()

    datos_extraidos = []

    for i in range(total_materias):
        panel = paneles.nth(i)
        boton = panel.locator("button.v-expansion-panel-title")

        nombre_materia = (await boton.inner_text()).strip()

        esta_abierto = await boton.get_attribute("aria-expanded")
        if esta_abierto == "false":
            await boton.click()
            await page.wait_for_timeout(pausa_ms)

        texto_panel = await panel.inner_text()
        lineas = [l.strip() for l in texto_panel.split("\n") if l.strip()]

        clave, grupo, docente, creditos = "N/A", "N/A", "N/A", "N/A"
        try:
            if "Clave:" in texto_panel:
                match_clave = re.search(r'Clave:\s*([A-Z0-9]+)', texto_panel)
                if match_clave: clave = match_clave.group(1)
            if "Grupo:" in texto_panel:
                match_grupo = re.search(r'Grupo:\s*([A-Z0-9]+)', texto_panel)
                if match_grupo: grupo = match_grupo.group(1)
            if "Docente:" in texto_panel:
                match_docente = re.search(r'Docente:\s*([^\n]+)', texto_panel)
                if match_docente: docente = match_docente.group(1).strip()
            if "Créditos:" in texto_panel:
                match_cred = re.search(r'Créditos:\s*(\d+)', texto_panel)
                if match_cred: creditos = match_cred.group(1)
        except Exception:
            pass

        idx_calif = next((idx for idx, l in enumerate(lineas) if "calificaciones" in l.lower()), -1)

        encabezados = []
        calificaciones = []

        if idx_calif != -1:
            bloque_calif = lineas[idx_calif + 1:]
            for linea in bloque_calif:
                es_encabezado = re.findall(r'\b(U\d{2}|Final)\b', linea)
                if es_encabezado:
                    encabezados.extend(es_encabezado)
                else:
                    if encabezados and len(calificaciones) < len(encabezados):
                        calificaciones.append(linea)

        datos_extraidos.append({
            "materia": nombre_materia,
            "clave": clave,
            "grupo": grupo,
            "docente": docente,
            "creditos": creditos,
            "encabezados": encabezados,
            "calificaciones": calificaciones
        })

    return datos_extraidos


async def leer_calificaciones_ambar(numero_control, contraseña, timeout_ms, pausa_ms, max_reintentos):
    """Una lectura completa e independiente: abre el navegador, entra, lee las notas y lo cierra.
    Regresa (estado, datos) con estado "ok", "credenciales", "mantenimiento" o "red"."""
    async with async_playwright() as p:
        browser, page = await abrir_navegador(p)
        try:
            resultado = await login_ambar(page, numero_control, contraseña, timeout_ms, esperas=40)
            if resultado in ("credenciales", "mantenimiento"):
                return resultado, None
            if resultado != "ok":
                return "red", None

            await esperar_sesion(page, timeout_ms)
            datos = await extraer_calificaciones(page, timeout_ms, pausa_ms, max_reintentos)
            return ("ok", datos) if datos else ("red", None)
        finally:
            await browser.close()


# ==================================================================
# COPIA DE CALIFICACIONES Y COMPARACIÓN
# ==================================================================
def base_appdata():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".local", "share")
    return os.path.join(base, "AmbarMonitor")


def carpeta_datos():
    carpeta = base_appdata()
    os.makedirs(carpeta, exist_ok=True)
    return carpeta


def base_codigo():
    if getattr(sys, 'frozen', False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def ruta_icono():
    """IconoAmbar.ico, dentro del .exe (sys._MEIPASS) o junto al código."""
    base = getattr(sys, "_MEIPASS", base_codigo())
    ruta = os.path.join(base, "IconoAmbar.ico")
    return ruta if os.path.exists(ruta) else None


def carpeta_logs():
    """Carpeta log_Calificaciones junto al código (o junto al .exe). Si ahí no se puede escribir, usa la de AppData."""
    carpeta = os.path.join(base_codigo(), "log_Calificaciones")
    try:
        os.makedirs(carpeta, exist_ok=True)
        prueba = os.path.join(carpeta, ".escritura")
        with open(prueba, "w") as f:
            f.write("")
        os.remove(prueba)
        return carpeta
    except OSError:
        return carpeta_datos()


def migrar_copia_antigua(destino):
    """Si la copia de calificaciones quedó en AppData o en la carpeta Logs de una versión anterior, se trae aquí."""
    if os.path.exists(destino):
        return
    nombre = os.path.basename(destino)
    for vieja in (os.path.join(base_appdata(), nombre), os.path.join(base_codigo(), "Logs", nombre)):
        if os.path.exists(vieja) and os.path.abspath(vieja) != os.path.abspath(destino):
            try:
                shutil.copy2(vieja, destino)
                os.remove(vieja)
                registrar(f"Copia de calificaciones traída desde {vieja}")
            except OSError:
                registrar_error(traceback.format_exc())
            return


def ruta_instantanea(numero_control):
    seguro = re.sub(r"[^\w-]", "_", numero_control)
    destino = os.path.join(carpeta_logs(), f"calificaciones_{seguro}.json")
    migrar_copia_antigua(destino)
    return destino


def registrar(texto):
    """El monitor corre sin consola, así que lo que hace se anota en monitor.log para poder revisarlo."""
    try:
        with open(os.path.join(carpeta_logs(), "monitor.log"), "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {texto}\n")
    except Exception:
        pass


def registrar_error(texto):
    registrar(f"ERROR {texto}")


def cargar_instantanea(ruta):
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            return json.load(f)["materias"]
    except Exception:
        return None


HISTORIAL_MAX = 500


def guardar_instantanea(ruta, materias, cambios=None):
    """Guarda la copia contra la que se compara, con la hora de la última revisión, el último cambio y el historial.
    Si no se pasan cambios, el último cambio y el historial que ya estaban guardados se conservan."""
    ahora = datetime.now().isoformat(timespec="seconds")
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            previo = json.load(f)
    except Exception:
        previo = {}
    ultimo_cambio = previo.get("ultimo_cambio") if isinstance(previo.get("ultimo_cambio"), dict) else None
    historial = previo.get("historial") if isinstance(previo.get("historial"), list) else None
    if historial is None:
        historial = [ultimo_cambio] if ultimo_cambio else []

    if cambios:
        ultimo_cambio = {"fecha": ahora, "cambios": [list(c) for c in cambios]}
        historial = (historial + [ultimo_cambio])[-HISTORIAL_MAX:]

    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"ultima_revision": ahora, "ultimo_cambio": ultimo_cambio, "historial": historial,
                   "materias": materias}, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ruta)


def marcar_revision(ruta, materias):
    """Revisión sin cambios: la copia se queda igual y solo se actualiza la hora de la última revisión."""
    guardar_instantanea(ruta, materias)


def leer_ultimo_cambio(ruta):
    """Regresa (fecha, grupos) del último cambio guardado en la copia, por si el monitor se reinició."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            ultimo = json.load(f)["ultimo_cambio"]
        cambios = [tuple(c) for c in ultimo["cambios"]]
        return datetime.fromisoformat(ultimo["fecha"]), agrupar_cambios(cambios)
    except Exception:
        return None


def cargar_historial(ruta):
    """Cambios guardados en la copia, del más reciente al más antiguo: [(fecha, grupos), ...]."""
    try:
        with open(ruta, "r", encoding="utf-8") as f:
            historial = json.load(f).get("historial") or []
        salida = []
        for entrada in historial:
            cambios = [tuple(c) for c in entrada["cambios"]]
            salida.append((datetime.fromisoformat(entrada["fecha"]), agrupar_cambios(cambios)))
        return salida[::-1]
    except Exception:
        return []


def texto_cambio(cambio):
    materia, unidad, antes, ahora = cambio
    if unidad is None:
        return f"Cambio: {materia}, materia nueva"
    return f"Cambio: {materia}, {unidad}: {antes} → {ahora}"


def a_instantanea(datos_extraidos):
    """Convierte la lectura en {materia: {"U01": "85", ..., "Final": "-"}}, que es lo que se guarda y se compara."""
    instantanea = {}
    for d in datos_extraidos:
        nombre = d["materia"]
        base, n = nombre, 2
        while nombre in instantanea:
            nombre = f"{base} ({n})"
            n += 1
        instantanea[nombre] = dict(zip(d["encabezados"], d["calificaciones"]))
    return instantanea


def es_vacia(valor):
    return str(valor).strip() in VACIAS


def normalizar(valor):
    return "-" if es_vacia(valor) else str(valor).strip()


def comparar(anterior, actual):
    """Regresa una lista de (materia, unidad, antes, ahora). Si la materia es nueva, unidad va en None."""
    cambios = []
    for materia, notas in actual.items():
        previas = anterior.get(materia)
        if previas is None:
            cambios.append((materia, None, None, None))
            continue
        for unidad in {**previas, **notas}:
            antes = normalizar(previas.get(unidad, "-"))
            ahora = normalizar(notas.get(unidad, "-"))
            if antes != ahora:
                cambios.append((materia, unidad, antes, ahora))
    return cambios


def agrupar_cambios(cambios):
    """Junta los cambios por materia para el aviso: [(materia, "U02: 85  ·  Final: 70 → 75"), ...]"""
    grupos = {}
    for materia, unidad, antes, ahora in cambios:
        if unidad is None:
            texto = "Materia nueva en tu lista"
        elif es_vacia(antes):
            texto = f"{unidad}: {ahora}"
        else:
            texto = f"{unidad}: {antes} → {ahora}"
        grupos.setdefault(materia, []).append(texto)
    return [(materia, "  ·  ".join(textos)) for materia, textos in grupos.items()]

# ==================================================================
# PANEL EN PRIMER PLANO (lo que hacía el programa de terminal)
# ==================================================================
DIAS_SEMANA = ["Lun", "Mar", "Mie", "Jue", "Vie", "Sab", "Dom"]
ORDEN_DIAS = {d: i for i, d in enumerate(DIAS_SEMANA, start=1)}


def construir_matriz_texto(columnas, tabla_final, nombre, control, fecha):
    anchos = []
    for i in range(len(columnas)):
        max_len = len(columnas[i])
        for fila in tabla_final:
            max_len = max(max_len, len(str(fila[i])))
        anchos.append(max_len + 2)

    linea_sep = "+" + "+".join("-" * w for w in anchos) + "+"

    texto = f"=== MATRIZ DE CALIFICACIONES ===\n"
    texto += f"Alumno: {nombre}\n"
    texto += f"No. Control: {control} | Fecha de extracción: {fecha}\n\n"
    texto += linea_sep + "\n"
    texto += "|" + "|".join(f" {columnas[i]:<{anchos[i]-1}}" for i in range(len(columnas))) + "|\n"
    texto += linea_sep + "\n"
    for fila in tabla_final:
        texto += "|" + "|".join(f" {str(fila[i]):<{anchos[i]-1}}" for i in range(len(fila))) + "|\n"
    texto += linea_sep + "\n"
    return texto


def tabla_de_calificaciones(datos_extraidos):
    """Arma las columnas (Materia, U01..Unn, Final) y una fila por materia, como en la terminal original."""
    max_unidades = 0
    for d in datos_extraidos:
        max_unidades = max(max_unidades, len([h for h in d["encabezados"] if h.startswith("U")]))
    columnas = ["Materia"] + [f"U{i:02d}" for i in range(1, max_unidades + 1)] + ["Final"]
    tabla_final = []
    for d in datos_extraidos:
        mapa_calif = dict(zip(d["encabezados"], d["calificaciones"]))
        tabla_final.append([d["materia"]] + [mapa_calif.get(col, "-") for col in columnas[1:]])
    return columnas, tabla_final


def obtener_nombre_completo(nombre_corto, lista_nombres_completos):
    palabras_corto = nombre_corto.replace(".", "").strip().split()
    mejor_coincidencia = nombre_corto
    for oficial in lista_nombres_completos:
        oficial_limpio = oficial.replace(".", "").strip()
        if all(p in oficial_limpio for p in palabras_corto) and len(oficial) >= len(mejor_coincidencia):
            mejor_coincidencia = oficial
    return mejor_coincidencia


def construir_tabla_horario_vertical(horario_registrado):
    clases_ordenadas = sorted(horario_registrado, key=lambda x: (ORDEN_DIAS.get(x['dia'], 8), x['hora']))
    if not clases_ordenadas:
        return "No hay horarios registrados."

    columnas = ["Día", "Hora", "Materia", "Aula"]
    filas = [[cl['dia'], cl['hora'], cl['materia'][:70].strip(), cl['aula'].replace("Aula:", "").strip()]
             for cl in clases_ordenadas]
    anchos = [len(c) for c in columnas]
    for fila in filas:
        for i, val in enumerate(fila):
            anchos[i] = max(anchos[i], len(str(val)))
    anchos = [w + 2 for w in anchos]
    linea_sep = "+" + "+".join("-" * w for w in anchos) + "+"

    texto = f"\n=== HORARIO SEMESTRAL ===\n" + linea_sep + "\n"
    texto += "|" + "|".join(f" {columnas[i]:<{anchos[i]-1}}" for i in range(len(columnas))) + "|\n"
    texto += linea_sep + "\n"
    dia_actual = None
    for fila in filas:
        if dia_actual is not None and fila[0] != dia_actual:
            texto += linea_sep + "\n"
        dia_actual = fila[0]
        texto += "|" + "|".join(f" {str(fila[i]):<{anchos[i]-1}}" for i in range(len(fila))) + "|\n"
    texto += linea_sep + "\n"
    return texto


def carpeta_exportaciones():
    carpeta = os.path.join(base_codigo(), "Exportaciones")
    os.makedirs(carpeta, exist_ok=True)
    return carpeta


def fuente_para_png():
    """La primera fuente .ttf u .otf que haya junto al programa o en la carpeta Exportaciones."""
    for carpeta in (base_codigo(), carpeta_exportaciones(), os.getcwd()):
        try:
            for archivo in os.listdir(carpeta):
                if archivo.lower().endswith(('.ttf', '.otf')):
                    return os.path.join(carpeta, archivo)
        except OSError:
            pass
    return None


def crear_imagen_tabla(columnas, tabla_datos, nombre, control, fecha, nombre_archivo="matriz_calificaciones"):
    """Guarda la matriz como PNG en la carpeta Exportaciones y regresa la ruta."""
    import textwrap
    import matplotlib
    matplotlib.use("Agg")   # sin ventana, solo genera el archivo
    import matplotlib.pyplot as plt
    import matplotlib.font_manager as fm

    ruta_fuente = fuente_para_png()
    fuente_personalizada = fm.FontProperties(fname=ruta_fuente) if ruta_fuente else None

    n_cols = len(columnas)
    materia_width = 0.42
    grade_width = (1.0 - materia_width) / (n_cols - 1) if n_cols > 1 else 0.58
    col_widths = [materia_width] + [grade_width] * (n_cols - 1)

    tabla_datos_wrapped = []
    for fila in tabla_datos:
        fila_copia = list(fila)
        fila_copia[0] = textwrap.fill(str(fila_copia[0]), width=30)
        tabla_datos_wrapped.append(fila_copia)

    fig, ax = plt.subplots(figsize=(14, len(tabla_datos_wrapped) * 0.9 + 2.2))
    titulo_kwargs = {'fontsize': 13, 'fontweight': 'bold', 'color': '#1976D2', 'y': 0.96}
    if fuente_personalizada:
        titulo_kwargs['fontproperties'] = fuente_personalizada
    fig.suptitle(f"Alumno: {nombre} | No. Control: {control}\nFecha de extracción: {fecha}", **titulo_kwargs)
    ax.axis('tight')
    ax.axis('off')

    tabla = ax.table(cellText=tabla_datos_wrapped, colLabels=columnas, colWidths=col_widths, loc='center', cellLoc='center')
    tabla.auto_set_font_size(False)
    tabla.set_fontsize(10)
    tabla.scale(1.0, 2.3)
    for (row, col), cell in tabla.get_celld().items():
        if fuente_personalizada:
            cell.get_text().set_fontproperties(fuente_personalizada)
        if row == 0:
            cell.set_text_props(weight='bold', color='white')
            cell.set_facecolor('#1976D2')
        else:
            cell.set_facecolor('#f8f9fa' if row % 2 == 0 else '#ffffff')
        if col == 0 and row > 0:
            cell.set_text_props(ha='left')

    nombre_archivo = re.sub(r'[<>:"/\\|?*]', "_", nombre_archivo).strip() or "matriz_calificaciones"
    if not nombre_archivo.lower().endswith(".png"):
        nombre_archivo += ".png"
    ruta = os.path.join(carpeta_exportaciones(), nombre_archivo)
    plt.savefig(ruta, bbox_inches='tight', dpi=300)
    plt.close()
    return ruta


async def extraer_nombre_alumno(page):
    """Búsqueda del nombre del alumno con varios selectores de respaldo (igual que la terminal original)."""
    for selector in ['[data-testid="alumno-card-nombre"]', '.v-card-text .text-h6', '.user-name',
                     'header .font-weight-bold', 'span.text-subtitle-1']:
        try:
            elemento = page.locator(selector).first
            if await elemento.is_visible(timeout=2000):
                texto = (await elemento.inner_text()).strip()
                if texto and len(texto) > 3 and "AMBAR" not in texto.upper():
                    return texto
        except Exception:
            continue
    return "Alumno AMBAR"


async def extraer_horario(page, timeout_ms, nombres_oficiales, progreso=None):
    """Lee la tabla de /estudiantes/horario y regresa [{"dia", "hora", "materia", "aula"}, ...]."""
    await page.goto(URL_HORARIO, timeout=timeout_ms)
    await page.wait_for_load_state("networkidle", timeout=timeout_ms)
    await page.wait_for_selector('[data-testid="horario-card"]', timeout=timeout_ms)
    await page.wait_for_timeout(400)
    if progreso:
        progreso()

    filas_tabla = page.locator('.v-table__wrapper table tbody tr')
    total_filas = await filas_tabla.count()
    horario_registrado = []
    for f in range(total_filas):
        celdas = filas_tabla.nth(f).locator('td')
        total_celdas = await celdas.count()
        if total_celdas == 0:
            continue
        hora_bloque = (await celdas.nth(0).inner_text()).strip()
        for d_idx in range(1, min(total_celdas, len(DIAS_SEMANA) + 1)):
            texto_celda = await celdas.nth(d_idx).inner_text()
            if "Aula:" in texto_celda:
                lineas_celda = [l.strip() for l in texto_celda.split("\n") if l.strip()]
                materia_corto = lineas_celda[0] if lineas_celda else "MATERIA"
                horario_registrado.append({
                    "dia": DIAS_SEMANA[d_idx - 1],
                    "hora": hora_bloque,
                    "materia": obtener_nombre_completo(materia_corto, nombres_oficiales),
                    "aula": lineas_celda[1] if len(lineas_celda) > 1 else "Aula: N/A",
                })
    return horario_registrado


def pausa_enter(texto="Presione ENTER para volver al panel..."):
    input(f"\n{Y}{texto}{W}")


async def panel_calificaciones(page, numero_control, nombre_alumno, perfil, cache):
    timeout_ms, pausa_ms, max_reintentos = perfil
    limpiar_pantalla()
    print(f"{C}[*] Cargando calificaciones desde AMBAR...{W}\n")
    datos_extraidos = await extraer_calificaciones(page, timeout_ms, pausa_ms, max_reintentos)
    if not datos_extraidos:
        print(f"{R}[!] No se pudo cargar la vista. Puede ser la red o que la sesión caducó, cierre y abra el panel otra vez.{W}")
        pausa_enter()
        return
    cache["nombres"] = [d["materia"] for d in datos_extraidos]

    columnas, tabla_final = tabla_de_calificaciones(datos_extraidos)
    fecha_extraccion = datetime.now().strftime("%d/%m/%Y %H:%M hrs")
    print(f"{G}{B}{construir_matriz_texto(columnas, tabla_final, nombre_alumno, numero_control, fecha_extraccion)}{W}")

    if input(f"{Y}[?] ¿Desea exportar la tabla como PNG? (s/n): {W}").strip().lower() == 's':
        nombre_archivo = input(f"{C}    Nombre del archivo (ej. mis_notas): {W}").strip() or "matriz_calificaciones"
        try:
            ruta = crear_imagen_tabla(columnas, tabla_final, nombre_alumno, numero_control, fecha_extraccion, nombre_archivo)
            print(f"{G}[✓] Imagen guardada en: {ruta}{W}\n")
        except Exception as e:
            registrar_error(traceback.format_exc())
            print(f"{R}[!] No se pudo crear la imagen: {e}{W}\n")

    while input(f"{Y}[?] ¿Desea ver el detalle de alguna materia? (s/n): {W}").strip().lower() == 's':
        print(f"\n{C}=== SELECCIÓN DE MATERIA ==={W}")
        for idx, mat in enumerate(datos_extraidos, start=1):
            print(f"  {Y}{idx}.{W} {mat['materia']}")
        seleccion = input(f"\n{C}Número de la materia (1-{len(datos_extraidos)}): {W}").strip()
        if seleccion.isdigit() and 1 <= int(seleccion) <= len(datos_extraidos):
            m = datos_extraidos[int(seleccion) - 1]
            print(f"\n{G}{B}=== DETALLE DE MATERIA ==={W}")
            print(f"  Materia  : {m['materia']}")
            print(f"  Clave    : {m['clave']}")
            print(f"  Grupo    : {m['grupo']}")
            print(f"  Docente  : {m['docente']}")
            print(f"  Créditos : {m['creditos']}")
            print(f"  Calificaciones:")
            for k, v in dict(zip(m['encabezados'], m['calificaciones'])).items():
                print(f"    • {k}: {v}")
            print(f"{C}--------------------------------------------------{W}")
        else:
            print(f"{R}[!] Opción no válida.{W}")


async def panel_horario(page, perfil, cache):
    timeout_ms, pausa_ms, max_reintentos = perfil
    limpiar_pantalla()
    print(f"{C}[*] Cargando información del horario...{W}\n")
    try:
        barra_progreso(1, 3, "Obteniendo nombres oficiales")
        if not cache.get("nombres"):
            datos = await extraer_calificaciones(page, timeout_ms, pausa_ms, 1)
            cache["nombres"] = [d["materia"] for d in datos or []]
        barra_progreso(2, 3, "Conectando al servidor AMBAR")
        horario_registrado = await extraer_horario(page, timeout_ms, cache["nombres"])
        barra_progreso(3, 3, "Horario listo")
    except Exception as e:
        registrar_error(traceback.format_exc())
        print(f"\n{R}[!] Error al cargar el horario: {e}{W}")
        pausa_enter()
        return

    print(f"{G}{B}{construir_tabla_horario_vertical(horario_registrado)}{W}")
    while True:
        print(f"\n{Y}[?] Filtros de horario:{W}")
        print(f"  {C}1.{W} Filtrar por día")
        print(f"  {C}2.{W} Filtrar por materia")
        print(f"  {C}3.{W} Volver al panel")
        op = input(f"\n{Y}Seleccione una opción (1-3): {W}").strip()

        if op == "1":
            print(f"\n{C}=== SELECCIONE UN DÍA ==={W}")
            for idx, dia in enumerate(DIAS_SEMANA, start=1):
                print(f"  {Y}{idx}.{W} {dia}")
            sel = input(f"\n{Y}Número de día (1-7): {W}").strip()
            if sel.isdigit() and 1 <= int(sel) <= 7:
                dia = DIAS_SEMANA[int(sel) - 1]
                print(f"\n{G}--- CLASES DEL DÍA: {dia} ---{W}")
                encontradas = sorted([cl for cl in horario_registrado if cl['dia'] == dia], key=lambda x: x['hora'])
                for cl in encontradas:
                    print(f"  • {cl['hora']} | {cl['materia']} ({cl['aula']})")
                if not encontradas:
                    print("  (Sin clases registradas este día)")
            else:
                print(f"{R}[!] Opción inválida.{W}")
        elif op == "2":
            materias_unicas = sorted(set(cl['materia'] for cl in horario_registrado))
            print(f"\n{C}=== SELECCIONE UNA MATERIA ==={W}")
            for idx, mat in enumerate(materias_unicas, start=1):
                print(f"  {Y}{idx}.{W} {mat}")
            sel = input(f"\n{Y}Número de materia (1-{len(materias_unicas)}): {W}").strip()
            if sel.isdigit() and 1 <= int(sel) <= len(materias_unicas):
                mat = materias_unicas[int(sel) - 1]
                print(f"\n{G}--- HORARIOS DE: {mat} ---{W}")
                for cl in sorted([cl for cl in horario_registrado if cl['materia'] == mat],
                                 key=lambda x: (ORDEN_DIAS.get(x['dia'], 8), x['hora'])):
                    print(f"  • [{cl['dia']}] {cl['hora']} ({cl['aula']})")
            else:
                print(f"{R}[!] Opción inválida.{W}")
        elif op == "3":
            return
        else:
            print(f"{R}[!] Opción no válida.{W}")


async def panel_ambar(numero_control, contraseña, perfil):
    """Terminal verde con el menú de calificaciones y horario, usando las credenciales del monitor."""
    timeout_ms = perfil[0]
    banner()
    print(f"{C}[*] Abriendo el panel con la sesión del monitor...{W}\n")
    barra_progreso(0, 5, "Iniciando motor de navegación")
    async with async_playwright() as p:
        browser, page = await abrir_navegador(p)
        try:
            try:
                resultado = await login_ambar(page, numero_control, contraseña, timeout_ms,
                                              progreso=lambda n, texto: barra_progreso(n, 5, texto))
            except Exception:
                resultado = "tiempo"
            if resultado == "credenciales":
                print(f"\n\n{R}{B}[!] AMBAR rechazó el usuario o la contraseña.{W}")
                pausa_enter("Presione ENTER para cerrar el panel...")
                return
            if resultado == "mantenimiento":
                print(f"\n\n{Y}{B}[!] AMBAR está en mantenimiento, intente más tarde.{W}")
                print(f"{C}    El monitor sigue de fondo y revisa solo cuando AMBAR regrese.{W}")
                pausa_enter("Presione ENTER para cerrar el panel...")
                return
            if resultado != "ok":
                print(f"\n\n{R}{B}[!] AMBAR no respondió a tiempo, revise su internet o intente más tarde.{W}")
                pausa_enter("Presione ENTER para cerrar el panel...")
                return

            barra_progreso(4, 5, "Extrayendo identidad del alumno")
            try:
                await esperar_sesion(page, timeout_ms)
                nombre_alumno = await extraer_nombre_alumno(page)
            except Exception:
                nombre_alumno = "Alumno AMBAR"
            barra_progreso(5, 5, "Acceso completado")
            await page.wait_for_timeout(500)

            cache = {}
            while True:
                banner()
                print(f"{C}{B}========================================{W}")
                print(f"{C}{B}        PANEL DE CONTROL NOPASS         {W}")
                print(f"{C}{B}========================================{W}")
                print(f"{G}  Usuario activo: {nombre_alumno}{W}")
                print(f"{C}  El monitor sigue revisando de fondo aunque cierre este panel.{W}\n")
                print(f"  {Y}[1]{W} Calificaciones (Matriz, PNG y Detalle)")
                print(f"  {Y}[2]{W} Horario de clases (Tabla y Filtros)")
                print(f"  {Y}[3]{W} Cerrar panel\n")
                opcion = input(f"{Y}Seleccione una opción (1-3): {W}").strip()
                if opcion == "1":
                    await panel_calificaciones(page, numero_control, nombre_alumno, perfil, cache)
                elif opcion == "2":
                    await panel_horario(page, perfil, cache)
                elif opcion == "3":
                    return
                else:
                    print(f"\n{R}[!] Opción no válida.{W}")
                    await page.wait_for_timeout(800)
        finally:
            try:
                await browser.close()
            except Exception:
                pass


def comando_propio(modo):
    """Cómo volver a ejecutar este mismo programa con un modo ("monitor", "panel")."""
    if getattr(sys, 'frozen', False):
        return [sys.executable, modo]
    return [sys.executable, os.path.abspath(__file__), modo]


def entorno_con_credenciales(numero_control, contraseña, modo_opcion, extra=None):
    entorno = dict(os.environ)
    entorno.update({"AMBAR_USER": numero_control, "AMBAR_PASS": contraseña, "AMBAR_RED": modo_opcion})
    entorno.update(extra or {})
    if getattr(sys, 'frozen', False):
        entorno["PYINSTALLER_RESET_ENVIRONMENT"] = "1"   # que el .exe hijo se descomprima por su cuenta
    return entorno


def lanzar_panel(numero_control, contraseña, modo_opcion):
    """Abre el panel en su propia terminal verde, las credenciales viajan por entorno igual que al monitor."""
    banderas = subprocess.CREATE_NEW_CONSOLE if os.name == "nt" else 0
    subprocess.Popen(comando_propio("panel"), env=entorno_con_credenciales(numero_control, contraseña, modo_opcion),
                     creationflags=banderas, close_fds=True)


def ejecutar_panel():
    numero_control = os.environ.pop("AMBAR_USER", "")
    contraseña = os.environ.pop("AMBAR_PASS", "")
    modo = os.environ.pop("AMBAR_RED", "2")
    if os.name == "nt":
        os.system('title NoPass - Panel AMBAR & color 0A')
    if not numero_control or not contraseña:
        print("El panel se abre desde la ventana del monitor (botón Abrir panel).")
        time.sleep(4)
        return
    try:
        asyncio.run(panel_ambar(numero_control, contraseña, PERFILES_RED.get(modo, PERFILES_RED["2"])))
    except (KeyboardInterrupt, EOFError):
        pass
    except Exception:
        registrar_error(traceback.format_exc())
        print(f"\n{R}[!] El panel se cerró por un error, quedó anotado en monitor.log{W}")
        time.sleep(5)

# ==================================================================
# ACTUALIZACIONES DESDE GITHUB
# ==================================================================
def version_tupla(texto):
    return tuple(int(n) for n in re.findall(r"\d+", texto or "")[:3]) or (0,)


def buscar_version_nueva():
    """Consulta el último release de GitHub. Regresa (version, url_del_exe, notas) si es más nuevo, o None.
    Si no hay internet o el repo no responde, lanza la excepción para que la ventana lo diga."""
    if not REPO_GITHUB:
        raise RuntimeError("Este programa no tiene configurado su repositorio de GitHub")
    peticion = urllib.request.Request(
        f"https://api.github.com/repos/{REPO_GITHUB}/releases/latest",
        headers={"Accept": "application/vnd.github+json", "User-Agent": f"NoPass/{VERSION}"})
    with urllib.request.urlopen(peticion, timeout=15) as r:
        datos = json.load(r)
    etiqueta = datos.get("tag_name", "")
    if version_tupla(etiqueta) <= version_tupla(VERSION):
        return None
    for archivo in datos.get("assets", []):
        if archivo.get("name", "").lower().endswith(".exe"):
            return etiqueta.lstrip("vV"), archivo["browser_download_url"], (datos.get("body") or "").strip()
    return None


def descargar_actualizacion(url, progreso=None):
    """Baja el .exe nuevo junto al actual con otro nombre y regresa su ruta."""
    destino = os.path.join(base_codigo(), "NoPass_nuevo.exe")
    parcial = destino + ".part"
    peticion = urllib.request.Request(url, headers={"User-Agent": f"NoPass/{VERSION}"})
    with urllib.request.urlopen(peticion, timeout=60) as r, open(parcial, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        bajado = 0
        while True:
            bloque = r.read(256 * 1024)
            if not bloque:
                break
            f.write(bloque)
            bajado += len(bloque)
            if progreso and total:
                progreso(int(bajado * 100 / total))
    if os.path.getsize(parcial) < 1024 * 1024:
        os.remove(parcial)
        raise RuntimeError("La descarga salió incompleta")
    os.replace(parcial, destino)
    return destino


def instalar_actualizacion(nuevo):
    """Windows deja renombrar un .exe que está corriendo: el actual pasa a NoPass_anterior.exe y el nuevo toma su lugar."""
    actual = sys.executable
    anterior = os.path.join(os.path.dirname(actual), NOMBRE_EXE_ANTERIOR)
    if os.path.exists(anterior):
        os.remove(anterior)
    os.replace(actual, anterior)
    try:
        os.replace(nuevo, actual)
    except OSError:
        os.replace(anterior, actual)   # si algo falla se regresa el que estaba
        raise
    return actual


def limpiar_exe_anterior():
    """Borra el .exe de la versión pasada que dejó una actualización (si todavía está en uso, se borra la próxima vez)."""
    if not getattr(sys, 'frozen', False):
        return
    for nombre in (NOMBRE_EXE_ANTERIOR, "NoPass_nuevo.exe.part"):
        try:
            os.remove(os.path.join(base_codigo(), nombre))
        except OSError:
            pass

# ==================================================================
# MONITOR DE CALIFICACIONES EN SEGUNDO PLANO
# ==================================================================
class MotorMonitor(threading.Thread):
    """Hilo que revisa las calificaciones cada cierto tiempo y las compara contra la última copia guardada."""

    def __init__(self, numero_control, contraseña, perfil, cola):
        super().__init__(daemon=True)
        self.numero_control = numero_control
        self.contraseña = contraseña
        self.timeout_ms, self.pausa_ms, self.max_reintentos = perfil
        self.cola = cola
        self.ruta = ruta_instantanea(numero_control)

        self.intervalo_s = 3600
        self.ultima = None
        self.proxima = None
        self.ultimo_ok = True
        self.mantenimiento = False
        self.detenido = False
        self.forzar = False
        self.despertar = threading.Event()
        self.fallos = 0
        self.fallos_credenciales = 0

    # ---- controles que usa la ventana ----
    def pedir_revision(self):
        self.forzar = True
        self.despertar.set()

    def reprogramar(self):
        self.proxima = (self.ultima or time.time()) + self.intervalo_s
        self.despertar.set()

    def detener(self):
        self.detenido = True
        self.despertar.set()

    # ---- ciclo principal ----
    def run(self):
        registrar(f"Monitor iniciado, revisa cada {self.intervalo_s // 60} min")
        while not self.detenido:
            try:
                exito = self.revisar()
            except Exception:
                registrar_error(traceback.format_exc())
                self.fallos += 1
                exito = False

            self.ultima = time.time()
            self.ultimo_ok = exito
            if self.detenido:
                break

            if exito or self.fallos >= 3:
                self.proxima = self.ultima + self.intervalo_s
            else:
                self.proxima = self.ultima + min(REINTENTO_S, self.intervalo_s)

            self.cola.put(("estado",))
            self.esperar_proxima()

    def esperar_proxima(self):
        # Se usa la hora del reloj y no un sleep largo, así al despertar la laptop revisa de inmediato
        while not self.detenido and not self.forzar:
            restante = self.proxima - time.time()
            if restante <= 0:
                break
            self.despertar.wait(timeout=min(restante, 60))
            self.despertar.clear()
        self.forzar = False

    def leer(self):
        """Una lectura nueva con sesión nueva (así no importa si la sesión anterior ya caducó)."""
        try:
            estado, datos = asyncio.run(leer_calificaciones_ambar(
                self.numero_control, self.contraseña, self.timeout_ms, self.pausa_ms, self.max_reintentos
            ))
        except Exception:
            registrar_error(traceback.format_exc())
            return "red", None

        if estado == "ok":
            return "ok", a_instantanea(datos)
        return estado, None

    def revisar(self):
        self.cola.put(("revisando",))
        estado, nueva = self.leer()

        # Mantenimiento no es falla: no se cuenta, no se reintenta a los 5 min y la copia se queda igual
        estaba = self.mantenimiento
        self.mantenimiento = estado == "mantenimiento"
        if self.mantenimiento:
            registrar("Revisión: AMBAR está en mantenimiento, se vuelve a intentar en la próxima revisión")
            if not estaba:
                self.cola.put(("mantenimiento",))
            return True
        if estaba:
            registrar("AMBAR ya salió de mantenimiento")

        if estado == "credenciales":
            # Una vez se perdona (AMBAR a veces responde raro), a la segunda se detiene para no arriesgar bloqueos
            self.fallos_credenciales += 1
            registrar(f"Revisión: AMBAR rechazó las credenciales (intento {self.fallos_credenciales})")
            if self.fallos_credenciales >= 2:
                self.detenido = True
                self.cola.put(("credenciales",))
            return False
        self.fallos_credenciales = 0

        if estado != "ok":
            self.fallos += 1
            registrar(f"Revisión: falló la lectura ({estado}), fallos seguidos: {self.fallos}")
            return False
        self.fallos = 0

        previa = cargar_instantanea(self.ruta)
        if previa is None:
            guardar_instantanea(self.ruta, nueva)
            registrar(f"Revisión: copia inicial guardada, {len(nueva)} materias")
            self.cola.put(("inicio", len(nueva)))
            return True

        cambios = comparar(previa, nueva)
        if cambios:
            # Segunda lectura para descartar una página que cargó a medias y parece un cambio falso
            time.sleep(20)
            estado2, nueva2 = self.leer()
            if estado2 != "ok":
                self.fallos += 1
                registrar("Revisión: hubo un cambio pero no se pudo confirmar, se reintenta pronto")
                return False
            cambios = comparar(previa, nueva2)
            if cambios:
                guardar_instantanea(self.ruta, nueva2, cambios)
                for cambio in cambios:
                    registrar(texto_cambio(cambio))
                registrar(f"Revisión: {len(cambios)} cambio(s) confirmado(s), aviso mostrado")
                self.cola.put(("cambios", cambios))
            else:
                marcar_revision(self.ruta, nueva2)
                registrar("Revisión: el cambio no se confirmó en la segunda lectura, se ignora")
        else:
            marcar_revision(self.ruta, nueva)
            registrar("Revisión: sin cambios")
        return True


COLOR_FONDO = "#0d1117"
COLOR_TEXTO = "#e6edf3"
COLOR_SUAVE = "#8b949e"
COLOR_VERDE = "#3fb950"
COLOR_AZUL = "#58a6ff"
COLOR_ROJO = "#f85149"
COLOR_BOTON = "#21262d"


def texto_intervalo(minutos):
    if minutos % 60 == 0:
        horas = minutos // 60
        return f"{horas} hora" if horas == 1 else f"{horas} horas"
    if minutos > 60:
        return f"{minutos // 60} h {minutos % 60} min"
    return f"{minutos} min"


def hora_corta(marca):
    return datetime.fromtimestamp(marca).strftime("%H:%M") if marca else "--:--"


class MonitorUI:
    """Ventanita para elegir el intervalo y aviso emergente abajo a la izquierda cuando cambia una calificación."""

    def __init__(self, numero_control, contraseña, perfil, modo="2", intervalo_auto=None):
        import tkinter as tk
        self.tk = tk
        self.cola = queue.Queue()
        self.credenciales = (numero_control, contraseña, modo)   # solo en memoria, para el panel y al actualizar
        self.motor = MotorMonitor(numero_control, contraseña, perfil, self.cola)
        self.motor_iniciado = False
        self.terminado = False
        self.aviso = None
        self.bandeja = None
        self.ultimo_cambio = None   # (fecha, grupos) del último cambio, no se borra al minimizar
        self.pendientes = []     # cambios detectados que el usuario todavía no ha visto en la ventanita
        self.visto = False

        self.raiz = tk.Tk()
        self.raiz.title("NoPass · Monitor de calificaciones")
        try:
            if ruta_icono():
                self.raiz.iconbitmap(default=ruta_icono())
        except Exception:
            pass
        self.raiz.configure(bg=COLOR_FONDO)
        self.raiz.resizable(False, False)
        self.raiz.protocol("WM_DELETE_WINDOW", self.al_cerrar)

        self.construir_config()
        self.construir_estado()
        self.f_config.pack()
        self.colocar_ventana()

        if intervalo_auto:
            # Viene de una actualización: arranca solo con el mismo intervalo que tenía
            if intervalo_auto in (60, 120, 360):
                self.var_opcion.set(intervalo_auto)
            else:
                self.var_opcion.set(0)
                self.var_otro.set(str(intervalo_auto))
            self.raiz.after(300, self.iniciar)
            self.raiz.after(1500, lambda: self.mostrar_aviso(
                "NoPass actualizado", [(f"Versión {VERSION}", "El monitor sigue revisando con el mismo intervalo")],
                COLOR_AZUL, 10))
        self.raiz.after(400, self.procesar_cola)

    def correr(self):
        self.raiz.mainloop()

    # ---- piezas de interfaz ----
    def etiqueta(self, padre, texto="", tam=10, negrita=False, color=COLOR_TEXTO, **extra):
        return self.tk.Label(padre, text=texto, bg=COLOR_FONDO, fg=color,
                             font=("Segoe UI", tam, "bold" if negrita else "normal"), **extra)

    def boton(self, padre, texto, comando, principal=False):
        return self.tk.Button(padre, text=texto, command=comando, relief="flat", bd=0, cursor="hand2",
                              bg=COLOR_VERDE if principal else COLOR_BOTON,
                              fg=COLOR_FONDO if principal else COLOR_TEXTO,
                              activebackground=COLOR_TEXTO if principal else COLOR_SUAVE,
                              activeforeground=COLOR_FONDO,
                              font=("Segoe UI", 10), padx=12, pady=7)

    def construir_config(self):
        tk = self.tk
        f = tk.Frame(self.raiz, bg=COLOR_FONDO, padx=26, pady=22)
        self.f_config = f
        tk.Frame(f, width=380, height=1, bg=COLOR_FONDO).pack()
        self.etiqueta(f, "Monitor de calificaciones", 14, True, COLOR_VERDE).pack(anchor="w")
        self.etiqueta(f, "Revisar cada:", 10, color=COLOR_SUAVE).pack(anchor="w", pady=(10, 4))

        self.var_opcion = tk.IntVar(value=60)
        estilo = dict(variable=self.var_opcion, bg=COLOR_FONDO, fg=COLOR_TEXTO, selectcolor=COLOR_BOTON,
                      activebackground=COLOR_FONDO, activeforeground=COLOR_TEXTO,
                      font=("Segoe UI", 12), bd=0, highlightthickness=0)
        for texto, minutos in (("1 hora", 60), ("2 horas", 120), ("6 horas", 360)):
            tk.Radiobutton(f, text=texto, value=minutos, **estilo).pack(anchor="w", pady=1)

        fila = tk.Frame(f, bg=COLOR_FONDO)
        fila.pack(anchor="w", pady=1)
        tk.Radiobutton(fila, text="Otro:", value=0, **estilo).pack(side="left")
        self.var_otro = tk.StringVar(value="30")
        entrada = tk.Entry(fila, textvariable=self.var_otro, width=6, justify="center", relief="flat",
                           bg=COLOR_BOTON, fg=COLOR_TEXTO, insertbackground=COLOR_TEXTO, font=("Segoe UI", 12))
        entrada.pack(side="left", padx=6)
        entrada.bind("<FocusIn>", lambda e: self.var_opcion.set(0))
        self.etiqueta(fila, "min", 10, color=COLOR_SUAVE).pack(side="left")

        self.lbl_error = self.etiqueta(f, "", 9, color=COLOR_ROJO)
        self.lbl_error.pack(anchor="w", pady=(6, 0))
        self.btn_iniciar = self.boton(f, "Iniciar monitoreo", self.iniciar, principal=True)
        self.btn_iniciar.pack(fill="x", pady=(8, 0))

    def construir_estado(self):
        tk = self.tk
        f = tk.Frame(self.raiz, bg=COLOR_FONDO, padx=26, pady=22)
        self.f_estado = f
        tk.Frame(f, width=420, height=1, bg=COLOR_FONDO).pack()
        self.lbl_titulo = self.etiqueta(f, "Monitoreando", 14, True, COLOR_VERDE)
        self.lbl_titulo.pack(anchor="w")
        self.lbl_intervalo = self.etiqueta(f, "", 10, color=COLOR_SUAVE)
        self.lbl_intervalo.pack(anchor="w")
        self.lbl_ultima = self.etiqueta(f, "Última revisión: --:--", 10)
        self.lbl_ultima.pack(anchor="w", pady=(10, 0))
        self.lbl_proxima = self.etiqueta(f, "Próxima: --:--", 10)
        self.lbl_proxima.pack(anchor="w")

        self.f_aviso = tk.Frame(f, bg=COLOR_FONDO)
        self.f_aviso.pack(anchor="w", fill="x", pady=(10, 0))
        self.pintar_aviso()

        self.etiqueta(f, "Historial de cambios", 10, True).pack(anchor="w", pady=(14, 4))
        zona = tk.Frame(f, bg=COLOR_FONDO)
        zona.pack(fill="x")
        self.txt_historial = tk.Text(zona, height=8, width=52, wrap="word", relief="flat", bd=0, padx=10, pady=8,
                                     bg="#161b22", fg=COLOR_TEXTO, font=("Segoe UI", 10), cursor="arrow",
                                     state="disabled")
        barra = tk.Scrollbar(zona, command=self.txt_historial.yview)
        self.txt_historial.config(yscrollcommand=barra.set)
        self.txt_historial.pack(side="left", fill="x", expand=True)
        barra.pack(side="right", fill="y")
        self.txt_historial.tag_configure("fecha", foreground=COLOR_SUAVE)
        self.txt_historial.tag_configure("materia", font=("Segoe UI", 10, "bold"))
        self.txt_historial.tag_configure("nota", foreground=COLOR_VERDE)
        self.pintar_historial()

        botones = tk.Frame(f, bg=COLOR_FONDO)
        botones.pack(fill="x", pady=(14, 0))
        botones.columnconfigure((0, 1), weight=1, uniform="botones")
        self.btn_ahora = self.boton(botones, "Revisar ahora", self.revisar_ahora)
        self.btn_ahora.grid(row=0, column=0, sticky="ew", padx=(0, 4), pady=3)
        self.btn_cambiar = self.boton(botones, "Cambiar intervalo", self.cambiar_intervalo)
        self.btn_cambiar.grid(row=0, column=1, sticky="ew", padx=(4, 0), pady=3)
        self.btn_panel = self.boton(botones, "Abrir panel", self.abrir_panel, principal=True)
        self.btn_panel.grid(row=1, column=0, sticky="ew", padx=(0, 4), pady=3)
        self.boton(botones, "Mostrar último cambio", self.mostrar_ultimo).grid(
            row=1, column=1, sticky="ew", padx=(4, 0), pady=3)
        self.btn_actualizar = self.boton(botones, "Buscar actualización", self.buscar_actualizacion)
        self.btn_actualizar.grid(row=2, column=0, sticky="ew", padx=(0, 4), pady=3)
        self.boton(botones, "Detener y salir", self.salir).grid(row=2, column=1, sticky="ew", padx=(4, 0), pady=3)

        self.etiqueta(f, "Abrir panel muestra tu matriz, PNG, detalle y horario en la terminal.\n"
                         "Si cierras esta ventana, el monitor sigue revisando de fondo.\n"
                         "Para volver a abrirla, ejecuta el programa otra vez.", 9, color=COLOR_SUAVE,
                      justify="left").pack(anchor="w", pady=(10, 0))
        self.etiqueta(f, f"NoPass v{VERSION}", 8, color=COLOR_SUAVE).pack(anchor="e", pady=(4, 0))

    def pintar_aviso(self):
        """Muestra el último cambio detectado, o "Aún no hay cambios" si no hay nada pendiente por ver."""
        tk = self.tk
        for w in self.f_aviso.winfo_children():
            w.destroy()
        if not self.pendientes:
            self.etiqueta(self.f_aviso, "Aún no hay cambios", 10, color=COLOR_SUAVE).pack(anchor="w")
            return

        hora, grupos = self.pendientes[-1]
        marco = tk.Frame(self.f_aviso, bg=COLOR_VERDE)
        marco.pack(fill="x")
        cuerpo = tk.Frame(marco, bg=COLOR_FONDO, padx=10, pady=8)
        cuerpo.pack(fill="both", expand=True, padx=(4, 0))
        self.etiqueta(cuerpo, f"Se detectó un cambio · {hora}", 10, True, COLOR_VERDE).pack(anchor="w")
        for materia, detalle in grupos[:3]:
            self.etiqueta(cuerpo, materia, 10, True, wraplength=340, justify="left").pack(anchor="w", pady=(5, 0))
            self.etiqueta(cuerpo, detalle, 10, wraplength=340, justify="left").pack(anchor="w")
        if len(grupos) > 3:
            self.etiqueta(cuerpo, f"y {len(grupos) - 3} materias más, míralas en el historial", 9,
                          color=COLOR_SUAVE).pack(anchor="w", pady=(5, 0))
        if len(self.pendientes) > 1:
            self.etiqueta(cuerpo, f"Hubo {len(self.pendientes) - 1} aviso(s) antes de este, están en el historial", 9,
                          color=COLOR_SUAVE, wraplength=340, justify="left").pack(anchor="w", pady=(5, 0))
        self.etiqueta(cuerpo, "Se quita al cerrar o minimizar esta ventana", 9, color=COLOR_SUAVE).pack(anchor="w", pady=(5, 0))

    def pintar_historial(self):
        """Llena la caja de historial con los cambios guardados en la copia, del más reciente al más antiguo."""
        t = self.txt_historial
        historial = cargar_historial(self.motor.ruta)
        t.config(state="normal")
        t.delete("1.0", "end")
        if not historial:
            t.insert("end", "Todavía no hay cambios registrados", "fecha")
        for cuando, grupos in historial[:60]:
            for materia, detalle in grupos:
                t.insert("end", f"{cuando:%d/%m %H:%M}  ", "fecha")
                t.insert("end", f"{materia}  ", "materia")
                t.insert("end", detalle + "\n", "nota")
        t.config(state="disabled")

    def refrescar_aviso(self):
        visible = not self.oculta()
        alto_antes = self.raiz.winfo_height() if visible else 0
        self.pintar_aviso()
        self.raiz.update_idletasks()
        if not visible:
            self.colocar_ventana()
            return
        # Con la ventana abierta, crece hacia arriba para que no se salga por abajo de la pantalla
        posicion = re.search(r"\+(-?\d+)\+(-?\d+)", self.raiz.geometry())
        if posicion:
            x, y = int(posicion.group(1)), int(posicion.group(2))
            y -= self.raiz.winfo_reqheight() - alto_antes
            self.raiz.geometry(f"+{x}+{max(0, y)}")

    def revisar_visto(self):
        """El aviso queda hasta que el usuario lo vea con la ventana abierta y después la cierre o la minimice."""
        if not self.pendientes:
            return
        if not self.oculta():
            self.visto = True
        elif self.visto:
            self.pendientes = []
            self.visto = False
            self.refrescar_aviso()

    def oculta(self):
        """La ventana está minimizada o cerrada (el monitor sigue corriendo de fondo)."""
        return self.raiz.state() in ("iconic", "withdrawn")

    def ocultar(self):
        self.raiz.withdraw()

    def mostrar_ventana(self):
        self.pintar_historial()
        self.actualizar_horas()
        self.raiz.deiconify()
        self.raiz.lift()
        self.raiz.attributes("-topmost", True)
        self.raiz.after(400, lambda: self.raiz.attributes("-topmost", False))
        self.raiz.focus_force()

    def iniciar_bandeja(self):
        """Ícono junto al reloj para abrir la ventana o salir. Es opcional, solo sale si están pystray y pillow."""
        try:
            import pystray
            from PIL import Image, ImageDraw
        except ImportError:
            return
        try:
            imagen = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            dibujo = ImageDraw.Draw(imagen)
            dibujo.ellipse((4, 4, 60, 60), fill=(63, 185, 80, 255))
            dibujo.ellipse((22, 22, 42, 42), fill=(13, 17, 23, 255))
            menu = pystray.Menu(
                pystray.MenuItem("Mostrar ventana", lambda *a: self.cola.put(("mostrar",)), default=True),
                pystray.MenuItem("Abrir panel", lambda *a: self.cola.put(("panel",))),
                pystray.MenuItem("Revisar ahora", lambda *a: self.cola.put(("revisar_ahora",))),
                pystray.MenuItem("Mostrar último cambio", lambda *a: self.cola.put(("ultimo",))),
                pystray.MenuItem("Detener y salir", lambda *a: self.cola.put(("salir",))),
            )
            self.bandeja = pystray.Icon("AmbarMonitor", imagen, "Monitor de calificaciones", menu)
            threading.Thread(target=self.bandeja.run, daemon=True).start()
        except Exception:
            registrar_error(traceback.format_exc())
            self.bandeja = None

    def area_trabajo(self):
        """Zona libre de la pantalla (sin la barra de tareas), para que el aviso no quede tapado."""
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                rect = wintypes.RECT()
                ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0)
                return rect.left, rect.top, rect.right, rect.bottom
            except Exception:
                pass
        return 0, 0, self.raiz.winfo_screenwidth(), self.raiz.winfo_screenheight() - 48

    def colocar_ventana(self):
        self.raiz.update_idletasks()
        ancho, alto = self.raiz.winfo_reqwidth(), self.raiz.winfo_reqheight()
        _, _, der, aba = self.area_trabajo()
        self.raiz.geometry(f"+{der - ancho - 24}+{aba - alto - 24}")

    # ---- acciones de los botones ----
    def iniciar(self):
        minutos = self.var_opcion.get()
        if minutos == 0:
            try:
                minutos = int(self.var_otro.get().strip())
            except ValueError:
                self.lbl_error.config(text="Escribe los minutos con números")
                return
            if not MIN_INTERVALO_MIN <= minutos <= 1440:
                self.lbl_error.config(text=f"Debe ser entre {MIN_INTERVALO_MIN} y 1440 minutos")
                return
        self.lbl_error.config(text="")
        self.motor.intervalo_s = minutos * 60

        if self.motor_iniciado:
            self.motor.reprogramar()
        else:
            self.motor_iniciado = True
            self.motor.start()
            self.iniciar_bandeja()

        self.lbl_intervalo.config(text=f"Revisa cada {texto_intervalo(minutos)}")
        self.f_config.pack_forget()
        self.f_estado.pack()
        self.actualizar_horas()
        self.colocar_ventana()
        self.raiz.after(600, self.ocultar)

    def cambiar_intervalo(self):
        self.f_estado.pack_forget()
        self.btn_iniciar.config(text="Aplicar")
        self.f_config.pack()
        self.colocar_ventana()

    def revisar_ahora(self):
        self.btn_ahora.config(state="disabled")
        self.motor.pedir_revision()

    def mostrar_ultimo(self):
        """Vuelve a sacar el aviso del último cambio, aunque ya se haya cerrado o se haya quitado de la ventanita."""
        ultimo = self.ultimo_cambio or leer_ultimo_cambio(self.motor.ruta)
        if not ultimo:
            self.mostrar_aviso("Último cambio", [("Aún no hay cambios", "Todavía no ha cambiado ninguna calificación")],
                               COLOR_AZUL, 8)
            return
        cuando, grupos = ultimo
        if cuando.date() == datetime.now().date():
            pie = f"Detectado hoy a las {cuando:%H:%M}"
        else:
            pie = f"Detectado el {cuando:%d/%m} a las {cuando:%H:%M}"
        self.mostrar_aviso("Último cambio detectado", grupos, COLOR_VERDE, 20, pie)

    def abrir_panel(self):
        """Abre la terminal verde con el menú de calificaciones y horario, con las credenciales del monitor."""
        try:
            lanzar_panel(*self.credenciales)
            registrar("Panel abierto desde la ventana")
            self.mostrar_aviso("Abriendo panel", [("Terminal NoPass", "Entrando a AMBAR, tarda unos segundos")],
                               COLOR_AZUL, 6)
        except Exception as e:
            registrar_error(traceback.format_exc())
            self.mostrar_aviso("No se pudo abrir el panel", [("Error", str(e))], COLOR_ROJO, 12)

    # ---- actualizaciones (solo cuando el usuario lo pide) ----
    def restaurar_boton_actualizar(self):
        self.btn_actualizar.config(state="normal", text="Buscar actualización")

    def buscar_actualizacion(self):
        self.btn_actualizar.config(state="disabled", text="Buscando...")

        def trabajo():
            try:
                self.cola.put(("act_resultado", buscar_version_nueva()))
            except Exception as e:
                registrar_error(traceback.format_exc())
                self.cola.put(("act_error", f"No se pudo revisar GitHub, revisa tu internet.\n\n{e}"))
        threading.Thread(target=trabajo, daemon=True).start()

    def resultado_actualizacion(self, resultado):
        from tkinter import messagebox
        self.restaurar_boton_actualizar()
        if resultado is None:
            messagebox.showinfo("NoPass", f"Ya tienes la versión más reciente (v{VERSION}).", parent=self.raiz)
            return
        version, url, notas = resultado
        if not getattr(sys, 'frozen', False):
            messagebox.showinfo("NoPass", f"Hay una versión nueva (v{version}), pero esto corre desde el código .py.\n"
                                          f"Baja el código nuevo de GitHub o usa el .exe.", parent=self.raiz)
            return
        texto = f"Hay una versión nueva: v{version} (tienes v{VERSION}).\n\n"
        if notas:
            texto += notas[:600] + "\n\n"
        texto += "¿Quieres actualizar ahora? El monitor se reinicia solo y sigue revisando con el mismo intervalo."
        if not messagebox.askyesno("Actualización disponible", texto, parent=self.raiz):
            return

        self.btn_actualizar.config(state="disabled", text="Descargando 0%")

        def trabajo():
            try:
                nuevo = descargar_actualizacion(url, progreso=lambda p: self.cola.put(("act_progreso", p)))
                self.cola.put(("act_lista", nuevo, version))
            except Exception as e:
                registrar_error(traceback.format_exc())
                self.cola.put(("act_error", f"No se pudo descargar la actualización.\n\n{e}"))
        threading.Thread(target=trabajo, daemon=True).start()

    def aplicar_actualizacion(self, nuevo, version):
        from tkinter import messagebox
        try:
            instalar_actualizacion(nuevo)
        except Exception as e:
            registrar_error(traceback.format_exc())
            self.restaurar_boton_actualizar()
            messagebox.showerror("NoPass", f"No se pudo reemplazar el programa, sigues con la v{VERSION}.\n\n{e}",
                                 parent=self.raiz)
            return
        registrar(f"Actualizado a v{version}, se reinicia el monitor")
        lanzar_monitor(*self.credenciales, extra={"AMBAR_INTERVALO": str(self.motor.intervalo_s // 60),
                                                  "AMBAR_ESPERAR": "1"})
        self.salir(motivo=f"Monitor cerrado para actualizar a v{version}")

    def salir(self, motivo="Monitor detenido desde la ventana"):
        registrar(motivo)
        self.motor.detener()
        if self.bandeja:
            try:
                self.bandeja.stop()
            except Exception:
                pass
        self.raiz.destroy()

    def al_cerrar(self):
        # La X solo oculta la ventana mientras el monitor está corriendo, él sigue revisando de fondo
        if self.motor_iniciado and not self.terminado:
            self.ocultar()
        else:
            self.salir()

    def actualizar_horas(self):
        m = self.motor
        if m.mantenimiento:
            falla = "  (AMBAR en mantenimiento)"
        else:
            falla = "" if m.ultimo_ok else "  (falló, reintento pronto)"
        self.lbl_ultima.config(text=f"Última revisión: {hora_corta(m.ultima)}{falla}")
        self.lbl_proxima.config(text=f"Próxima: {hora_corta(m.proxima)}")

    # ---- mensajes que llegan del hilo ----
    def procesar_cola(self):
        try:
            while True:
                self.manejar(self.cola.get_nowait())
        except queue.Empty:
            pass
        except Exception:
            registrar_error(traceback.format_exc())
        try:
            self.revisar_visto()
        except Exception:
            registrar_error(traceback.format_exc())
        self.raiz.after(400, self.procesar_cola)

    def manejar(self, msg):
        tipo = msg[0]
        if tipo == "revisando":
            self.lbl_ultima.config(text="Revisando ahora...")
            self.btn_ahora.config(state="disabled")
        elif tipo == "estado":
            self.actualizar_horas()
            self.btn_ahora.config(state="normal")
        elif tipo == "inicio":
            self.mostrar_aviso("Monitoreo activo", [("Copia guardada", f"{msg[1]} materias, te aviso si cambia algo")],
                               COLOR_AZUL, 8)
        elif tipo == "cambios":
            grupos = agrupar_cambios(msg[1])
            self.ultimo_cambio = (datetime.now(), grupos)
            self.pendientes.append((datetime.now().strftime("%H:%M"), grupos))
            self.visto = not self.oculta()
            self.pintar_historial()
            self.refrescar_aviso()
            self.mostrar_aviso("Calificaciones actualizadas", grupos, COLOR_VERDE, 20)
        elif tipo == "credenciales":
            self.terminado = True
            self.lbl_titulo.config(text="Monitor detenido", fg=COLOR_ROJO)
            self.lbl_intervalo.config(text="AMBAR rechazó el usuario o la contraseña")
            self.btn_ahora.config(state="disabled")
            self.btn_cambiar.config(state="disabled")
            self.btn_panel.config(state="disabled")
            self.mostrar_aviso("No pude iniciar sesión", [("AMBAR", "Revisa tu contraseña y abre el monitor otra vez")],
                               COLOR_ROJO, 20)
        elif tipo == "mostrar":
            self.mostrar_ventana()
        elif tipo == "revisar_ahora":
            if self.motor_iniciado and not self.terminado:
                self.revisar_ahora()
        elif tipo == "ultimo":
            self.mostrar_ultimo()
        elif tipo == "salir":
            self.salir()
        elif tipo == "mantenimiento":
            self.mostrar_aviso("AMBAR está en mantenimiento",
                               [("Sin revisar por ahora", "Lo vuelvo a intentar en la próxima revisión, tus datos siguen guardados")],
                               COLOR_AZUL, 12)
        elif tipo == "panel":
            if not self.terminado:
                self.abrir_panel()
        elif tipo == "act_resultado":
            self.resultado_actualizacion(msg[1])
        elif tipo == "act_progreso":
            self.btn_actualizar.config(text=f"Descargando {msg[1]}%")
        elif tipo == "act_lista":
            self.aplicar_actualizacion(msg[1], msg[2])
        elif tipo == "act_error":
            from tkinter import messagebox
            self.restaurar_boton_actualizar()
            messagebox.showwarning("NoPass", msg[1], parent=self.raiz)

    # ---- aviso emergente ----
    def mostrar_aviso(self, titulo, grupos, acento=COLOR_VERDE, segundos=15, pie=None):
        tk = self.tk
        self.cerrar_aviso()
        v = tk.Toplevel(self.raiz)
        v.withdraw()
        v.overrideredirect(True)
        v.attributes("-topmost", True)
        v.attributes("-alpha", 0.0)
        v.configure(bg=acento)

        cuerpo = tk.Frame(v, bg=COLOR_FONDO, padx=12, pady=10)
        cuerpo.pack(fill="both", expand=True, padx=(4, 0))

        cabecera = tk.Frame(cuerpo, bg=COLOR_FONDO)
        cabecera.pack(fill="x")
        self.etiqueta(cabecera, titulo, 10, True).pack(side="left")
        self.etiqueta(cabecera, "✕", 9, color=COLOR_SUAVE).pack(side="right")

        for encabezado, detalle in grupos[:4]:
            self.etiqueta(cuerpo, encabezado, 9, True, wraplength=300, justify="left").pack(anchor="w", pady=(6, 0))
            self.etiqueta(cuerpo, detalle, 9, color=acento, wraplength=300, justify="left").pack(anchor="w")
        if len(grupos) > 4:
            self.etiqueta(cuerpo, f"y {len(grupos) - 4} materias más", 8, color=COLOR_SUAVE).pack(anchor="w", pady=(6, 0))
        self.etiqueta(cuerpo, pie or f"AMBAR · {datetime.now():%H:%M}", 8, color=COLOR_SUAVE).pack(anchor="e", pady=(6, 0))

        v.update_idletasks()
        ancho = max(340, v.winfo_reqwidth())
        alto = v.winfo_reqheight()
        izq, _, _, aba = self.area_trabajo()
        v.geometry(f"{ancho}x{alto}+{izq + 16}+{aba - alto - 16}")
        v.bind("<Button-1>", lambda e: self.cerrar_aviso(v))
        v.deiconify()
        self.aviso = v
        self.aparecer(v, 0.0)
        v.after(segundos * 1000, lambda: self.cerrar_aviso(v))

    def aparecer(self, v, alfa):
        try:
            alfa += 0.16
            v.attributes("-alpha", min(alfa, 0.96))
            if alfa < 0.96:
                v.after(25, lambda: self.aparecer(v, alfa))
        except self.tk.TclError:
            pass

    def cerrar_aviso(self, v=None):
        if v is not None and v is not self.aviso:
            return
        if self.aviso is not None:
            try:
                self.aviso.destroy()
            except self.tk.TclError:
                pass
            self.aviso = None


# ==================================================================
# LANZADOR Y PROCESO DEL MONITOR
# ==================================================================
def monitor_activo(mensaje=b"ping"):
    """True si ya hay un monitor corriendo. Con mensaje=b"mostrar" además le pide que abra su ventana."""
    try:
        with socket.create_connection(("127.0.0.1", PUERTO_MONITOR), timeout=0.6) as s:
            s.sendall(mensaje)
        return True
    except OSError:
        return False


def lanzar_monitor(numero_control, contraseña, modo_opcion, extra=None):
    """Abre el monitor como un proceso aparte, así sigue vivo aunque se cierre esta terminal."""
    comando = comando_propio("monitor")

    # Las credenciales viajan por variables de entorno, nunca por la línea de comandos ni a un archivo
    entorno = entorno_con_credenciales(numero_control, contraseña, modo_opcion, extra)

    banderas = 0
    if os.name == "nt":
        banderas = subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP

    with open(os.path.join(carpeta_logs(), "monitor_errores.txt"), "ab") as errores:
        subprocess.Popen(comando, env=entorno, creationflags=banderas, close_fds=True,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errores)


def escuchar_avisos(servidor, cola):
    while True:
        try:
            conexion, _ = servidor.accept()
        except OSError:
            return
        try:
            conexion.settimeout(1)
            if conexion.recv(16) == b"mostrar":
                cola.put(("mostrar",))
        except OSError:
            pass
        finally:
            conexion.close()


def ejecutar_monitor():
    numero_control = os.environ.pop("AMBAR_USER", "")
    contraseña = os.environ.pop("AMBAR_PASS", "")
    modo = os.environ.pop("AMBAR_RED", "2")
    intervalo = os.environ.pop("AMBAR_INTERVALO", "")
    esperar = os.environ.pop("AMBAR_ESPERAR", "") == "1"
    if not numero_control or not contraseña:
        return

    # Después de actualizar, el monitor viejo tarda un momento en soltar el puerto
    servidor = None
    for _ in range(40 if esperar else 1):
        servidor = socket.socket()
        try:
            servidor.bind(("127.0.0.1", PUERTO_MONITOR))
            break
        except OSError:
            servidor.close()
            servidor = None
            if esperar:
                time.sleep(0.5)
    if servidor is None:
        return   # ya hay un monitor corriendo
    servidor.listen(5)
    limpiar_exe_anterior()

    try:
        ui = MonitorUI(numero_control, contraseña, PERFILES_RED.get(modo, PERFILES_RED["2"]), modo,
                       int(intervalo) if intervalo.isdigit() else None)
        threading.Thread(target=escuchar_avisos, args=(servidor, ui.cola), daemon=True).start()
        ui.correr()
    except Exception:
        registrar_error(traceback.format_exc())


async def asegurar_navegador():
    """Si en este equipo no está el Chromium de Playwright, lo descarga una sola vez con el driver que trae el programa."""
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True, args=ARGS_CHROMIUM)
            await browser.close()
        return True
    except Exception as e:
        if "Executable doesn't exist" not in str(e):
            return True   # otro problema, el login lo reporta como siempre

    banner()
    print(f"{Y}[*] Primera vez en este equipo: descargando el navegador interno (unos 100 MB), espere...{W}\n")
    from playwright._impl._driver import compute_driver_executable, get_driver_env
    try:
        resultado = subprocess.run([*compute_driver_executable(), "install", "--only-shell", "chromium"],
                                   env=get_driver_env())
        if resultado.returncode == 0:
            return True
    except Exception:
        registrar_error(traceback.format_exc())
    print(f"\n{R}{B}[!] No se pudo descargar el navegador, revise su internet y abra el programa otra vez.{W}")
    input(f"\n{Y}Presione ENTER para salir...{W}")
    return False


async def sesion_ambar():
    """Pide las credenciales, comprueba que AMBAR las acepte y deja el monitor corriendo en segundo plano."""
    if monitor_activo(b"mostrar"):
        banner()
        print(f"{G}[✓] El monitor ya está corriendo de fondo, abrí su ventana.{W}")
        await asyncio.sleep(2.5)
        return

    if not await asegurar_navegador():
        return

    while True:
        banner()
        print(f"{Y}[?] Ingrese las credenciales de acceso a AMBAR:{W}")
        numero_control = input(f"{C}    Número de Control : {W}").strip()
        contraseña = input(f"{C}    Contraseña AMBAR  : {W}").strip()

        print(f"\n{Y}[?] Seleccione la velocidad de red:{W}")
        print(f"{C}    1. Rápida (Internet estable / Casa){W}")
        print(f"{C}    2. Normal (Promedio / Red móvil){W}")
        print(f"{C}    3. Lenta  (Wi-Fi Campus / Muy inestable){W}")

        modo_opcion = ""
        while modo_opcion not in ["1", "2", "3"]:
            modo_opcion = input(f"{Y}    Opción (1/2/3): {W}").strip()
            if modo_opcion not in ["1", "2", "3"]:
                print(f"{R}    [!] Error: Seleccione 1, 2 o 3.{W}")

        timeout_ms, pausa_ms, max_reintentos = PERFILES_RED[modo_opcion]

        # Solo se entra una vez aquí para confirmar que los datos sirven, el monitor hace su propio login
        print()
        barra_progreso(0, 4, "Iniciando motor de navegación")
        resultado_login = "tiempo"
        async with async_playwright() as p:
            browser, page = await abrir_navegador(p)
            try:
                resultado_login = await login_ambar(
                    page, numero_control, contraseña, timeout_ms,
                    progreso=lambda n, texto: barra_progreso(n, 4, texto)
                )
            except Exception:
                resultado_login = "tiempo"
            await browser.close()

        if resultado_login == "credenciales":
            print(f"\n\n{R}{B}[!] ACCESO DENEGADO: Usuario o contraseña incorrectos.{W}")
            input(f"\n{Y}Presione ENTER para reintentar...{W}")
            continue

        if resultado_login == "mantenimiento":
            print(f"\n\n{Y}{B}[!] AMBAR está en mantenimiento, no se puede iniciar sesión por ahora.{W}")
            print(f"{C}    Intente más tarde, sus datos no se enviaron.{W}")
            input(f"\n{Y}Presione ENTER para reintentar...{W}")
            continue

        if resultado_login != "ok":
            print(f"\n\n{R}{B}[!] AMBAR no respondió a tiempo, revise su internet o elija una velocidad más lenta.{W}")
            input(f"\n{Y}Presione ENTER para reintentar...{W}")
            continue

        barra_progreso(4, 4, "Acceso completado")

        if monitor_activo(b"mostrar"):
            print(f"\n{G}[✓] El monitor ya estaba corriendo, abrí su ventana.{W}")
        else:
            try:
                lanzar_monitor(numero_control, contraseña, modo_opcion)
            except Exception as e:
                print(f"\n{R}[!] No se pudo iniciar el monitor: {e}{W}")
                input(f"\n{Y}Presione ENTER para reintentar...{W}")
                continue
            registrar("Monitor lanzado desde la terminal")
            print(f"\n{G}[✓] Monitor iniciado en segundo plano, elija cada cuánto revisar en la ventanita.{W}")
            print(f"{C}    Para ver tu matriz, PNG u horario usa el botón Abrir panel de la ventanita.{W}")
            print(f"{C}    Registros (bitácora y copia de calificaciones): {carpeta_logs()}{W}")

        print(f"{C}    Esta terminal se cierra sola, el monitor sigue corriendo.{W}")
        await asyncio.sleep(6)
        return


async def main():
    await sesion_ambar()


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "monitor":
        ejecutar_monitor()
    elif len(sys.argv) > 1 and sys.argv[1] == "panel":
        ejecutar_panel()
    else:
        asyncio.run(main())
