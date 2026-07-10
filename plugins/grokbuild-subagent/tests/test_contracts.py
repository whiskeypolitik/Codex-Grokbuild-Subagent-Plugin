"""Contract, prompt, and report-parser tests for the Task 2 bridge surface."""

from __future__ import annotations

import importlib
import json
import unittest
from typing import Any


def _load_contracts() -> Any:
    """Load the production module without turning the TDD RED into an error."""

    try:
        return importlib.import_module("bridge.contracts")
    except (ImportError, ModuleNotFoundError):
        return None


class ContractsTestCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.contracts = _load_contracts()

    def setUp(self) -> None:
        self.assertIsNotNone(
            self.contracts,
            "bridge.contracts is missing; implement the Task 2 contract module",
        )

    def assert_failure(self, callback: Any, code: str) -> None:
        with self.assertRaises(self.contracts.BridgeFailure) as raised:
            callback()
        self.assertEqual(raised.exception.code, code)

    def assert_typed_failure_without_unexpected_error(self, callback: Any, code: str) -> None:
        try:
            callback()
        except self.contracts.BridgeFailure as raised:
            self.assertEqual(raised.code, code)
        except Exception as raised:  # pragma: no cover - turns leaked exceptions into RED failures
            self.fail(f"expected BridgeFailure({code}), got {type(raised).__name__}: {raised}")
        else:
            self.fail(f"expected BridgeFailure({code})")

    def report(self, status: str = "DONE", **overrides: str) -> Any:
        values = {
            "status": status,
            "files_changed": "bridge/contracts.py",
            "tests_run": "/opt/homebrew/bin/python3 -m unittest",
            "result": "All checks passed",
            "concerns": "",
        }
        values.update(overrides)
        return self.contracts.Report(**values)

    def valid_artifacts(self) -> dict[str, str]:
        return {"run_dir": "/private/tmp/grokbuild-subagent/runs/run-1"}

    def test_named_bounds_and_failure_taxonomy_are_exact(self) -> None:
        expected_bounds = {
            "MAX_ROOT_BYTES": 4096,
            "MAX_PROMPT_BYTES": 65536,
            "MAX_STDOUT_BYTES": 262144,
            "MAX_STDERR_BYTES": 262144,
            "MAX_REPORT_BYTES": 65536,
            "MAX_REPORT_FIELD_CHARS": 8192,
        }
        for name, value in expected_bounds.items():
            self.assertEqual(getattr(self.contracts, name), value)

        self.assertEqual(
            set(self.contracts.FAILURE_CODES),
            {
                "INVALID_INPUT",
                "INVALID_ROOT",
                "INVALID_WORKTREE",
                "ARTIFACT_ERROR",
                "GROK_EXEC_ERROR",
                "GROK_TIMEOUT",
                "GROK_CANCELLED",
                "GROK_SANDBOX_ERROR",
                "GROK_EXIT_ERROR",
                "GROK_REPORT_ERROR",
            },
        )

    def test_parse_tool_input_accepts_exact_shape_and_deferred_root_validation(self) -> None:
        parsed = self.contracts.parse_tool_input(
            {"root": "relative/repository", "prompt": "Inspect the repository."}
        )
        self.assertIsInstance(parsed, self.contracts.ToolInput)
        self.assertEqual(parsed.root, "relative/repository")
        self.assertEqual(parsed.prompt, "Inspect the repository.")

    def test_parse_tool_input_rejects_missing_extra_and_wrong_shape(self) -> None:
        invalid_values = [
            None,
            [],
            "text",
            {"root": "/tmp/repo"},
            {"prompt": "task"},
            {"root": "/tmp/repo", "prompt": "task", "extra": True},
            {"root": 12, "prompt": "task"},
            {"root": "/tmp/repo", "prompt": 12},
        ]
        for value in invalid_values:
            self.assert_failure(lambda value=value: self.contracts.parse_tool_input(value), "INVALID_INPUT")

    def test_parse_tool_input_rejects_empty_over_bound_and_nul_values(self) -> None:
        self.assert_failure(
            lambda: self.contracts.parse_tool_input({"root": "", "prompt": "task"}),
            "INVALID_INPUT",
        )
        self.assert_failure(
            lambda: self.contracts.parse_tool_input({"root": "/tmp/repo", "prompt": ""}),
            "INVALID_INPUT",
        )
        self.assert_failure(
            lambda: self.contracts.parse_tool_input(
                {"root": "r" * (self.contracts.MAX_ROOT_BYTES + 1), "prompt": "task"}
            ),
            "INVALID_INPUT",
        )
        self.assert_failure(
            lambda: self.contracts.parse_tool_input(
                {"root": "/tmp/repo", "prompt": "p" * (self.contracts.MAX_PROMPT_BYTES + 1)}
            ),
            "INVALID_INPUT",
        )
        self.assert_failure(
            lambda: self.contracts.parse_tool_input({"root": "/tmp/repo\x00", "prompt": "task"}),
            "INVALID_INPUT",
        )
        self.assert_failure(
            lambda: self.contracts.parse_tool_input({"root": "/tmp/repo", "prompt": "ta\x00sk"}),
            "INVALID_INPUT",
        )

    def test_result_payload_valid_success_and_failure_shapes_are_json_safe(self) -> None:
        report = self.report()
        success = self.contracts.result_payload("ok", None, report, self.valid_artifacts())
        self.assertEqual(set(success), {"outcome", "code", "report", "artifacts"})
        self.assertEqual(success["outcome"], "ok")
        self.assertIsNone(success["code"])
        self.assertEqual(success["report"]["status"], "DONE")
        self.assertEqual(success["artifacts"], self.valid_artifacts())
        json.dumps(success)

        pre_run = self.contracts.result_payload("error", "INVALID_INPUT", None, None)
        self.assertEqual(pre_run, {
            "outcome": "error",
            "code": "INVALID_INPUT",
            "report": None,
            "artifacts": None,
        })
        post_run = self.contracts.result_payload(
            "error", "GROK_EXIT_ERROR", None, self.valid_artifacts()
        )
        self.assertEqual(post_run["outcome"], "error")
        self.assertEqual(post_run["code"], "GROK_EXIT_ERROR")
        self.assertIsNone(post_run["report"])
        self.assertEqual(post_run["artifacts"], self.valid_artifacts())
        json.dumps(post_run)

    def test_result_payload_rejects_contradictory_combinations(self) -> None:
        report = self.report()
        invalid_cases = [
            ("other", None, None, None),
            ("ok", "INVALID_INPUT", report, self.valid_artifacts()),
            ("ok", None, None, self.valid_artifacts()),
            ("ok", None, report, None),
            ("error", None, None, None),
            ("error", "INVALID_INPUT", report, None),
            ("error", "NOT_A_CODE", None, None),
            ("error", "INVALID_INPUT", None, "raw output"),
        ]
        for args in invalid_cases:
            self.assert_failure(lambda args=args: self.contracts.result_payload(*args), "INVALID_INPUT")

    def test_result_payload_rejects_artifacts_for_pre_run_failures(self) -> None:
        for code in ("INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE"):
            self.assert_failure(
                lambda code=code: self.contracts.result_payload(
                    "error", code, None, self.valid_artifacts()
                ),
                "INVALID_INPUT",
            )

    def test_result_payload_rejects_invalid_report_instances(self) -> None:
        invalid_reports = (
            self.report(status="NOT_A_STATUS"),
            self.report(files_changed=object()),
            self.report(tests_run=["not", "json-safe"]),
        )
        for report in invalid_reports:
            self.assert_failure(
                lambda report=report: self.contracts.result_payload(
                    "ok", None, report, self.valid_artifacts()
                ),
                "INVALID_INPUT",
            )

    def test_result_payload_rejects_forged_report_field_with_nul(self) -> None:
        report = self.report(concerns="contains\x00nul")
        self.assert_typed_failure_without_unexpected_error(
            lambda: self.contracts.result_payload("ok", None, report, self.valid_artifacts()),
            "INVALID_INPUT",
        )

    def test_result_payload_rejects_forged_report_field_over_max_chars(self) -> None:
        report = self.report(result="x" * (self.contracts.MAX_REPORT_FIELD_CHARS + 1))
        self.assert_typed_failure_without_unexpected_error(
            lambda: self.contracts.result_payload("ok", None, report, self.valid_artifacts()),
            "INVALID_INPUT",
        )

    def test_result_payload_rejects_unhashable_error_codes_as_typed_input_failures(self) -> None:
        self.assert_typed_failure_without_unexpected_error(
            lambda: self.contracts.result_payload("error", [], None, None),
            "INVALID_INPUT",
        )

    def test_result_payload_rejects_unsafe_artifact_values(self) -> None:
        report = self.report()
        for artifacts in (
            {"run_dir": 12},
            {"run_dir": None},
            {"run_dir": "raw secret output"},
            ["/private/tmp/run"],
        ):
            self.assert_failure(
                lambda artifacts=artifacts: self.contracts.result_payload(
                    "ok", None, report, artifacts
                ),
                "INVALID_INPUT",
            )

    def test_bridge_failure_rejects_unknown_codes(self) -> None:
        with self.assertRaises(ValueError):
            self.contracts.BridgeFailure("NOT_A_FAILURE_CODE", "bad")


