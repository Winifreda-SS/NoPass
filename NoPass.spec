# Empaquetado en un solo .exe:  python -m PyInstaller --noconfirm NoPass.spec
# Chromium NO va dentro (pesaría ~700 MB), el programa usa el instalado o lo descarga la primera vez.
import os

a = Analysis(
    [os.path.join(SPECPATH, "NoPass.py")],
    datas=[(os.path.join(SPECPATH, "IconoAmbar.ico"), ".")],
    hiddenimports=["pystray._win32"],   # solo cuenta si pystray y pillow están instalados al compilar
    excludes=["numpy.tests", "pandas", "scipy", "IPython", "PyQt5", "PySide6"],
)


# El hook de Playwright mete los navegadores si alguna vez se instalaron dentro del paquete, se quitan
def sin_navegadores(toc):
    return [d for d in toc if ".local-browsers" not in (d[0] + d[1]).replace("\\", "/")]


a.datas = sin_navegadores(a.datas)
a.binaries = sin_navegadores(a.binaries)

pyz = PYZ(a.pure)
exe = EXE(
    pyz, a.scripts, a.binaries, a.datas, [],
    name="NoPass",
    icon=os.path.join(SPECPATH, "IconoAmbar.ico"),
    console=True,
    upx=False,
)
