# NoPass

Monitor de calificaciones para el sistema AMBAR del Instituto Tecnológico de Ensenada (TecNM).

Se queda de fondo revisando tus calificaciones cada cierto tiempo y, si alguna cambia, saca un aviso pequeño abajo a la izquierda de la pantalla con la materia y la nota nueva. Desde su ventanita también puedes abrir el panel para ver tu matriz de calificaciones, exportarla como PNG, ver el detalle de cada materia y tu horario.

## Cómo usarlo

1. Baja `NoPass.exe` de la sección **Releases** de este repositorio y ponlo en una carpeta propia.
2. Ábrelo con doble clic, escribe tu número de control, tu contraseña de AMBAR y la velocidad de tu red.
3. En la ventanita elige cada cuánto revisar (1, 2 o 6 horas, u otro tiempo) y listo, queda de fondo.
4. Para volver a ver la ventanita ejecuta `NoPass.exe` otra vez.

La primera vez en una computadora nueva descarga el navegador interno que usa para entrar a AMBAR (unos 100 MB), solo pasa una vez.

## Botones de la ventanita

- **Revisar ahora**: revisa sin esperar al siguiente intervalo.
- **Cambiar intervalo**: cambia cada cuánto revisa.
- **Abrir panel**: abre la terminal con la matriz, el PNG, el detalle por materia y el horario, sin volver a pedir la contraseña.
- **Mostrar último cambio**: vuelve a mostrar el último aviso.
- **Buscar actualización**: revisa si hay una versión nueva aquí en GitHub y te pregunta si quieres instalarla. Nunca se actualiza solo.
- **Detener y salir**: cierra el monitor.

## Tus datos

- La contraseña solo vive en la memoria mientras el programa corre, nunca se guarda en disco ni se manda a otro lado que no sea AMBAR.
- Tus calificaciones, el historial de cambios y la bitácora se guardan en la carpeta `log_Calificaciones` junto al `.exe`. Los PNG van a la carpeta `Exportaciones`.
- Si compartes tu carpeta, no incluyas `log_Calificaciones` porque trae tus notas.

## Compilar desde el código

Requiere Python 3.11, `playwright`, `matplotlib` y `pyinstaller` (opcionales `colorama`, `pystray` y `pillow`).

```
pip install playwright matplotlib pyinstaller
python -m playwright install --only-shell chromium
python -m PyInstaller --noconfirm NoPass.spec
```

## Publicar una versión nueva

1. Sube el número de `VERSION` en `NoPass.py`.
2. Compila el `.exe` con el comando de arriba.
3. Crea un Release con la etiqueta `vX.Y.Z` y adjunta `NoPass.exe`. Los usuarios lo verán con el botón **Buscar actualización**.

Proyecto personal de estudiante, no es un programa oficial del TecNM.
