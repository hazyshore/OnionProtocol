$ErrorActionPreference = "Stop"

$image = "volador/rapidocr:slim"
$out = "rapidocr-slim.tar"

Write-Host "Pulling $image ..."
docker pull $image

Write-Host "Saving $image to $out ..."
docker save -o $out $image

Write-Host "SHA256:"
Get-FileHash -Algorithm SHA256 $out | Format-List

Write-Host ""
Write-Host "Done. Upload $out to Feiniu NAS, then run:"
Write-Host "docker load -i /path/to/$out"
