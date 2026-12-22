# Self-signed HTTPS certificate for the gateway (spec 016 FR-010). Dev only: browsers warn once.
#   .\scripts\make_dev_cert.ps1 [-Ip 192.168.1.11]
# Writes nginx\certs\dev.crt and nginx\certs\dev.key (git-ignored). Needs Docker only.
param([string]$Ip = "192.168.1.11")
$ErrorActionPreference = "Stop"
$dir = Join-Path (Split-Path $PSScriptRoot -Parent) "nginx\certs"
New-Item -ItemType Directory -Force $dir | Out-Null
docker run --rm -v "${dir}:/certs" alpine/openssl req -x509 -nodes -newkey rsa:2048 `
  -days 825 -keyout /certs/dev.key -out /certs/dev.crt -subj "/CN=build-crew-dev" `
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:$Ip"
Write-Host "certificate written to $dir (SANs: localhost, 127.0.0.1, $Ip)"
