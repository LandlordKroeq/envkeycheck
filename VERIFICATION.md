# Initial verification

Date: December 5, 2026. All checks below refer to version 0.1.0.

## Observed locally

- Windows x64 build with Visual Studio Build Tools 2026, MSVC 19.51.36260.0,
  CMake 4.3.1-msvc1, and Windows SDK 10.0.26100.0.
- C++20 Release compilation with `/W4 /WX /permissive- /utf-8 /EHsc` succeeded.
- Python 3.14.8 ran all 43 integration test methods successfully against the
  corrected executable. Tests include Unicode paths, strict mode, duplicate line
  numbers, quoted values, malformed input, invalid encodings, the exact 8 MiB
  boundary, input immutability, deterministic JSON, and value privacy.
- A review identified a multiline-quote disclosure edge case. The parser now
  stops at the first malformed line. Regression cases cover both file roles and
  both output modes.

## Reproduce

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\build.ps1
```

Or, with an already-built executable:

```powershell
python tests/test_cli.py build/Release/envkeycheck.exe
```

## Limits

No public adoption, download count, or dependent project is claimed. The initial
local runtime checks do not establish production reliability. The binary is not
code-signed. Linux and GitHub-hosted CI results must be assessed from actual runs;
their configuration alone is not a successful test result.

## Version-sensitive build references

- CMake C++20 target features: https://cmake.org/cmake/help/latest/command/target_compile_features.html
- CMake static MSVC runtime selection: https://cmake.org/cmake/help/latest/prop_tgt/MSVC_RUNTIME_LIBRARY.html
- Unicode Windows entry point: https://learn.microsoft.com/en-us/cpp/text/support-for-using-wmain
- CI checkout revision: the official `actions/checkout` Git reference
  `refs/tags/v7`, resolved through GitHub's REST API on December 5, 2026 to
  `3d3c42e5aac5ba805825da76410c181273ba90b1`.

These references describe build choices, not application adoption or eligibility
for any third-party sponsorship program.
