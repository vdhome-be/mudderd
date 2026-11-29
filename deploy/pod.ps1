# Build the image and run the full stack in a Podman pod, then clean up only what this script created.
# Usage: ./deploy/pod.ps1            (build + run + report + teardown)
#        ./deploy/pod.ps1 -Keep      (leave the pod running for poking around)
param([switch]$Keep)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$img = "localhost/mudderd:dev"
$pod = "mudderd-pod"

podman build -t $img -f "$root/deploy/Containerfile" $root
if ($LASTEXITCODE) { throw "build failed" }

podman pod rm -f $pod 2>$null | Out-Null
podman volume rm -f mudderd-shared 2>$null | Out-Null
podman volume create mudderd-shared | Out-Null
podman pod create --name $pod | Out-Null
podman run -d --pod $pod --name mudderd-evennia -v mudderd-shared:/shared:U $img bash deploy/evennia-run.sh | Out-Null
podman run --pod $pod --name mudderd-runner -v mudderd-shared:/shared:U $img
$code = $LASTEXITCODE

if (-not $Keep) {
  podman pod rm -f $pod | Out-Null
  podman volume rm -f mudderd-shared | Out-Null
}
exit $code
