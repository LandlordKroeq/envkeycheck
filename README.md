# EnvKeyCheck

A small offline CLI that checks whether a `.env` file contains the keys declared
in a template, without displaying assignment values. Written in C++20; the
executable has no third-party dependencies.

Configuration drift is easy to miss: a new setting reaches `.env.example`, but a
developer or deployment still uses an older `.env`. EnvKeyCheck makes that mismatch
visible before the application starts. It is intended as a focused configuration
check for individual developers and small teams.

## Quick start

```powershell
.\bin\envkeycheck.exe examples\template.env.example examples\matching.env
```

`bin/envkeycheck.exe` is included in the Windows distribution ZIP. When building
from source, substitute `build/Release/envkeycheck.exe`.

Check a real project:

```powershell
.\bin\envkeycheck.exe --json .env.example .env
.\bin\envkeycheck.exe --strict .env.example .env
```

For the deliberately incomplete demo:

```powershell
.\bin\envkeycheck.exe examples\template.env.example examples\incomplete.env
```

```text
Missing: DATABASE_URL
Extra (allowed): DEBUG
FAIL: 3 template keys, 3 actual keys. Assignment values are not displayed.
```

Extra keys are allowed by default. `--strict` makes them fail validation.
Missing keys, duplicates in either file, and invalid input always fail.
Key names are case-sensitive. Files are read only.

## Build and test

Windows: Visual Studio Build Tools with the Desktop development with C++ workload,
CMake 3.20+, and Python 3.10+ for tests. The helper locates the CMake bundled with
Visual Studio when CMake is absent from `PATH`.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
.\build\Release\envkeycheck.exe --version
```

The execution-policy option applies only to that PowerShell process. The script
does not change the machine's policy or security settings. To build without the
Python tests:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1 -SkipTests
```

Manual commands, with CMake on `PATH`:

```powershell
cmake -S . -B build -A x64 -DBUILD_TESTING=ON
cmake --build build --config Release
ctest --test-dir build -C Release --output-on-failure
```

The C++ source also targets non-Windows compilers, but the initial local
verification was on Windows x64. For a non-Windows build, omit `-A x64` and set
`-DCMAKE_BUILD_TYPE=Release` when using a single-configuration generator.

## Input contract

- UTF-8, with or without a leading UTF-8 BOM; LF or CRLF line endings.
- One assignment per physical line; blank lines and lines beginning with `#`
  after spaces or tabs are ignored.
- Keys use `[A-Za-z_][A-Za-z0-9_]*`. Spaces and tabs around the key and `=` are
  accepted. A leading `export ` or `export` followed by a tab is accepted.
- Empty values are allowed. Single- or double-quoted values must close on the
  same line. A backslash escapes the following byte inside double quotes. Single
  quotes are literal. After a closing quote, only whitespace or a `#` comment is
  accepted. Unquoted values are treated as opaque text.
- No variable expansion, shell execution, value comparison, type validation, or
  validation that a value is nonempty. This is not a complete dotenv interpreter
  or a secret scanner. An assignment with an empty value still defines its key.
- Multiline quoted values, NUL bytes, invalid UTF-8, and UTF-16/UTF-32 input are
  rejected. Each input must be a regular file of at most 8 MiB.
- Parsing stops at the first malformed line in each file. This prevents lines
  inside an unsupported multiline value from being mistaken for key names.
- Diagnostic details are capped at 100 errors and 100 duplicates per file.
  `diagnostics_truncated` reports whether this happened. Validation still fails.

## Output and exit codes

```text
envkeycheck [--json] [--strict] [--] TEMPLATE ACTUAL
```

`--` ends option processing, so paths beginning with `-` can be supplied. `--help`
and `--version` must each be used alone.

| Exit code | Meaning |
| --- | --- |
| 0 | Keys pass validation; extra keys may exist unless `--strict` is set |
| 1 | Missing/strict-extra keys, duplicate keys, invalid syntax/encoding, or size limit |
| 2 | Invalid arguments, unreadable input, failed output write, or runtime failure |

`--json` writes one deterministic JSON object to stdout for normal comparisons
and input-file errors. Usage and unexpected runtime errors use stderr. The schema:

```json
{
  "version": "0.1.0",
  "ok": false,
  "strict": false,
  "missing": ["DATABASE_URL"],
  "extra": ["DEBUG"],
  "duplicates": [],
  "errors": [],
  "diagnostics_truncated": false
}
```

Missing and extra lists are sorted. Duplicate objects contain `file`, `key`,
`first_line`, and `line`. Error objects contain `file`, `line` (or `null` for a
file-level failure), and `code`. File labels are `template` and `actual`, rather
than paths. Error codes are `parse_error`, `read_error`, `unsupported_encoding`,
and `file_too_large`.

If a file has input errors, key comparisons describe only successfully parsed
assignments and are not a complete comparison. Treat any nonzero exit code as a
failed check and resolve input errors first.

## Privacy boundaries

The tool has no networking or telemetry and never evaluates `.env` contents. It
does read file bytes into process memory. Reports contain key names and line
numbers, so use care if names themselves are sensitive. Reports intentionally omit
assignment values, raw invalid lines, input paths, and exception details. It is
not a protection against process-memory inspection or a compromised machine.

All included examples and tests use synthetic data. Do not commit real `.env`
files or paste real credentials into issues.

## Project status

Initial implementation, created December 5, 2026. There is no established user
base or verified download/dependent-project count. Windows build and integration
checks are recorded in `VERIFICATION.md`. CI configuration is provided separately
from any claim that it has run on GitHub.

## Contributing

See `CONTRIBUTING.md` for the test workflow and current scope. MIT licensed;
see `LICENSE`.
