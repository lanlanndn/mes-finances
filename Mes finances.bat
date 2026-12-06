@echo off
rem Lanceur Windows : double-cliquer pour ouvrir le tableau de bord.
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (py -3 lancer.py & goto :fin)
where python >nul 2>nul && (python lancer.py & goto :fin)
echo Python 3 est introuvable. Installez-le depuis https://www.python.org/downloads/ (cochez "Add python.exe to PATH").
pause
:fin
