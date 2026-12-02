param(
    [Parameter(Mandatory = $true)][string]$XpsPath,
    [Parameter(Mandatory = $true)][string]$OutDir,
    [int]$MaxPages = 30
)

$ErrorActionPreference = "Stop"
Add-Type -AssemblyName ReachFramework
Add-Type -AssemblyName PresentationCore
Add-Type -AssemblyName WindowsBase

$PageWidth = 794     # A4 210mm ≈ 794 DIP
$PageHeight = 1123   # A4 297mm ≈ 1123 DIP
$Dpi = 96

if (-not (Test-Path $OutDir)) { New-Item -ItemType Directory -Path $OutDir | Out-Null }

$xps = New-Object System.Windows.Xps.Packaging.XpsDocument($XpsPath, [System.IO.FileAccess]::Read)
$sequence = $xps.GetFixedDocumentSequence()
$paginator = $sequence.DocumentPaginator
$count = [Math]::Min($paginator.PageCount, $MaxPages)
Write-Output "page size: $($paginator.PageSize.Width) x $($paginator.PageSize.Height), count=$count"

for ($i = 0; $i -lt $count; $i++) {
    $page = $paginator.GetPage($i)
    $bitmap = New-Object System.Windows.Media.Imaging.RenderTargetBitmap($PageWidth, $PageHeight, $Dpi, $Dpi, [System.Windows.Media.PixelFormats]::Pbgra32)
    $visual = New-Object System.Windows.Media.DrawingVisual
    $context = $visual.RenderOpen()
    $brush = New-Object System.Windows.Media.VisualBrush($page.Visual)
    $rect = New-Object System.Windows.Rect(0, 0, $PageWidth, $PageHeight)
    $context.DrawRectangle($brush, $null, $rect)
    $context.Close()
    $bitmap.Render($visual)

    $encoder = New-Object System.Windows.Media.Imaging.PngBitmapEncoder
    $frame = [System.Windows.Media.Imaging.BitmapFrame]::Create([System.Windows.Media.Imaging.BitmapSource]$bitmap)
    $encoder.Frames.Add($frame)
    $out = Join-Path $OutDir ("page{0:D2}.png" -f ($i + 1))
    $stream = [System.IO.File]::Create($out)
    $encoder.Save($stream)
    $stream.Close()

    $bitmap = $null; $visual = $null; $context = $null; $brush = $null
}
$xps.Close()
Write-Output "rendered $count pages to $OutDir"
