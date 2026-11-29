# Fuzzing

Mudder fuzzes every input surface a hostile peer controls with property-based tests (Hypothesis), run in CI on
every pull request, instead of ClusterFuzzLite:

- the telnet stream from the MUD (arbitrary bytes, telnet option sequences, ANSI and OSC escapes, endless lines)
- GMCP payloads into the room map (any JSON shape, numbers, unicode digits)
- the control protocol (arbitrary JSON and bytes, bad tokens, role checks, advise-mode safety)
- the host policy (Iron Realms pin under case, trailing dots, IDNA and invisible-character spellings)

Why not ClusterFuzzLite: the code is pure Python with no native parsers; Hypothesis finds the same classes of bug
(it found four during development) and runs in the normal test suite, so a regression fails the ordinary CI job.

Run: `uv run pytest -q tests/fuzz` (more examples: set `HYPOTHESIS_PROFILE` or raise `max_examples` locally).
A state-model walker (`tests/model`) adds random event sequences checked against an executable model.
