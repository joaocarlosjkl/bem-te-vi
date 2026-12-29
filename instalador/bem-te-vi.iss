; Bem-te-vi: instalador LEVE (Inno Setup 6).
; Traz o programa, o Python, o ExifTool e as listas; as bibliotecas são baixadas pelo preparar.py logo depois
; de copiar os arquivos. Os modelos e os módulos marcados: o programa baixa sozinho, já aberto.
; Montar: powershell -File instalador\montar.ps1   (prepara build\app e chama o ISCC)

; A versão vem do confirmar.py (VERSAO): o montar.ps1 passa /DVersao
#ifndef Versao
  #error Monte pelo instalador\montar.ps1 (ele passa a versão)
#endif

[Setup]
AppId={{E8734743-9D52-4CEA-B4AE-2489CD1A9399}
AppName=Bem-te-vi 2 (Beta)
AppVersion={#Versao}
AppVerName=Bem-te-vi {#Versao}
AppPublisher=joaocarloslf
AppCopyright=© 2026 joaocarloslf
UninstallDisplayName=Bem-te-vi {#Versao}: catálogo de fotos (v2 Beta)
; Instala só para o usuário: não pede administrador e a pasta do programa pode ser gravada
; (o catálogo, os modelos e as listas ficam dentro dela).
PrivilegesRequired=lowest
DefaultDirName={localappdata}\Programs\Bem-te-vi-2-beta
DefaultGroupName=Bem-te-vi 2 (Beta)
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=..\build
OutputBaseFilename=Bem-te-vi-2-beta-instalador
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
; Janela maior: a licença completa (abaixo do resumo) ficava numa caixa apertada demais para ler
WizardSizePercent=140,150
WizardResizable=yes
SetupIconFile=..\bem-te-vi.ico
UninstallDisplayIcon={app}\bem-te-vi.ico
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "pt"; MessagesFile: "compiler:Languages\BrazilianPortuguese.isl"

[Messages]
pt.WelcomeLabel2=Isto vai instalar o [name/ver] no seu computador.%n%nDepois de copiar os arquivos, o instalador baixa as bibliotecas. O reconhecimento e os módulos baixam depois, com o programa já aberto.

[Tasks]
Name: "atalho"; Description: "Criar atalho na área de trabalho"

[Files]
Source: "..\build\app\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
; Janela própria: pythonw (sem janela preta) + janela.pyw; AppUserModelID igual ao do janela.pyw
Name: "{group}\Bem-te-vi 2 (Beta)"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\janela.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\bem-te-vi.ico"; AppUserModelID: "BemTeVi.CatalogoDeFotos.V2"
Name: "{group}\Reparar instalação"; Filename: "{app}\python\python.exe"; Parameters: """{app}\preparar.py"""; WorkingDir: "{app}"
Name: "{group}\Desinstalar o Bem-te-vi 2 (Beta)"; Filename: "{uninstallexe}"
Name: "{userdesktop}\Bem-te-vi 2 (Beta)"; Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\janela.pyw"""; WorkingDir: "{app}"; IconFilename: "{app}\bem-te-vi.ico"; AppUserModelID: "BemTeVi.CatalogoDeFotos.V2"; Tasks: atalho

[Run]
Filename: "{app}\python\python.exe"; Parameters: """{app}\preparar.py"""; WorkingDir: "{app}"; StatusMsg: "Baixando as bibliotecas (alguns minutos, aguarde)..."; Flags: waituntilterminated
Filename: "{app}\python\pythonw.exe"; Parameters: """{app}\janela.pyw"""; WorkingDir: "{app}"; Description: "Abrir o Bem-te-vi 2 (Beta)"; Flags: postinstall nowait skipifsilent

[Code]
var
  PaginaModulos: TWizardPage;
  ListaModulos: TNewCheckListBox;

// Módulos (o que o programa identifica além das aves). Chaves iguais às do programa (grupos.py / confirmar.py).
const
  NMOD = 13;

function ChaveModulo(i: Integer): String;
begin
  case i of
    1: Result := 'mamiferos';   2: Result := 'repteis';   3: Result := 'anfibios';
    4: Result := 'peixes';      5: Result := 'insetos';   6: Result := 'aracnideos';
    7: Result := 'invertebrados'; 8: Result := 'plantas'; 9: Result := 'fungos';
    10: Result := 'pessoas';    11: Result := 'objetos';  12: Result := 'cenas';
    13: Result := 'estrelas';
  else Result := '';
  end;
end;

procedure CriarPaginaModulos();
begin
  PaginaModulos := CreateCustomPage(wpSelectDir, 'Módulos',
    'Escolha o que o Bem-te-vi vai saber identificar, além das aves (que vêm sempre). Os marcados começam a baixar quando o programa abrir, sem prender a instalação. Dá para adicionar outros depois, em ⚙ Configurações > Identificação.');
  ListaModulos := TNewCheckListBox.Create(PaginaModulos);
  ListaModulos.Parent := PaginaModulos.Surface;
  ListaModulos.Left := 0;
  ListaModulos.Top := 0;
  ListaModulos.Width := PaginaModulos.SurfaceWidth;
  ListaModulos.Height := PaginaModulos.SurfaceHeight;
  // índice 0 = "todos os seres vivos" (marcar marca os de baixo); 1..9 dentro dele
  ListaModulos.AddCheckBox('Todos os seres vivos', '', 0, False, True, True, True, nil);
  ListaModulos.AddCheckBox('Mamíferos', '10 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Répteis', '14 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Anfíbios', '9 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Peixes', '36 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Insetos', '410 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Aracnídeos', '25 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Outros invertebrados', '130 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Plantas', '540 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Fungos', '80 MB', 1, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Pessoas (rostos)', '37 MB', 0, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Objetos', '1,6 GB', 0, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Cenas', '1,5 GB (o mesmo de Objetos)', 0, False, True, False, True, nil);
  ListaModulos.AddCheckBox('Estrelas automáticas', '1,7 GB', 0, False, True, False, True, nil);
end;

// Antes de copiar os arquivos: grava os escolhidos em modulos.txt (o programa baixa depois de aberto)
procedure CurStepChanged(CurStep: TSetupStep);
var
  i: Integer;
  Txt: String;
begin
  if CurStep = ssInstall then
  begin
    Txt := '';
    for i := 1 to NMOD do
      if ListaModulos.Checked[i] then
        Txt := Txt + ChaveModulo(i) + #13#10;
    ForceDirectories(ExpandConstant('{app}'));
    if Txt = '' then
      DeleteFile(ExpandConstant('{app}\modulos.txt'))
    else
      SaveStringToFile(ExpandConstant('{app}\modulos.txt'), Txt, False);
  end;
end;

// Tela de aceite: resumo em português bem visível; a licença completa fica logo abaixo.
procedure InitializeWizard();
var
  Titulo, Resumo: TNewStaticText;
  Pagina: TWinControl;
  Fim: Integer;
begin
  Pagina := WizardForm.LicenseLabel1.Parent;
  Fim := WizardForm.LicenseMemo.Top + WizardForm.LicenseMemo.Height;
  WizardForm.LicenseLabel1.Visible := False;

  Titulo := TNewStaticText.Create(WizardForm);
  Titulo.Parent := Pagina;
  Titulo.Left := WizardForm.LicenseMemo.Left;
  Titulo.Top := WizardForm.LicenseLabel1.Top;
  Titulo.Font.Style := [fsBold];
  Titulo.Font.Size := WizardForm.LicenseLabel1.Font.Size + 2;
  Titulo.Caption := 'Bem-te-vi 2 (Beta): versão de teste, software livre e gratuito';

  Resumo := TNewStaticText.Create(WizardForm);
  Resumo.Parent := Pagina;
  Resumo.Left := Titulo.Left;
  Resumo.Top := Titulo.Top + Titulo.Height + ScaleY(8);
  Resumo.AutoSize := False;
  Resumo.WordWrap := True;
  Resumo.Width := WizardForm.LicenseMemo.Width;
  Resumo.Font.Size := WizardForm.LicenseLabel1.Font.Size + 1;
  Resumo.Caption :=
    '•  VERSÃO DE TESTE. Ela é instalada ao lado da versão 1, que continua igual.' + #13#10 +
    '•  As duas gravam nos mesmos .xmp: para testar, use pastas de teste ou uma cópia das fotos.' + #13#10 +
    '•  Você pode usar, copiar, modificar e redistribuir.' + #13#10 +
    '•  Se redistribuir, mantenha a mesma licença e ofereça o código-fonte.' + #13#10 +
    '•  Ele é oferecido sem nenhuma garantia.' + #13#10 +
    '•  Suas fotos não saem do seu computador.' + #13#10 +
    '•  O reconhecimento (1,9 GB, uma vez só) baixa depois, com o programa já aberto.' + #13#10 +
    '•  Com tudo baixado, o programa funciona sem internet (offline).' + #13#10 + #13#10 +
    '© 2026 joaocarloslf. Licença GNU AGPL-3.0: o texto completo está abaixo e no arquivo LICENSE, na pasta do programa.';
  Resumo.AdjustHeight();

  WizardForm.LicenseMemo.Top := Resumo.Top + Resumo.Height + ScaleY(10);
  WizardForm.LicenseMemo.Height := Fim - WizardForm.LicenseMemo.Top;
  WizardForm.LicenseMemo.Anchors := [akLeft, akTop, akRight, akBottom];
  Resumo.Anchors := [akLeft, akTop, akRight];
  CriarPaginaModulos();
end;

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
Type: files; Name: "{app}\yolo11x.pt.parcial"
Type: files; Name: "{app}\yoloe-11l-seg-pf.pt"
Type: filesandordirs; Name: "{app}\dados_grupos"
Type: filesandordirs; Name: "{app}\dados_estrelas"
Type: filesandordirs; Name: "{app}\dados_rostos"
Type: filesandordirs; Name: "{app}\dados_coisas"
Type: files; Name: "{app}\instalado.ok"
Type: files; Name: "{app}\modulos.txt"
