<!-- SPDX-License-Identifier: EUPL-1.2 -->
# Releasing mudderd

## Cut a release

1. Run `python tools/changelog.py release X.Y.Z`; it writes the `## [X.Y.Z]` section of CHANGELOG.md and removes the
   fragments. Bump `version` in pyproject.toml to X.Y.Z. Merge both in a release pull request.
2. Wait for CI to pass on main for the merge commit (the push run).
3. Tag that commit and push the tag: `git tag -s vX.Y.Z && git push origin vX.Y.Z`.
4. `release.yml` runs: the gate (tag commit is on main, CI push run passed), then build, provenance, the GitHub release
   and the PyPI upload. Only vX.Y.Z tags release; there are no release candidates yet.

The release has the sdist and wheel, `SHA256SUMS`, three CycloneDX 1.6 bills of materials, the GitHub attestation
bundle `mudderd-<tag>.sigstore.json` and the SLSA provenance `mudderd-<tag>.intoto.jsonl`. The bills are
`mudderd-<version>.sbom.cdx.json` (every installed component), `mudderd-<version>.cbom.cdx.json` (cryptography, from
`docs/crypto.toml`) and `mudderd-<version>.aibom.cdx.json` (runtime AI, from `docs/ai.toml`); all three are in
`SHA256SUMS` and the provenance subjects.

## Verify a release

    sha256sum -c SHA256SUMS
    gh attestation verify FILE --repo vdhome-be/mudderd
    gh attestation verify FILE --repo vdhome-be/mudderd --bundle mudderd-<tag>.sigstore.json   # offline
    slsa-verifier verify-artifact FILE --provenance-path mudderd-<tag>.intoto.jsonl \
      --source-uri github.com/vdhome-be/mudderd --source-tag <tag>

## One-time setup the operator does

PyPI (trusted publishing, no token):
1. On pypi.org, add a pending publisher (Account settings, Publishing) for project `mudderd`: owner, repository
   `mudderd`, workflow `release.yml`, environment `pypi`. (For an existing project use its Publishing page.)

GitHub:
1. Settings, Environments, create `pypi`. Add required reviewers and limit deployment to tags `v*`.
2. Settings, Rules: make the CI, CodeQL and public-text checks required on pull requests. Only CI and CodeQL run in the merge
   queue (public-text has no merge_group trigger), so do not require public-text there.
3. Protect tags `v*` with a ruleset so only maintainers can create them.
4. Settings, Actions: allow actions from the pinned list; the SLSA generator is referenced by tag
   (`@v2.1.0`), which it requires.

## Bills of materials

`python tools/bom.py check` (in CI and in the gate) keeps `docs/crypto.toml` and `docs/ai.toml` complete: a new use of
public-key cryptography or TLS, or a new call to an AI service, must be listed there with its post-quantum position or
the data that leaves. The release workflow builds the SBOM from the built wheel installed into a clean venv by a
hash-locked generator (`requirements-release.txt`), makes the CBOM and AIBOM from the two inventories, and refuses to
release unless `tools/bom.py verify` passes. `tools/bom.py` and `tools/crypto_check.py` are shared project tooling; keep
them unchanged here.
