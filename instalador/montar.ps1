# Bem-te-vi: monta o instalador LEVE em build\.
#   powershell -ExecutionPolicy Bypass -File instalador\montar.ps1
# Precisa: Git, Inno Setup 6 e o ExifTool instalado em C:\Program Files\exiftool.
# Baixa (uma vez, fica em build\cache) o Python independente do projeto python-build-standalone
# e confere o SHA-256 publicado.
$ErrorActionPreference = 'Stop'
$raiz = Split-Path $PSScriptRoot
$build = Join-Path $raiz 'build'
$cache = Join-Path $build 'cache'
$app = Join-Path $build 'app'
$git = 'C:\Program Files\Git\cmd\git.exe'
$exiftool = 'C:\Program Files\exiftool'
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", 'C:\Program Files (x86)\Inno Setup 6\ISCC.exe') |
    Where-Object { Test-Path $_ } | Select-Object -First 1
$pyTag = '20261124'
$pyArq = 'cpython-3.13.18+20261124-x86_64-pc-windows-msvc-install_only.tar.gz'
$pyUrl = "https://github.com/astral-sh/python-build-standalone/releases/download/$pyTag/" + [uri]::EscapeDataString($pyArq)

New-Item -ItemType Directory -Force $cache | Out-Null
if (Test-Path $app) { Remove-Item $app -Recurse -Force }
New-Item -ItemType Directory $app | Out-Null

Write-Host '1/4 Código (arquivos do Git, sem os de fora)'
$lista = & $git -C $raiz ls-files --cached --others --exclude-standard
foreach ($f in $lista) {
    if ($f -match '^(instalador/|\.git)') { continue }
    $origem = Join-Path $raiz $f
    if (-not (Test-Path $origem)) { continue }  # apagado e ainda não registrado no Git
    $destino = Join-Path $app $f
    New-Item -ItemType Directory -Force (Split-Path $destino) | Out-Null
    Copy-Item $origem $destino
}

Write-Host '2/4 Python'
$tgz = Join-Path $cache $pyArq
if (-not (Test-Path $tgz)) { Invoke-WebRequest $pyUrl -OutFile $tgz }
$somas = Invoke-WebRequest "https://github.com/astral-sh/python-build-standalone/releases/download/$pyTag/SHA256SUMS" -UseBasicParsing
$texto = if ($somas.Content -is [byte[]]) { [Text.Encoding]::ASCII.GetString($somas.Content) } else { $somas.Content }
$esperado = (($texto -split "`n") | Where-Object { $_ -match [regex]::Escape($pyArq) }) -replace '\s.*$', ''
$obtido = (Get-FileHash $tgz -Algorithm SHA256).Hash.ToLower()
if (-not $esperado -or $esperado.ToLower() -ne $obtido) { throw "SHA-256 do Python não confere ($obtido)" }
tar -xzf $tgz -C $app   # cria $app\python
if (-not (Test-Path "$app\python\python.exe")) { throw 'python.exe não ficou em build\app\python' }
# o Python do programa não pode enxergar (nem mexer em) os pacotes Python da pessoa
Copy-Item (Join-Path $PSScriptRoot 'sitecustomize.py') (Join-Path $app 'python\Lib\sitecustomize.py')

Write-Host '3/4 ExifTool'
Copy-Item $exiftool (Join-Path $app 'exiftool') -Recurse

# Listas de espécies e municípios vão dentro (ferramentas\listas_embutidas.py).
# Avisa se alguma fonte tem versão nova; não para a montagem.
Write-Host '   Listas (IBGE, GBIF, Flora, Fauna, nomes)'
$pyDev = Join-Path $raiz '.venv\Scripts\python.exe'
$ferr = Join-Path $raiz 'ferramentas\listas_embutidas.py'
& $pyDev $ferr conferir
& $pyDev $ferr copiar $app
if ($LASTEXITCODE) { throw 'não consegui copiar as listas (rode: ferramentas\listas_embutidas.py atualizar)' }

# Marca da montagem: o programa instalado compara com a marca das notas da Release no GitHub
# (comentário <!-- montagem: AAAAMMDD-HHMM -->) para saber se há atualização (atualizar.py).
# A versão (ex.: "1.0") vem do confirmar.py; o nome do arquivo é sempre Bem-te-vi-instalador.exe (o link não muda)
$py = [IO.File]::ReadAllText((Join-Path $raiz 'confirmar.py'))
if ($py -notmatch '(?m)^VERSAO = "([^"]+)"') { throw 'VERSAO não encontrada no confirmar.py' }
$versao = $Matches[1]
if ($versao -notmatch '^\d+\.\d+') { throw "VERSAO fora do padrão: $versao" }
$montagem = Get-Date -Format 'yyyyMMdd-HHmm'
[IO.File]::WriteAllText((Join-Path $app 'montagem.txt'), $montagem)
Write-Host "   pôr nas notas da Release: <!-- montagem: $montagem versao: $versao -->"

Write-Host '4/4 Instalador (Inno Setup)'
& $iscc /Q "/DVersao=$versao" (Join-Path $PSScriptRoot 'bem-te-vi.iss')
if ($LASTEXITCODE) { throw "ISCC falhou ($LASTEXITCODE)" }
Get-ChildItem $build -Filter '*.exe' | ForEach-Object { '{0}  {1:N1} MB' -f $_.Name, ($_.Length / 1MB) }
