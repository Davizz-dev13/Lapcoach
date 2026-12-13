@echo off
cd /d "%~dp0"
echo Deja el juego abierto y en pista mientras se comprueba (unos segundos).
python -m lapcoach doctor
pause
