[CmdletBinding()]
param([string]$Python = "python")
$ErrorActionPreference = "Stop"
$env:PYTHONUTF8 = "1"
$env:PROJ_NETWORK = "OFF"
if ($env:OS -ne "Windows_NT") { throw "Execute este roteiro no Windows x64." }
Set-Location (Join-Path $PSScriptRoot "..")
function Run-Python {
    param([string[]]$Arguments)
    & $Python @Arguments
    if ($LASTEXITCODE -ne 0) { throw "Etapa Python falhou com código $LASTEXITCODE." }
}
Run-Python -Arguments @("-c", "import sys,sysconfig,tkinter; assert sys.version_info[:2]==(3,13) and sysconfig.get_platform()=='win-amd64', 'Use Python 3.13 x64 com Tk'")
Run-Python -Arguments @("-m", "venv", ".venv-build")
$Python = (Resolve-Path ".venv-build/Scripts/python.exe").Path
$install = @("-m","pip","--disable-pip-version-check","install","--require-hashes","--only-binary=:all:")
if (Test-Path "wheelhouse") { $install += @("--no-index","--find-links","wheelhouse") }
Run-Python -Arguments ($install + @("-r","requirements-windows-build.lock"))
Run-Python -Arguments @("-m","pip","check")
Run-Python -Arguments @("-m","scripts.preparar_ci","--testar")
if (-not (Test-Path "docs/Guia-ilustrado-AeroTrace-3.0.pdf")) {
    Run-Python -Arguments @("-m","scripts.manual","docs/Guia-ilustrado-AeroTrace-3.0.pdf")
}
Run-Python -Arguments @("-m","PyInstaller","--noconfirm","--clean","--onedir","--windowed",
                        "--collect-all","ijson","--collect-all","tzdata","--collect-all","reportlab","--name","AeroTrace","--icon","assets/AeroTrace.ico","--add-data","examples:examples","iniciar.py")
$evidence = Join-Path (Get-Location) ("validacao-build/" + [Guid]::NewGuid().ToString("N"))
New-Item $evidence -ItemType Directory -Force | Out-Null
$report = Join-Path $evidence "autoteste-windows.json"
$exe = Join-Path (Get-Location) "dist/AeroTrace/AeroTrace.exe"
$pe = [IO.File]::ReadAllBytes($exe)
$offset = [BitConverter]::ToInt32($pe,60)
if ([BitConverter]::ToUInt16($pe,($offset+4)) -ne 0x8664) { throw "Executável diferente de AMD64." }
(Get-FileHash $exe -Algorithm SHA256).Hash | Set-Content (Join-Path $evidence "SHA256-AeroTrace.exe.txt")
$proc = Start-Process -FilePath $exe -ArgumentList @("--autoteste", ('"' + $report + '"')) -PassThru
if (-not $proc.WaitForExit(120000)) { $proc.Kill(); throw "Tempo esgotado no autoteste da janela." }
if ($proc.ExitCode -ne 0 -or -not (Test-Path $report)) {
    if (Test-Path ([IO.Path]::ChangeExtension($report, ".erro.txt"))) {
        Get-Content ([IO.Path]::ChangeExtension($report, ".erro.txt"))
    }
    throw "Autoteste do executável falhou."
}
$data = Get-Content $report -Raw -Encoding UTF8 | ConvertFrom-Json
if ($data.exportacoes -ne 9 -or $data.paginas.Count -ne 14 -or $data.ensaios.Count -ne 5 -or $data.registros_conjunto -ne 90 -or $data.aplicativo -ne "3.0.0" -or $data.sistema -notlike "Windows*") { throw "Relatório de autoteste incompleto." }
Run-Python -Arguments @("-m","scripts.escala","700000",(Join-Path $evidence "escala-700k-windows.json"))
Run-Python -Arguments @("-m","scripts.responsividade","700000",(Join-Path $evidence "responsividade-windows.json"))
Run-Python -Arguments @("-m","scripts.relatorio_validacao",$evidence)
Copy-Item $report "dist/AeroTrace/autoteste-windows.json"
Copy-Item (Join-Path $evidence "escala-700k-windows.json"),(Join-Path $evidence "responsividade-windows.json") "dist/AeroTrace/"
Copy-Item "docs/edicao-windows.txt" "dist/AeroTrace/LEIA-ME.txt"
Copy-Item "verificar.py","README.md","Diagnosticar.cmd","CHANGELOG.md" "dist/AeroTrace/"
Copy-Item "docs","examples" "dist/AeroTrace/" -Recurse -Force
$thirdParty = New-Item "dist/AeroTrace/terceiros" -ItemType Directory -Force
Get-ChildItem ".venv-build/Lib/site-packages" -Directory -Filter "*.dist-info" |
    Copy-Item -Destination $thirdParty.FullName -Recurse -Force
$basePrefix = & $Python -c "import sys; print(sys.base_prefix)"
Copy-Item (Join-Path $basePrefix "LICENSE.txt") (Join-Path $thirdParty.FullName "Python-LICENSE.txt")
$zip = Join-Path $evidence "AeroTrace-3.0.0-Windows-x64.zip"
Compress-Archive -Path "dist/AeroTrace" -DestinationPath $zip
$hash = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLowerInvariant()
"$hash  AeroTrace-3.0.0-Windows-x64.zip" | Set-Content -Encoding ascii (Join-Path $evidence "SHA256.txt")
$compiler = Join-Path ${env:ProgramFiles(x86)} "Inno Setup 6/ISCC.exe"
if (Test-Path $compiler) {
    & $compiler "scripts/instalador.iss"
    if ($LASTEXITCODE -ne 0) { throw "Falha na compilação do instalador." }
    $setup = (Resolve-Path "validacao-build/instalador/AeroTrace-3.0.0-Instalar-x64.exe").Path
    $target = Join-Path $env:TEMP ("AeroTrace-QA-" + [Guid]::NewGuid().ToString("N"))
    $proc = Start-Process $setup -ArgumentList @("/VERYSILENT","/SUPPRESSMSGBOXES","/NORESTART",('/DIR="' + $target + '"')) -PassThru -Wait
    if ($proc.ExitCode -ne 0) { throw "Falha na instalação de teste." }
    $installedReport = Join-Path $evidence "autoteste-instalado.json"
    $proc = Start-Process (Join-Path $target "AeroTrace.exe") -ArgumentList @("--autoteste",('"' + $installedReport + '"')) -PassThru
    if (-not $proc.WaitForExit(120000) -or $proc.ExitCode -ne 0 -or -not (Test-Path $installedReport)) { throw "Autoteste da instalação falhou." }
    $proc = Start-Process (Join-Path $target "unins000.exe") -ArgumentList @("/VERYSILENT","/NORESTART") -PassThru -Wait
    if ($proc.ExitCode -ne 0) { throw "Falha ao remover a instalação de teste." }
    (Get-FileHash $setup -Algorithm SHA256).Hash | Set-Content (Join-Path $evidence "SHA256-instalador.txt")
}
Write-Output "Pacote e evidências: $evidence"

