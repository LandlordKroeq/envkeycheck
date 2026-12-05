# Contributing

Build and run the integration tests with `build.ps1` or the commands in the README.
Use synthetic fixtures only; never attach production `.env` files.

Keep reports free of assignment values, raw invalid lines, and exception details.
Every parser change should include a case that verifies both its behavior and
non-disclosure of a unique synthetic value in stdout and stderr. Keep output
ordering deterministic and return codes compatible with the documented contract.

Useful next contributions include runtime verification on Linux and macOS,
testing against additional dotenv producers, and feedback from real CI usage.
Any expansion of the intentionally limited dotenv syntax needs documentation and
tests before it becomes supported. Value expansion and command execution are
outside the project's scope.
