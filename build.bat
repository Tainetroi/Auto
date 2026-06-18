@echo off
echo ============================================
echo   AutoGUI Wizard - Build EXE
echo ============================================
echo.

pip install pyinstaller --quiet

if exist "dist" rmdir /s /q dist
if exist "build" rmdir /s /q build
if exist "AutoGUIWizard.spec" del AutoGUIWizard.spec

echo [1/2] Dang dong goi thanh .exe ...
echo.

pyinstaller --onefile --windowed --name "AutoGUIWizard" --icon "icon.ico" --add-data "icon.ico;." --add-data "templates;templates" --hidden-import "customtkinter" --hidden-import "PIL._tkinter_finder" --hidden-import "cv2" --hidden-import "mss" --hidden-import "pyautogui" --hidden-import "pyperclip" --hidden-import "pyscreeze" --collect-all "customtkinter" --collect-all "PIL" main.py

echo.
if exist "dist\AutoGUIWizard.exe" (
    echo [2/2] THANH CONG!
    echo File EXE o day: dist\AutoGUIWizard.exe
) else (
    echo [2/2] THAT BAI - Kiem tra loi o tren.
)

echo.
pause