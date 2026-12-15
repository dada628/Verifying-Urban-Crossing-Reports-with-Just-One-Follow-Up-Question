# Windows PowerShell 5.1. Inputs and recognized text must remain outside the public copy.
param([string]$Folder)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$asTask=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and $_.GetGenericArguments().Count -eq 1})[0]
function Wait-ReviewAsync($Action,$Type){
  $task=$asTask.MakeGenericMethod($Type).Invoke($null,@($Action))
  $task.GetAwaiter().GetResult()
}
$engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage([Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]::new('en-US'))
if(!$engine){throw 'No local OCR language'}
foreach($file in Get-ChildItem -LiteralPath $Folder -Filter '*.png'){
  $stream=$null
  $bitmap=$null
  try{
    $item=Wait-ReviewAsync ([Windows.Storage.StorageFile]::GetFileFromPathAsync($file.FullName)) ([Windows.Storage.StorageFile])
    $stream=Wait-ReviewAsync ($item.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
    $decoder=Wait-ReviewAsync ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap=Wait-ReviewAsync ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    $result=Wait-ReviewAsync ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    [IO.File]::WriteAllText($file.FullName+'.private',$result.Text)
  } catch {Write-Output ('OCR_ERROR '+$file.Name+' '+$_.Exception.GetType().Name)}
  finally{if($bitmap){$bitmap.Dispose()};if($stream){$stream.Dispose()}}
}
