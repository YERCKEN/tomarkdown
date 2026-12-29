; Instalador de ToMarkdown para Windows (Inno Setup 6).
;
; La version entra por linea de comando:
;   ISCC /DAppVersion=1.2.3 packaging\windows\installer.iss
;
; Payload: dist\ToMarkdown\ (onedir de PyInstaller).
;   - ToMarkdown.exe        — aplicacion de escritorio (console=False)
;   - tomarkdown-mcp.exe    — servidor MCP por stdio (console=True)
;   - _internal\            — runtime compartido (Python, onnxruntime, markitdown)
;
; El zip portable usa la misma carpeta dist\ToMarkdown\ y se publica aparte.
; Las rutas son relativas a este archivo (packaging\windows\).
;
; Actualizacion desde versiones anteriores (v0.3.0 / v0.4.0 — un ToMarkdown.exe
; unico, sin _internal):
;   - [InstallDelete] borra {app}\_internal antes de instalar, eliminando restos
;     de versiones onedir anteriores sin tocar {app}\ entero.
;   - [Code] detiene tomarkdown-mcp.exe si un cliente MCP lo tiene abierto.
;   - El desinstalador incluye ToMarkdown.exe, tomarkdown-mcp.exe y _internal\.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

#define AppName "ToMarkdown"
#define AppPublisher "YERCKEN"
#define AppExeName "ToMarkdown.exe"
#define AppMcpExeName "tomarkdown-mcp.exe"
#define AppUrl "https://github.com/YERCKEN/tomarkdown"

[Setup]
AppId={{9195F4F7-F57C-4CCD-935A-734E6716DDFB}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppUrl}
AppSupportURL={#AppUrl}
DefaultDirName={autopf}\{#AppName}
DefaultGroupName={#AppName}
DisableProgramGroupPage=yes
UninstallDisplayIcon={app}\{#AppExeName}
OutputDir=..\..\dist
OutputBaseFilename=ToMarkdown-Setup-{#AppVersion}
SetupIconFile=..\..\assets\icon.ico
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=admin

[Languages]
Name: "spanish"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

; Borra _internal\ del ciclo anterior antes de instalar el nuevo contenido.
; Limitado a {app}\_internal para no perder configuracion ni archivos del usuario.
; Cubre actualizaciones desde cualquier version onedir anterior.
[InstallDelete]
Type: filesandordirs; Name: "{app}\_internal"

[Files]
; La carpeta onedir completa: ToMarkdown.exe, tomarkdown-mcp.exe y _internal\.
Source: "..\..\dist\{#AppName}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName}"; Filename: "{app}\{#AppExeName}"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExeName}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[Code]
// Detiene solo el servidor MCP de esta carpeta: abierto por un cliente, bloquea
// los archivos. No se deja en manos de RestartManager (CloseApplications) porque
// a un proceso de consola le manda Ctrl+C, que llega a toda la consola: puede
// cerrar la terminal del cliente, y además tarda 30 s.
procedure StopMcpServer;
var
  ResultCode: Integer;
  ExePath: String;
begin
  ExePath := ExpandConstant('{app}\{#AppMcpExeName}');
  if not FileExists(ExePath) then
    Exit;
  StringChangeEx(ExePath, '''', '''''', True);
  Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'),
    '-NoProfile -NonInteractive -Command "Get-Process tomarkdown-mcp -ErrorAction SilentlyContinue' +
    ' | Where-Object { $_.Path -eq ''' + ExePath + ''' }' +
    ' | Stop-Process -Force -PassThru | Wait-Process -Timeout 10"',
    '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  StopMcpServer;
  Result := '';
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    StopMcpServer;
end;
