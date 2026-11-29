# Haiku plays Evennia inside a Podman pod. Needs ANTHROPIC_API_KEY in your environment
# (passed into the container by name, never printed). Cleans up only what it created.
param([string]$Goal = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$pod = "mudderd-haiku-pod"
$vol = "mudderd-haiku-shared"
if (-not $env:ANTHROPIC_API_KEY) { throw "ANTHROPIC_API_KEY is not set" }

podman build -t localhost/mudderd:dev -f "$root/deploy/Containerfile" $root
if ($LASTEXITCODE) { throw "base build failed" }
podman build -t localhost/mudderd-haiku:dev -f "$root/deploy/Containerfile.haiku" $root
if ($LASTEXITCODE) { throw "haiku build failed" }

podman pod rm -f $pod 2>$null | Out-Null
podman volume rm -f $vol 2>$null | Out-Null
podman volume create $vol | Out-Null
podman pod create --name $pod | Out-Null
podman run -d --pod $pod --name mudderd-haiku-evennia -v "${vol}:/shared:U" localhost/mudderd:dev bash deploy/evennia-run.sh | Out-Null
$goalArgs = @()
if ($Goal) { $goalArgs = @("-e", "GOAL=$Goal") }
podman run --pod $pod --name mudderd-haiku-player -e ANTHROPIC_API_KEY @goalArgs -v "${vol}:/shared:U" localhost/mudderd-haiku:dev
$code = $LASTEXITCODE
podman pod rm -f $pod | Out-Null
podman volume rm -f $vol | Out-Null
exit $code
