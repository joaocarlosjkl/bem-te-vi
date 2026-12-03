; Bem-te-vi: instalador LEVE (Inno Setup 6).
; Traz o programa, o Python e o ExifTool; o resto (bibliotecas, modelos, listas) é baixado
; das fontes oficiais pelo preparar.py, logo depois de copiar os arquivos.
; Montar: powershell -File instalador\montar.ps1   (prepara build\app e chama o ISCC)

; A versão vem do confirmar.py (VERSAO): o montar.ps1 passa /DVersao e /DVersaoArq
#ifndef Versao
  #error Monte pelo instalador\montar.ps1 (ele passa a versão)
#endif

[Setup]
AppId={{9960B6FC-1D33-4016-88EF-72520AD8895C}
AppName=Bem-te-vi
AppVersion={#Versao}
AppVerName=Bem-te-vi {#Versao}
AppPublisher=João Carlos Lopes Ferreira
AppCopyright=© 2026 João Carlos Lopes Ferreira
UninstallDisplayName=Bem-te-vi {#Versao}: catálogo de fotos
; Instala só para o usuário: não pede administrador e a pasta do programa pode ser gravada
; (o catálogo, os modelos e as listas ficam dentro dela).
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Bem-te-vi
DefaultGroupName=Bem-te-vi
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\build
OutputBaseFilename=Bem-te-vi-{#VersaoArq}-instalador
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
SetupIconFile=..\bem-te-vi.ico
UninstallDisplayIcon={app}\bem-te-vi.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Messages]
pt.WelcomeLabel2=Isto vai instalar o [name/ver] no seu computador.%n%nDepois de copiar os arquivos, o instalador baixa as bibliotecas e os modelos de identificação (cerca de 2,5 GB, uma vez só). Deixe a internet ligada até o fim; depois disso o programa funciona sem internet.

[Tasks]
Name: "atalho"; Description: "Criar atalho na área de trabalho"

[Files]
Source: "..\build\app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; Janela própria: pythonw (sem janela preta) + janela.pyw; AppUserModelID igual ao do janela.pyw
Name: "{group}\Bem-te-vi"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\janela.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\bem-te-vi.ico"; AppUserModelID: "BemTeVi.CatalogoDeFotos"
Name: "{group}\Reparar instalação"; Filename: "{app}\python\python.exe"; Parameters: """{app}\preparar.py"""; WorkingDir: "{app}"
Name: "{group}\Desinstalar o Bem-te-vi"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Bem-te-vi"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\janela.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\bem-te-vi.ico"; AppUserModelID: "BemTeVi.CatalogoDeFotos"; Tasks: atalho

[Run]
Filename: "{app}\python\python.exe"; Parameters: """{app}\preparar.py"""; WorkingDir: "{app}"; StatusMsg: "Baixando o que falta. Pode demorar: acompanhe pela outra janela que abriu."; Flags: waituntilterminated
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\janela.pyw"""; WorkingDir: "{app}"; Description: "Abrir o Bem-te-vi"; Flags: postinstall nowait skipifsilent

[Code]
// O PyTorch tem arquivos com caminho comprido; o Windows (sem "caminhos longos") para em 260 letras.
function NextButtonClick(CurPageID: Integer): Boolean;
begin
  Result := True;
  if (CurPageID = wpSelectDir) and (Length(WizardDirValue) > 90) then
  begin
    MsgBox('O caminho desta pasta é muito comprido para o Windows (' + IntToStr(Length(WizardDirValue)) +
      ' letras; o máximo é 90). Escolha uma pasta mais curta, por exemplo C:\Bem-te-vi.', mbError, MB_OK);
    Result := False;
  end;
end;

[UninstallDelete]
; O que foi baixado depois da instalação. O catálogo (suas decisões) fica.
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\modelos"
Type: filesandordirs; Name: "{app}\dados"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: filesandordirs; Name: "{app}\testes\__pycache__"
Type: files; Name: "{app}\yolo11x.pt"
Type: files; Name: "{app}\instalado.ok"
