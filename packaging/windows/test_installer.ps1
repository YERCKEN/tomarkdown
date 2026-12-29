# Prueba real del instalador: actualiza desde v0.4.0, reinstala con el servidor
# MCP abierto, verifica lo instalado y desinstala. Pensado para el runner de CI:
# instala y desinstala ToMarkdown en la máquina donde corre.
#
# Uso: test_installer.ps1 -Installer <Setup.exe> -Samples <carpeta>
param(
  [Parameter(Mandatory)] [string] $Installer,
  [Parameter(Mandatory)] [string] $Samples
)
$ErrorActionPreference = "Stop"

$dir = Join-Path $env:RUNNER_TEMP "ToMarkdown Test"
$old = Join-Path $env:RUNNER_TEMP "v040"
$setupArgs = "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$dir`""

# ToMarkdown.exe y los instaladores son apps de ventana: con `&` PowerShell puede
# no esperarlos y dejar $LASTEXITCODE sin valor.
function Invoke-Checked([string] $What, [string] $File, [string] $Arguments, [int] $Seconds = 120) {
  $p = Start-Process -FilePath $File -ArgumentList $Arguments -PassThru
  $null = $p.Handle  # sin esto ExitCode puede quedar vacío
  if (-not $p.WaitForExit($Seconds * 1000)) { $p.Kill(); throw "${What}: sin terminar en $Seconds s" }
  if ($p.ExitCode -ne 0) { throw "${What}: código $($p.ExitCode)" }
  Write-Host "OK  $What"
}

# Con stdin conectado, como lo deja un cliente MCP: si no, ve EOF y sale solo.
# Comparte consola con este script a propósito: cerrar el servidor no debe
# cerrar la terminal del cliente.
function Start-Server {
  $info = [Diagnostics.ProcessStartInfo]::new((Join-Path $dir "tomarkdown-mcp.exe"), "--allow-dir `"$Samples`"")
  $info.UseShellExecute = $false
  $info.RedirectStandardInput = $true
  $server = [Diagnostics.Process]::Start($info)
  Start-Sleep -Seconds 3
  if ($server.HasExited) { throw "El servidor se cerró antes de la prueba" }
  return $server
}

# --- Actualización desde v0.4.0 (un solo .exe) ---
gh release download v0.4.0 --repo YERCKEN/tomarkdown --dir $old --pattern "ToMarkdown-Setup-0.4.0.exe" --pattern "SHA256SUMS"
if ($LASTEXITCODE -ne 0) { throw "No se pudo descargar v0.4.0" }
$oldSetup = Join-Path $old "ToMarkdown-Setup-0.4.0.exe"
$hash = (Get-FileHash $oldSetup -Algorithm SHA256).Hash
if (-not (Select-String -Path (Join-Path $old "SHA256SUMS") -SimpleMatch "$hash  ToMarkdown-Setup-0.4.0.exe")) {
  throw "El SHA256 de v0.4.0 no coincide"
}
Invoke-Checked "instalar v0.4.0" $oldSetup $setupArgs
Invoke-Checked "actualizar desde v0.4.0" $Installer $setupArgs

# --- Reinstalar con el servidor abierto y restos de una versión anterior ---
$stale = Join-Path $dir "_internal\resto-de-otra-version.dll"
Set-Content $stale "x"
$server = Start-Server
Invoke-Checked "reinstalar con el servidor abierto" $Installer $setupArgs
if (-not $server.WaitForExit(5000)) { $server.Kill(); throw "El instalador no cerró el servidor" }
if (Test-Path $stale) { throw "Quedaron archivos viejos en _internal" }

# --- Lo instalado funciona ---
uv run python scripts/mcp_smoke.py (Join-Path $dir "tomarkdown-mcp.exe") $Samples
if ($LASTEXITCODE -ne 0) { throw "mcp_smoke falló sobre lo instalado" }
Invoke-Checked "self-check de lo instalado" (Join-Path $dir "ToMarkdown.exe") "--self-check `"$Samples`""

# --- Desinstalar, también con el servidor abierto ---
$server = Start-Server
Invoke-Checked "desinstalar" (Join-Path $dir "unins000.exe") "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART"
# El desinstalador termina en una copia temporal, después de salir el proceso.
for ($i = 0; (Test-Path (Join-Path $dir "_internal")) -and $i -lt 30; $i++) { Start-Sleep -Seconds 1 }
foreach ($name in "ToMarkdown.exe", "tomarkdown-mcp.exe", "_internal") {
  if (Test-Path (Join-Path $dir $name)) { throw "La desinstalación dejó $name" }
}
Write-Host "OK  sin restos tras desinstalar"
