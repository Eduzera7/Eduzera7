[CmdletBinding()]
param([string]$Python = "python")
$ErrorActionPreference = "Stop"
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
Run-Python -Arguments @("-m","PyInstaller","--noconfirm","--clean","--onedir","--windowed",
                        "--collect-all","ijson","--collect-all","tzdata","--collect-all","reportlab","--name","AeroTrace","--icon","assets/AeroTrace.ico","--add-data","examples:examples","iniciar.py")
$evidence = Join-Path (Get-Location) ("validacao-build/" + [Guid]::NewGuid().ToString("N"))
New-Item $evidence -ItemType Directory -Force | Out-Null
$report = Join-Path $evidence "autoteste-windows.json"
$exe = Join-Path (Get-Location) "dist/AeroTrace/AeroTrace.exe"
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
Copy-Item $report "dist/AeroTrace/autoteste-windows.json"
Copy-Item "docs/edicao-windows.txt" "dist/AeroTrace/LEIA-ME.txt"
Copy-Item "verificar.py" "dist/AeroTrace/"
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
Write-Output "Pacote e evidências: $evidence"

