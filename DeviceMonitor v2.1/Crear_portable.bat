@echo off
cd /d "%~dp0"
echo Limpiando restos de creaciones anteriores...
taskkill /f /im DeviceMonitor.exe >nul 2>&1
if exist build rmdir /s /q build
if exist dist rmdir /s /q dist
if exist DeviceMonitor.spec del /q DeviceMonitor.spec
if not exist device_monitor.py (
  echo ERROR: no encuentro device_monitor.py en esta carpeta:
  echo %CD%
  echo.
  echo Archivos .py que si hay aqui:
  dir /b *.py 2^>nul
  echo.
  echo Deben estar JUNTOS en la misma carpeta y el archivo debe llamarse exactamente device_monitor.py
  pause
  exit /b 1
)
echo [1/3] Instalando dependencias (puede tardar)...
python -m pip install psutil pyinstaller
if errorlevel 1 goto fail
echo.
echo [2/3] Creando el programa (puede tardar un par de minutos)...
python -m PyInstaller --noconfirm --clean --onefile --windowed --name DeviceMonitor device_monitor.py > build_log.txt 2>&1
if exist "dist\DeviceMonitor.exe" goto ok
:fail
echo.
echo NO SE CREO EL PROGRAMA. Ultimas lineas del registro (build_log.txt):
powershell -NoProfile -Command "if (Test-Path build_log.txt) { Get-Content build_log.txt -Tail 25 }"
echo.
echo Si el registro no muestra errores, puede que el antivirus haya borrado el .exe.
echo Revisa: Seguridad de Windows ^> Proteccion antivirus ^> Historial de proteccion.
pause
exit /b 1
:ok
echo.
echo [3/3] Listo: dist\DeviceMonitor.exe  (portable, copialo donde quieras)
pause
