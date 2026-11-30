@echo off
chcp 65001 >nul
cd /d "%~dp0"
py -3 "app\make_icon.py"
py -3 -m PyInstaller --noconfirm --clean --onefile --noconsole --name "税务知识问答助手" --icon "app\web\icon.ico" --add-data "%cd%\app\web;web" --collect-all webview --hidden-import webview --hidden-import webview.platforms.edgechromium --hidden-import docx --hidden-import reportlab --collect-submodules reportlab --distpath "发布" --workpath "build" --specpath "%cd%" "app\launcher.py"
if errorlevel 1 (
  python -m PyInstaller --noconfirm --clean --onefile --noconsole --name "税务知识问答助手" --icon "app\web\icon.ico" --add-data "%cd%\app\web;web" --collect-all webview --hidden-import webview --hidden-import webview.platforms.edgechromium --hidden-import docx --hidden-import reportlab --collect-submodules reportlab --distpath "发布" --workpath "build" --specpath "%cd%" "app\launcher.py"
)
py -3 -m PyInstaller --noconfirm --onefile --noconsole --name "生成授权" --icon "app\web\icon.ico" --distpath "发布" --workpath "build\license" --specpath "%cd%" --paths "app" "app\make_license.py"
if errorlevel 1 (
  python -m PyInstaller --noconfirm --onefile --noconsole --name "生成授权" --icon "app\web\icon.ico" --distpath "发布" --workpath "build\license" --specpath "%cd%" --paths "app" "app\make_license.py"
)
echo.
echo 完成：发布\税务知识问答助手.exe
echo 完成：发布\生成授权.exe
pause