class PromptAndReportTests(ContractsTestCase):
    def report_bytes(self, status: str = "DONE", *, crlf: bool = False, final_lf: bool = True) -> bytes:
        lines = [
            f"STATUS: {status}",
            "FILES_CHANGED: bridge/contracts.py",
            "TESTS_RUN: /opt/homebrew/bin/python3 -m unittest",
            "RESULT: All checks passed",
            "CONCERNS:",
        ]
        newline = "\r\n" if crlf else "\n"
        text = newline.join(lines)
        if final_lf:
            text += newline
        return text.encode("utf-8")

    def test_parse_report_accepts_each_allowed_status_and_exact_fields(self) -> None:
        for status in ("DONE", "DONE_WITH_CONCERNS", "BLOCKED"):
            parsed = self.contracts.parse_report(self.report_bytes(status))
            self.assertIsInstance(parsed, self.contracts.Report)
            self.assertEqual(parsed.status, status)
            self.assertEqual(parsed.files_changed, "bridge/contracts.py")
            self.assertEqual(parsed.tests_run, "/opt/homebrew/bin/python3 -m unittest")
            self.assertEqual(parsed.result, "All checks passed")
            self.assertEqual(parsed.concerns, "")

    def test_parse_report_accepts_empty_fields_and_narrative(self) -> None:
        raw = (
            "Here is the requested report.\n"
            "STATUS: DONE\n"
            "FILES_CHANGED:\n"
            "TESTS_RUN:\n"
            "RESULT:\n"
            "CONCERNS:\n"
            "End of report."
        ).encode("utf-8")
        parsed = self.contracts.parse_report(raw)
        self.assertEqual(parsed.files_changed, "")
        self.assertEqual(parsed.tests_run, "")
        self.assertEqual(parsed.result, "")
        self.assertEqual(parsed.concerns, "")

    def test_parse_report_accepts_bom_crlf_and_missing_final_lf(self) -> None:
        raw = b"\xef\xbb\xbf" + self.report_bytes("DONE_WITH_CONCERNS", crlf=True, final_lf=False)
        self.assertEqual(self.contracts.parse_report(raw).status, "DONE_WITH_CONCERNS")

    def test_parse_report_rejects_duplicate_reordered_and_header_like_lines(self) -> None:
        cases = [
            b"\n".join(
                [
                    b"STATUS: DONE",
                    b"FILES_CHANGED: one",
                    b"FILES_CHANGED: two",
                    b"TESTS_RUN: tests",
                    b"RESULT: ok",
                    b"CONCERNS:",
                ]
            ),
            b"\n".join(
                [
                    b"STATUS: DONE",
                    b"TESTS_RUN: tests",
                    b"FILES_CHANGED: one",
                    b"RESULT: ok",
                    b"CONCERNS:",
                ]
            ),
            b"\n".join(
                [
                    b"STATUS: DONE",
                    b"FILES_CHANGED: one",
                    b"NOT_A_HEADER: value",
                    b"TESTS_RUN: tests",
                    b"RESULT: ok",
                    b"CONCERNS:",
                ]
            ),
            self.report_bytes("DONE") + b"STATUS: BLOCKED\n",
        ]
        for raw in cases:
            self.assert_failure(lambda raw=raw: self.contracts.parse_report(raw), "GROK_REPORT_ERROR")

    def test_parse_report_rejects_invalid_status_and_cancellation_marker(self) -> None:
        raw = self.report_bytes("GROK_CANCELLED")
        self.assert_failure(lambda: self.contracts.parse_report(raw), "GROK_REPORT_ERROR")
        self.assert_failure(lambda: self.contracts.parse_report(b"GROK_CANCELLED"), "GROK_REPORT_ERROR")

    def test_parse_report_rejects_invalid_utf8_nul_and_empty_output(self) -> None:
        for raw in (b"", b"\xff\xfeSTATUS: DONE", self.report_bytes() + b"\x00"):
            self.assert_failure(lambda raw=raw: self.contracts.parse_report(raw), "GROK_REPORT_ERROR")

    def test_parse_report_rejects_report_and_field_bounds(self) -> None:
        over_report = b"x" * (self.contracts.MAX_REPORT_BYTES + 1)
        self.assert_failure(lambda: self.contracts.parse_report(over_report), "GROK_REPORT_ERROR")

        huge_field = "x" * (self.contracts.MAX_REPORT_FIELD_CHARS + 1)
        raw = (
            f"STATUS: DONE\nFILES_CHANGED: {huge_field}\nTESTS_RUN: tests\nRESULT: ok\nCONCERNS:\n"
        ).encode("utf-8")
        self.assertLess(len(raw), self.contracts.MAX_REPORT_BYTES)
        self.assert_failure(lambda: self.contracts.parse_report(raw), "GROK_REPORT_ERROR")

        raw_space_field = (
            "STATUS: DONE\n"
            f"FILES_CHANGED:{' ' * (self.contracts.MAX_REPORT_FIELD_CHARS + 1)}\n"
            "TESTS_RUN: tests\n"
            "RESULT: ok\n"
            "CONCERNS:\n"
        ).encode("utf-8")
        self.assertLess(len(raw_space_field), self.contracts.MAX_REPORT_BYTES)
        self.assert_failure(
            lambda: self.contracts.parse_report(raw_space_field), "GROK_REPORT_ERROR"
        )

    def test_build_prompt_preserves_user_task_mode_instruction_and_header_order(self) -> None:
        user_prompt = "Inspect this repository and report the result."
        header_block = [
            "STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED",
            "FILES_CHANGED:",
            "TESTS_RUN:",
            "RESULT:",
            "CONCERNS:",
        ]
        instructions = {
            "review": "Execution mode: review. Use the built-in read-only sandbox. Do not modify the repository.",
            "task": "Execution mode: task. Use the built-in workspace sandbox. Make only the requested changes in the selected linked worktree.",
        }
        for mode, instruction in instructions.items():
            prompt = self.contracts.build_prompt(mode, user_prompt)
            self.assertTrue(prompt.startswith(user_prompt))
            self.assertLess(prompt.index(user_prompt), prompt.index(instruction))
            self.assertEqual(prompt.count(instruction), 1)
            cursor = -1
            for header in header_block:
                index = prompt.index(header)
                self.assertGreater(index, cursor)
                cursor = index
                self.assertEqual(prompt.count(header), 1)
            self.assertEqual(prompt.count("STATUS: DONE | DONE_WITH_CONCERNS | BLOCKED"), 1)

    def test_build_prompt_rejects_invalid_mode_and_invalid_user_prompt(self) -> None:
        self.assert_failure(
            lambda: self.contracts.build_prompt("unknown", "task"), "INVALID_INPUT"
        )
        self.assert_typed_failure_without_unexpected_error(
            lambda: self.contracts.build_prompt([], "task"), "INVALID_INPUT"
        )
        self.assert_failure(
            lambda: self.contracts.build_prompt("review", ""), "INVALID_INPUT"
        )
        self.assert_failure(
            lambda: self.contracts.build_prompt("review", "x" * (self.contracts.MAX_PROMPT_BYTES + 1)),
            "INVALID_INPUT",
        )
        self.assert_failure(
            lambda: self.contracts.build_prompt("review", "task\x00"), "INVALID_INPUT"
        )


if __name__ == "__main__":
    unittest.main()
