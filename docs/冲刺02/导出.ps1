param([Parameter(Mandatory)][string]$Draft)
$ErrorActionPreference = 'Stop'
$docPath = (Resolve-Path -LiteralPath $Draft).Path
$pdfPath = [IO.Path]::ChangeExtension($docPath,'pdf')
if ((Test-Path -LiteralPath $pdfPath) -or [IO.Path]::GetExtension($docPath) -ne '.docx') {throw 'Use an unused working file pair.'}
$app = New-Object -ComObject Word.Application
$app.Visible = $false
$app.DisplayAlerts = 0
$doc = $null
try {
    $doc = $app.Documents.Open($docPath, $false, $false, $false)
    $doc.RemovePersonalInformation = $true
    for ($pass=0; $pass -lt 2; $pass++) {
        $doc.Repaginate()
        $fieldError = $doc.Fields.Update()
        if ($fieldError -ne 0) {throw "Field update failed at $fieldError"}
    }
    $doc.Save()
    $doc.ExportAsFixedFormat($pdfPath,17,$false,0,0,1,1,0,$false,$false,1,$true,$true,$false)
    Write-Output "Pages $($doc.ComputeStatistics(2)), fields $($doc.Fields.Count), formulas $($doc.OMaths.Count)"
    foreach ($target in @('FigA1History','FigA1Flow','FigA2Compare','FigA3Restore')) {
        if (!$doc.Bookmarks.Exists($target)) {throw "Lost bookmark $target"}
        $range = $doc.Bookmarks.Item($target).Range
        $range.Collapse(1)
        Write-Output "$target -> $($range.Information(3))"
    }
} finally {
    if ($null -ne $doc) { $doc.Close(0) }
    $app.Quit()
}
