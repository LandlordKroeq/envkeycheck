"""Black-box tests for envkeycheck. Run: python tests/test_cli.py PATH_TO_BINARY."""

from __future__ import annotations

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


BINARY: Path | None = None
MAX_FILE_BYTES = 8 * 1024 * 1024


class EnvKeyCheckTests(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory(prefix="envkeycheck-tests-")
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.template = self.root / "template.env"
        self.actual = self.root / "actual.env"

    def execute(self, *arguments: str | Path) -> subprocess.CompletedProcess[bytes]:
        self.assertIsNotNone(BINARY, "Pass the compiled envkeycheck executable first.")
        return subprocess.run(
            [str(BINARY), *(str(argument) for argument in arguments)],
            cwd=self.root,
            capture_output=True,
            timeout=15,
            check=False,
        )

    @staticmethod
    def contents(value: bytes | str) -> bytes:
        return value.encode("utf-8") if isinstance(value, str) else value

    def compare(
        self,
        template: bytes | str,
        actual: bytes | str,
        *,
        strict: bool = False,
        json_mode: bool = True,
    ) -> tuple[subprocess.CompletedProcess[bytes], dict | None]:
        self.template.write_bytes(self.contents(template))
        self.actual.write_bytes(self.contents(actual))
        arguments = ["--json"] if json_mode else []
        if strict:
            arguments.append("--strict")
        result = self.execute(*arguments, self.template, self.actual)
        return result, self.report(result, strict=strict) if json_mode else None

    def report(self, result: subprocess.CompletedProcess[bytes], *, strict: bool = False) -> dict:
        self.assertEqual(result.stderr, b"", "JSON diagnostics belong on stdout.")
        try:
            data = json.loads(result.stdout.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            self.fail(f"Expected one UTF-8 JSON object: {error}; output={result.stdout!r}")
        self.assertIsInstance(data, dict)
        for key in ("version", "ok", "missing", "extra", "duplicates", "errors", "strict"):
            self.assertIn(key, data)
        self.assertIsInstance(data["version"], str)
        self.assertTrue(data["version"])
        self.assertIsInstance(data["ok"], bool)
        self.assertIs(data["strict"], strict)
        for category in ("missing", "extra"):
            self.assertIsInstance(data[category], list)
            self.assertEqual(data[category], sorted(set(data[category])))
            for key in data[category]:
                self.assertIsInstance(key, str)
                self.assertRegex(key, r"\A[A-Za-z_][A-Za-z0-9_]*\Z")
        self.assertIsInstance(data["duplicates"], list)
        for duplicate in data["duplicates"]:
            self.assertIn(duplicate["file"], ("template", "actual"))
            self.assertRegex(duplicate["key"], r"\A[A-Za-z_][A-Za-z0-9_]*\Z")
            self.assertIsInstance(duplicate["first_line"], int)
            self.assertIsInstance(duplicate["line"], int)
            self.assertGreater(duplicate["first_line"], 0)
            self.assertGreater(duplicate["line"], duplicate["first_line"])
        self.assertIsInstance(data["errors"], list)
        for error in data["errors"]:
            self.assertIn(error["file"], ("template", "actual"))
            self.assertIn(error["code"], (
                "parse_error", "read_error", "unsupported_encoding", "file_too_large"
            ))
            if error["line"] is not None:
                self.assertIsInstance(error["line"], int)
                self.assertGreater(error["line"], 0)
        return data

    def assert_exit(self, result: subprocess.CompletedProcess[bytes], expected: int) -> None:
        self.assertEqual(
            result.returncode,
            expected,
            f"stdout={result.stdout!r}; stderr={result.stderr!r}",
        )

    def assert_private(self, result: subprocess.CompletedProcess[bytes], *values: str) -> None:
        output = result.stdout + result.stderr
        for value in values:
            self.assertNotIn(value.encode("utf-8"), output)

    def assert_error(self, data: dict, code: str, file: str = "actual", line: int | None = None) -> None:
        matching = [error for error in data["errors"] if error["code"] == code and error["file"] == file]
        self.assertTrue(matching, f"Missing {code!r} for {file!r}: {data['errors']!r}")
        if line is not None:
            self.assertIn(line, [error["line"] for error in matching])

    def test_matching_keys_ignore_different_values(self) -> None:
        result, data = self.compare(
            "API_TOKEN=SYNTHETIC_TEMPLATE_TOKEN\nPORT=3000\n",
            "PORT=8080\nAPI_TOKEN=SYNTHETIC_ACTUAL_TOKEN\n",
        )
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        for key in ("missing", "extra", "duplicates", "errors"):
            self.assertEqual(data[key], [])
        self.assert_private(result, "SYNTHETIC_TEMPLATE_TOKEN", "SYNTHETIC_ACTUAL_TOKEN", "3000", "8080")

    def test_missing_keys_fail_and_are_sorted(self) -> None:
        result, data = self.compare("ZEBRA=one\nAPPLE=two\nMIDDLE=three\n", "MIDDLE=other\n")
        self.assert_exit(result, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["missing"], ["APPLE", "ZEBRA"])
        self.assertEqual(data["extra"], [])

    def test_extra_keys_are_reported_but_allowed_by_default(self) -> None:
        result, data = self.compare("BASE=x\n", "Z_EXTRA=z\nBASE=y\nA_EXTRA=a\n")
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(data["extra"], ["A_EXTRA", "Z_EXTRA"])

    def test_strict_rejects_extra_keys(self) -> None:
        result, data = self.compare("BASE=x\n", "BASE=y\nEXTRA=z\n", strict=True)
        self.assert_exit(result, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["extra"], ["EXTRA"])

    def test_missing_and_extra_are_distinct(self) -> None:
        result, data = self.compare("EXPECTED=x\nCOMMON=y\n", "COMMON=z\nUNEXPECTED=q\n")
        self.assert_exit(result, 1)
        self.assertEqual(data["missing"], ["EXPECTED"])
        self.assertEqual(data["extra"], ["UNEXPECTED"])

    def test_empty_files_are_valid(self) -> None:
        result, data = self.compare(b"", b"", strict=True)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])

    def test_comments_whitespace_export_and_empty_values(self) -> None:
        source = (
            "\n  # comment containing SYNTHETIC_COMMENT_SECRET\n\t\n"
            " export API_TOKEN = SYNTHETIC_EXPORT_SECRET\n"
            "export\tPORT\t=\t3000\nEMPTY=\n_2 = \t\n"
        )
        result, data = self.compare("API_TOKEN=\nPORT=\nEMPTY=\n_2=\n", source, strict=True)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assert_private(result, "SYNTHETIC_COMMENT_SECRET", "SYNTHETIC_EXPORT_SECRET")

    def test_utf8_bom_and_crlf(self) -> None:
        result, data = self.compare(b"\xef\xbb\xbfA=\r\nB=\r\n", b"\xef\xbb\xbfB=two\r\nA=one\r\n")
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])

    def test_final_newline_is_optional(self) -> None:
        result, data = self.compare("KEY=", "KEY=SYNTHETIC_NO_NEWLINE")
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assert_private(result, "SYNTHETIC_NO_NEWLINE")

    def test_utf8_values_and_comments_are_allowed(self) -> None:
        result, data = self.compare("NAME=\n", "# café 日本語\nNAME=Grüße_世界\n")
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assert_private(result, "café", "日本語", "Grüße_世界")

    def test_quoted_values_can_contain_comment_and_equals_characters(self) -> None:
        result, data = self.compare("A=\nB=\n", "A='SYNTHETIC_#_=_SINGLE' # note\nB=\"SYNTHETIC_#_=_DOUBLE\"#note\n")
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assert_private(result, "SYNTHETIC_#_=_SINGLE", "SYNTHETIC_#_=_DOUBLE")

    def test_empty_quoted_values(self) -> None:
        result, data = self.compare("A=\nB=\n", "A=''\nB=\"\"\n")
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])

    def test_double_quote_escape_and_backslash_parity(self) -> None:
        source = b'A="SYNTHETIC_ESCAPED_\\"_QUOTE"\nB="SYNTHETIC_TRAILING_\\\\"\n'
        result, data = self.compare("A=\nB=\n", source)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assert_private(result, "SYNTHETIC_ESCAPED_", "SYNTHETIC_TRAILING_")

    def test_single_quote_is_not_backslash_escaped(self) -> None:
        result, data = self.compare("PATH_VALUE=\n", "PATH_VALUE='C:\\synthetic\\'\n")
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])

    def test_trailing_text_after_quoted_value_is_rejected(self) -> None:
        for value in ("'SYNTHETIC_QUOTED_SECRET'junk", '"SYNTHETIC_QUOTED_SECRET" junk'):
            with self.subTest(value=value):
                result, data = self.compare("KEY=\n", f"KEY={value}\n")
                self.assert_exit(result, 1)
                self.assertFalse(data["ok"])
                self.assert_error(data, "parse_error", line=1)
                self.assert_private(result, "SYNTHETIC_QUOTED_SECRET", "junk")

    def test_unterminated_quotes_are_rejected_privately(self) -> None:
        for quote in ("'", '"'):
            with self.subTest(quote=quote):
                result, data = self.compare("KEY=\n", f"KEY={quote}SYNTHETIC_UNTERMINATED_SECRET\n")
                self.assert_exit(result, 1)
                self.assert_error(data, "parse_error", line=1)
                self.assert_private(result, "SYNTHETIC_UNTERMINATED_SECRET")

    def test_multiline_quoted_values_are_rejected(self) -> None:
        result, data = self.compare("KEY=\n", 'KEY="SYNTHETIC_MULTILINE_FIRST\nSYNTHETIC_MULTILINE_SECOND"\n')
        self.assert_exit(result, 1)
        self.assert_error(data, "parse_error", line=1)
        self.assert_private(result, "SYNTHETIC_MULTILINE_FIRST", "SYNTHETIC_MULTILINE_SECOND")

    def test_malformed_lines_do_not_echo_input(self) -> None:
        result, data = self.compare("", "# ignored\nSYNTHETIC_BARE_SECRET\n=SYNTHETIC_EMPTY_KEY_SECRET\n")
        self.assert_exit(result, 1)
        self.assert_error(data, "parse_error", line=2)
        self.assertEqual(data["errors"], [{"file": "actual", "line": 2, "code": "parse_error"}])
        self.assert_private(result, "SYNTHETIC_BARE_SECRET", "SYNTHETIC_EMPTY_KEY_SECRET")

    def test_multiline_continuations_are_not_reparsed_as_keys(self) -> None:
        malformed = (
            'EARLIER=SYNTHETIC_EARLY_VALUE\n'
            'TOKEN="SYNTHETIC_MULTILINE_START\n'
            'SYNTHETIC_MULTILINE_SECRET=value\n'
            '"\n'
            'LATER=SYNTHETIC_LATE_VALUE\n'
        )
        valid = "EARLIER=reference\nLATER=reference\n"
        for malformed_file in ("template", "actual"):
            for json_mode in (True, False):
                with self.subTest(malformed_file=malformed_file, json_mode=json_mode):
                    template, actual = (malformed, valid) if malformed_file == "template" else (valid, malformed)
                    result, data = self.compare(template, actual, json_mode=json_mode)
                    self.assert_exit(result, 1)
                    self.assert_private(
                        result, "SYNTHETIC_MULTILINE_SECRET", "SYNTHETIC_MULTILINE_START",
                        "SYNTHETIC_EARLY_VALUE", "SYNTHETIC_LATE_VALUE",
                    )
                    if json_mode:
                        self.assertFalse(data["ok"])
                        self.assertEqual(data["errors"], [{"file": malformed_file, "line": 2, "code": "parse_error"}])
                        # EARLIER was retained, while LATER was never parsed.
                        self.assertEqual(data["missing"], ["LATER"] if malformed_file == "actual" else [])
                        self.assertEqual(data["extra"], ["LATER"] if malformed_file == "template" else [])

    def test_scanning_stops_after_first_parse_error(self) -> None:
        malformed = "EARLIER=value\nSYNTHETIC_BARE_PARSE_ERROR\nLATER=value\nALSO_INVALID\n"
        valid = "EARLIER=reference\nLATER=reference\n"
        for malformed_file in ("template", "actual"):
            with self.subTest(malformed_file=malformed_file):
                template, actual = (malformed, valid) if malformed_file == "template" else (valid, malformed)
                result, data = self.compare(template, actual)
                self.assert_exit(result, 1)
                self.assertFalse(data["ok"])
                self.assertEqual(data["errors"], [{"file": malformed_file, "line": 2, "code": "parse_error"}])
                self.assertEqual(data["missing"], ["LATER"] if malformed_file == "actual" else [])
                self.assertEqual(data["extra"], ["LATER"] if malformed_file == "template" else [])
                self.assert_private(result, "SYNTHETIC_BARE_PARSE_ERROR", "ALSO_INVALID")

    def test_non_identifier_keys_are_rejected(self) -> None:
        for key in ("1BAD", "DASH-KEY", "DOT.KEY", "WHITE SPACE", "café", "A;echo"):
            with self.subTest(key=key):
                result, data = self.compare("", f"{key}=SYNTHETIC_BAD_KEY_VALUE\n")
                self.assert_exit(result, 1)
                self.assert_error(data, "parse_error", line=1)
                self.assert_private(result, "SYNTHETIC_BAD_KEY_VALUE")

    def test_ascii_identifiers_and_case_are_preserved(self) -> None:
        result, data = self.compare("_=\na1=\nA1=\n", "_=one\na1=two\nA1=three\n", strict=True)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        result, data = self.compare("ApiKey=\n", "APIKEY=value\n")
        self.assert_exit(result, 1)
        self.assertEqual(data["missing"], ["ApiKey"])
        self.assertEqual(data["extra"], ["APIKEY"])

    def test_duplicate_in_actual_reports_first_and_repeated_line(self) -> None:
        result, data = self.compare("TOKEN=\n", "# header\nTOKEN=SYNTHETIC_DUPLICATE_SECRET\n\nTOKEN=SYNTHETIC_DUPLICATE_SECRET\n")
        self.assert_exit(result, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["duplicates"], [{"file": "actual", "key": "TOKEN", "first_line": 2, "line": 4}])
        self.assertEqual(data["missing"], [])
        self.assert_private(result, "SYNTHETIC_DUPLICATE_SECRET")

    def test_each_duplicate_references_original_assignment(self) -> None:
        result, data = self.compare("K=\n", "K=one\nK=two\n# comment\nK=three\n")
        self.assert_exit(result, 1)
        self.assertEqual(data["duplicates"], [
            {"file": "actual", "key": "K", "first_line": 1, "line": 2},
            {"file": "actual", "key": "K", "first_line": 1, "line": 4},
        ])

    def test_duplicate_in_template_also_fails(self) -> None:
        result, data = self.compare("K=one\nK=two\n", "K=three\n")
        self.assert_exit(result, 1)
        self.assertFalse(data["ok"])
        self.assertEqual(data["duplicates"], [{"file": "template", "key": "K", "first_line": 1, "line": 2}])

    def test_export_can_be_an_ordinary_key(self) -> None:
        result, data = self.compare("export=\nexported=\n", "export=SYNTHETIC_EXPORT_KEY\nexported=value\n", strict=True)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assert_private(result, "SYNTHETIC_EXPORT_KEY")

    def test_unquoted_values_are_not_evaluated(self) -> None:
        result, data = self.compare("KEY=\nOTHER=\n", 'KEY=$(echo SYNTHETIC_COMMAND > should-not-exist.txt)\nOTHER=a=b#c"d\n')
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assertFalse((self.root / "should-not-exist.txt").exists())
        self.assert_private(result, "SYNTHETIC_COMMAND", 'a=b#c"d')

    def test_nul_is_rejected_even_in_comment(self) -> None:
        for content in (b"KEY=value\0suffix\n", b"# comment\0suffix\n", b"\0\n"):
            with self.subTest(content=content):
                result, data = self.compare("", content)
                self.assert_exit(result, 1)
                self.assert_error(data, "parse_error", line=1)

    def test_utf16_and_utf32_are_rejected(self) -> None:
        for encoding in ("utf-16", "utf-16-be", "utf-32", "utf-32-be"):
            with self.subTest(encoding=encoding):
                content = "K=value\n".encode(encoding)
                if encoding == "utf-16-be":
                    content = b"\xfe\xff" + content
                elif encoding == "utf-32-be":
                    content = b"\x00\x00\xfe\xff" + content
                result, data = self.compare("K=\n", content)
                self.assert_exit(result, 1)
                self.assert_error(data, "unsupported_encoding")

    def test_invalid_utf8_is_rejected(self) -> None:
        for invalid in (b"\xff", b"\xc0\xaf", b"\xed\xa0\x80", b"\xf4\x90\x80\x80", b"\xe2\x82"):
            with self.subTest(invalid=invalid):
                result, data = self.compare("K=\n", b"K=" + invalid + b"\n")
                self.assert_exit(result, 1)
                self.assert_error(data, "unsupported_encoding")

    def test_template_encoding_is_checked(self) -> None:
        result, data = self.compare(b"\xff\xfeK\x00=\x00\n\x00", "K=value\n")
        self.assert_exit(result, 1)
        self.assert_error(data, "unsupported_encoding", file="template")

    def test_file_size_limit_and_exact_boundary(self) -> None:
        boundary = b"K=" + b"x" * (MAX_FILE_BYTES - 3) + b"\n"
        self.assertEqual(len(boundary), MAX_FILE_BYTES)
        result, data = self.compare("K=\n", boundary)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        result, data = self.compare("K=\n", boundary + b"x")
        self.assert_exit(result, 1)
        self.assert_error(data, "file_too_large")

    def test_missing_actual_file_is_operational_error(self) -> None:
        self.template.write_bytes(b"K=\n")
        result = self.execute("--json", self.template, self.actual)
        data = self.report(result)
        self.assert_exit(result, 2)
        self.assertFalse(data["ok"])
        self.assert_error(data, "read_error")

    def test_missing_template_file_is_operational_error(self) -> None:
        self.actual.write_bytes(b"K=SYNTHETIC_READ_ERROR_SECRET\n")
        result = self.execute("--json", self.template, self.actual)
        data = self.report(result)
        self.assert_exit(result, 2)
        self.assertFalse(data["ok"])
        self.assert_error(data, "read_error", file="template")
        self.assert_private(result, "SYNTHETIC_READ_ERROR_SECRET")

    def test_both_missing_files_are_reported(self) -> None:
        result = self.execute("--json", self.template, self.actual)
        data = self.report(result)
        self.assert_exit(result, 2)
        self.assert_error(data, "read_error", file="template")
        self.assert_error(data, "read_error", file="actual")

    def test_directory_is_not_an_env_file(self) -> None:
        self.template.write_bytes(b"K=\n")
        result = self.execute("--json", self.template, self.root)
        data = self.report(result)
        self.assert_exit(result, 2)
        self.assert_error(data, "read_error")

    def test_paths_with_spaces_and_unicode(self) -> None:
        directory = self.root / "configuration space café"
        directory.mkdir()
        template = directory / "example file.env"
        actual = directory / "actual 文件.env"
        template.write_bytes(b"K=\n")
        actual.write_bytes(b"K=SYNTHETIC_UNICODE_PATH_VALUE\n")
        result = self.execute("--json", template, actual)
        data = self.report(result)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assert_private(result, "SYNTHETIC_UNICODE_PATH_VALUE")

    def test_same_file_comparison_is_safe(self) -> None:
        content = b"# same file\nK=SYNTHETIC_SAME_FILE_SECRET\n"
        self.actual.write_bytes(content)
        before = self.actual.stat().st_mtime_ns
        result = self.execute("--json", self.actual, self.actual)
        data = self.report(result)
        self.assert_exit(result, 0)
        self.assertTrue(data["ok"])
        self.assertEqual(self.actual.read_bytes(), content)
        self.assertEqual(self.actual.stat().st_mtime_ns, before)
        self.assert_private(result, "SYNTHETIC_SAME_FILE_SECRET")

    def test_failed_comparison_does_not_modify_inputs(self) -> None:
        template = b"REQUIRED=\nTOKEN=\n"
        actual = b"TOKEN=SYNTHETIC_UNCHANGED_ONE\nTOKEN=SYNTHETIC_UNCHANGED_TWO\n"
        result, _ = self.compare(template, actual)
        self.assert_exit(result, 1)
        self.assertEqual(self.template.read_bytes(), template)
        self.assertEqual(self.actual.read_bytes(), actual)
        self.assertEqual(set(self.root.iterdir()), {self.template, self.actual})
        self.assert_private(result, "SYNTHETIC_UNCHANGED_ONE", "SYNTHETIC_UNCHANGED_TWO")

    def test_json_output_is_deterministic(self) -> None:
        result, data = self.compare("Z=\nA=\nB=\nB=\n", "Q=\nQ=\nC=\nMALFORMED\n")
        self.assert_exit(result, 1)
        self.assertFalse(data["ok"])
        again = self.execute("--json", self.template, self.actual)
        self.report(again)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (again.returncode, again.stdout, again.stderr))

    def test_human_output_does_not_disclose_values(self) -> None:
        for actual in (
            "TOKEN=SYNTHETIC_HUMAN_SUCCESS\n",
            "TOKEN=SYNTHETIC_HUMAN_DUPLICATE_ONE\nTOKEN=SYNTHETIC_HUMAN_DUPLICATE_TWO\nSYNTHETIC_HUMAN_BARE_SECRET\n",
        ):
            with self.subTest(actual=actual):
                result, _ = self.compare("TOKEN=\n", actual, json_mode=False)
                self.assert_exit(result, 0 if "SUCCESS" in actual else 1)
                self.assertTrue(result.stdout or result.stderr)
                self.assert_private(result, "SYNTHETIC_HUMAN_SUCCESS", "SYNTHETIC_HUMAN_DUPLICATE_ONE",
                                    "SYNTHETIC_HUMAN_DUPLICATE_TWO", "SYNTHETIC_HUMAN_BARE_SECRET")

    def test_help_and_version(self) -> None:
        for argument in ("--help", "-h", "--version"):
            with self.subTest(argument=argument):
                result = self.execute(argument)
                self.assert_exit(result, 0)
                self.assertTrue(result.stdout)
                self.assertEqual(result.stderr, b"")

    def test_invalid_cli_usage_returns_two(self) -> None:
        for arguments in (
            (), ("only-one-path",), ("one", "two", "three"),
            ("--unknown",), ("--json",), ("--strict",),
            ("--help", "extra"), ("--version", "extra"),
        ):
            with self.subTest(arguments=arguments):
                result = self.execute(*arguments)
                self.assert_exit(result, 2)


if __name__ == "__main__":
    if len(sys.argv) < 2:
        raise SystemExit("Usage: python tests/test_cli.py PATH_TO_ENVKEYCHECK [unittest options]")
    BINARY = Path(sys.argv.pop(1)).resolve()
    if not BINARY.is_file():
        raise SystemExit(f"Executable does not exist: {BINARY}")
    unittest.main(verbosity=2)
