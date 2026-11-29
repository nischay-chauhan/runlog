# Security policy

## Supported versions

Runlog is pre-alpha. Security fixes are applied to the latest release on the
`main` branch.

| Version | Supported |
|---|---|
| 0.1.x | Yes |
| < 0.1 | No |

## Reporting a vulnerability

Please do **not** open a public issue for a security problem.

Email **masternischay@outlook.com** with:

- a description of the issue and its impact;
- reproduction steps or a proof of concept;
- the version, Python version, and operating system;
- any suggested fix.

You can expect an acknowledgement within 72 hours. We will keep you informed
about the fix and disclosure timeline.

## Scope

Areas of particular interest:

- secret leakage through cassettes despite redaction;
- path traversal through case names or cassette directories;
- unsafe deserialization of cassette files;
- arbitrary code execution through the pytest plugin or CLI;
- dependency vulnerabilities in the runtime path.

Runlog records whatever the caller passes to `Case.llm` / `Case.tool`. It
redacts known secret keys and configured regexes, but callers remain responsible
for not passing secrets in the first place. Reports about redaction bypasses are
in scope; reports about a secret that was explicitly passed and not covered by
the documented rules are best handled as a feature request.

## Safe defaults

- Cassette writes are atomic.
- Case names are validated against a strict pattern.
- Cassettes are parsed with Pydantic and an explicit `schema_version`.
- The pytest plugin does not execute code from cassettes.
