param(
    [Parameter(Mandatory)]
    [string]$OutputDirectory
)

$ErrorActionPreference = 'Stop'
$framework = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319'
$compiler = Join-Path $framework 'csc.exe'
$destination = (Resolve-Path -LiteralPath $OutputDirectory).ProviderPath
$output = Join-Path $destination 'CET-Practice.exe'
$sources = Get-ChildItem -LiteralPath $PSScriptRoot -Filter '*.cs' | Sort-Object Name | Select-Object -ExpandProperty FullName
$media = Join-Path $framework 'WPF/PresentationCore.dll'
$windowsBase = Join-Path $framework 'WPF/WindowsBase.dll'
$speech = Get-ChildItem -Path "$env:WINDIR/Microsoft.NET/assembly/GAC_MSIL/System.Speech/*/System.Speech.dll" -File | Select-Object -First 1 -ExpandProperty FullName
$repo = Split-Path -Parent $PSScriptRoot
$cueRoot = Join-Path $repo 'frontend/src'
$icon = Join-Path $repo 'qt_desktop/assets/app.ico'

& $compiler /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 "/out:$output" "/win32icon:$icon" `
    /reference:System.Drawing.dll /reference:System.Windows.Forms.dll /reference:System.Web.Extensions.dll `
    /reference:System.Net.Http.dll /reference:System.IO.Compression.dll "/reference:$media" "/reference:$windowsBase" "/reference:$speech" `
    "/resource:$cueRoot/cet4ListeningCues.json,CET4ListeningCues.json" "/resource:$cueRoot/cet6ListeningCues.json,CET6ListeningCues.json" `
    "/resource:$PSScriptRoot/ListeningCatalog.json,ListeningCatalog.json" $sources
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Get-Item -LiteralPath $output | Select-Object FullName, Length
