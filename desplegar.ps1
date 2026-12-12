# Compila VolcadoSony.exe y lo despliega en la carpeta de trabajo del usuario.
$ErrorActionPreference = 'Stop'
$destino = (Join-Path $env:LOCALAPPDATA 'VolcadoSony')
Set-Location $PSScriptRoot
python -m pytest -q
if ($LASTEXITCODE -ne 0) { throw 'Fallaron las pruebas: no se compila.' }
python -m PyInstaller --noconfirm VolcadoSony.spec
if ($LASTEXITCODE -ne 0) { throw 'Falló la compilación con PyInstaller: revisa la salida anterior.' }
New-Item -ItemType Directory -Force $destino | Out-Null
Copy-Item dist\VolcadoSony.exe $destino -Force
$plantilla = Join-Path $PSScriptRoot 'plantilla_premiere.txt'
if (Test-Path $plantilla) { Copy-Item $plantilla $destino -Force }
Write-Host "Desplegado en $destino"
