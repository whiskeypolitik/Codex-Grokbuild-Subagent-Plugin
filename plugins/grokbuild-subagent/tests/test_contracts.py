"""Gate 2 contract tests."""

from __future__ import annotations

import json
import unittest
from unittest import mock

from bridge import contracts


class ContractTests(unittest.TestCase):
    def event(self, kind: str = "agent_message", status: str = "unknown") -> contracts.EventSummary:
        return contracts.EventSummary(kind, status)

    def completion(self, *, changed: tuple[contracts.ChangedFile, ...] = ()) -> contracts.ACPCompletion:
        return contracts.ACPCompletion("end_turn", "done", (self.event(),), changed)

    def artifacts(self) -> dict[str, str]:
        return {"result": "/private/tmp/grokbuild/result.json"}

    def test_exact_bounds_and_failure_taxonomy(self) -> None:
        self.assertEqual(contracts.MAX_ROOT_BYTES, 4096)
        self.assertEqual(contracts.MAX_FRAME_BYTES, 67_108_864)
        self.assertEqual(contracts.MAX_PROMPT_BYTES, 33_554_432)
        self.assertEqual(contracts.MAX_PROMPT_BYTES, contracts.MAX_FRAME_BYTES // 2)
        self.assertEqual(contracts.MAX_TRANSCRIPT_BYTES, 1_073_741_824)
        self.assertEqual(contracts.MAX_CHANGED_FILES, 1024)
        self.assertEqual(
            set(contracts.FAILURE_CODES),
            {"INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE", "ARTIFACT_ERROR", "GROK_EXEC_ERROR", "GROK_TIMEOUT", "GROK_CANCELLED", "GROK_EXIT_ERROR", "ACP_PROTOCOL_ERROR", "ACP_POLICY_ERROR", "ACP_SANDBOX_ERROR", "OUTPUT_OVERFLOW"},
        )

    def test_dataclasses_are_small_json_safe_values(self) -> None:
        changed = contracts.ChangedFile("target.txt", "modified")
        event = contracts.EventSummary("tool_call", "completed")
        turn = contracts.ACPTurn("end_turn", "done", (event,))
        completion = contracts.ACPCompletion("end_turn", "done", (event,), (changed,))
        bridge_result = contracts.BridgeResult("ok", None, completion, self.artifacts())
        self.assertEqual(changed.to_dict(), {"path": "target.txt", "kind": "modified"})
        self.assertEqual(event.to_dict(), {"kind": "tool_call", "status": "completed"})
        self.assertEqual(turn.to_dict()["event_summaries"], [event.to_dict()])
        self.assertEqual(completion.to_dict()["changed_files"], [changed.to_dict()])
        self.assertEqual(bridge_result.to_dict()["outcome"], "ok")
        json.dumps(bridge_result.to_dict())

    def test_tool_input_accepts_multiline_prompt_and_rejects_bad_shape(self) -> None:
        parsed = contracts.parse_tool_input({"root": "/tmp/repo", "prompt": "line one\nline two"})
        self.assertEqual(parsed.prompt, "line one\nline two")
        for value in (None, [], {"root": "/tmp"}, {"prompt": "x"}, {"root": "/tmp", "prompt": "x", "extra": 1}, {"root": 12, "prompt": "x"}):
            with self.subTest(value=value), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.parse_tool_input(value)
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_text_rejects_controls_credentials_and_bounds(self) -> None:
        for prompt in ("x\x01", "Authorization: Bearer secret"):
            with self.subTest(prompt=prompt[:20]), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.parse_tool_input({"root": "/tmp/repo", "prompt": prompt})
            self.assertEqual(raised.exception.code, "INVALID_INPUT")
        with mock.patch.object(contracts, "MAX_PROMPT_BYTES", 8):
            with self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.parse_tool_input({"root": "/tmp/repo", "prompt": "p" * 9})
        self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_success_result_uses_result_not_legacy_report(self) -> None:
        payload = contracts.result_payload("ok", None, self.completion(), self.artifacts())
        self.assertEqual(set(payload), {"outcome", "code", "result", "artifacts"})
        self.assertNotIn("report", payload)
        self.assertEqual(payload["result"]["changed_files"], [])
        json.dumps(payload)

    def test_failure_shape_and_pre_run_artifact_rule(self) -> None:
        payload = contracts.result_payload("error", "ACP_PROTOCOL_ERROR", None, self.artifacts())
        self.assertEqual(payload["result"], None)
        self.assertEqual(payload["artifacts"], self.artifacts())
        with self.assertRaises(contracts.BridgeFailure):
            contracts.result_payload("error", "INVALID_ROOT", None, self.artifacts())

    def test_completion_bounds_and_enum_validation(self) -> None:
        cases = (
            contracts.ACPCompletion("end_turn", None, (), tuple(contracts.ChangedFile(str(i), "added") for i in range(1025))),
            contracts.ACPCompletion("end_turn", None, (self.event("invalid", "unknown"),), ()),
            contracts.ACPCompletion("end_turn", None, (), (contracts.ChangedFile("x", "invalid"),)),
        )
        for completion in cases:
            with self.subTest(completion=completion), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload("ok", None, completion, self.artifacts())
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_completion_has_no_final_message_or_event_count_cap(self) -> None:
        events = tuple(self.event() for _ in range(1_100))
        completion = contracts.ACPCompletion("end_turn", "x" * 9_000, events, ())
        result = contracts.result_payload("ok", None, completion, self.artifacts())["result"]
        self.assertEqual(len(result["final_message"]), 9_000)
        self.assertEqual(len(result["event_summaries"]), 1_100)

    def test_build_prompt_contains_only_mode_boundary_and_user_prompt(self) -> None:
        review = contracts.build_prompt("review", "Inspect target.")
        task = contracts.build_prompt("task", "Edit target.")
        self.assertIn("Inspect target.", review)
        self.assertIn("Edit target.", task)
        self.assertNotIn("STATUS:", review)
        self.assertNotIn("FILES_CHANGED:", task)

    def test_artifact_paths_reject_relative_escape_and_credential_markers(self) -> None:
        for value in ("relative/result.json", "/tmp/a/../secret", "/tmp/token=secret/result.json"):
            with self.subTest(value=value):
                with self.assertRaises(contracts.BridgeFailure) as raised:
                    contracts.result_payload("ok", None, self.completion(), {"result": value})
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_all_fixed_event_statuses_are_accepted(self) -> None:
        for status in ("pending", "in_progress", "completed", "failed", "unknown"):
            completion = contracts.ACPCompletion("end_turn", None, (self.event("tool_call", status),), ())
            self.assertEqual(contracts.result_payload("ok", None, completion, self.artifacts())["result"]["event_summaries"][0]["status"], status)

    def test_null_final_message_is_valid(self) -> None:
        completion = contracts.ACPCompletion("end_turn", None, (), ())
        self.assertIsNone(contracts.result_payload("ok", None, completion, self.artifacts())["result"]["final_message"])

    def test_result_payload_rejects_contradictory_success_and_error_inputs(self) -> None:
        with self.assertRaises(contracts.BridgeFailure):
            contracts.result_payload("ok", "ACP_PROTOCOL_ERROR", self.completion(), self.artifacts())
        with self.assertRaises(contracts.BridgeFailure):
            contracts.result_payload("error", "ACP_PROTOCOL_ERROR", self.completion(), None)

    # Restored baseline contract coverage, reconciled to ACP-only results.
    def test_relative_root_is_accepted_before_filesystem_validation(self) -> None:
        parsed = contracts.parse_tool_input({"root": "relative/repository", "prompt": "Inspect."})
        self.assertEqual(parsed.root, "relative/repository")

    def test_parse_tool_input_rejects_extra_keys_and_wrong_prompt_types(self) -> None:
        for value in (
            {"root": "/tmp", "prompt": "x", "extra": True},
            {"root": "/tmp", "prompt": 3},
            "not an object",
        ):
            with self.subTest(value=value), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.parse_tool_input(value)
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_parse_tool_input_rejects_empty_and_nul_fields(self) -> None:
        for value in (
            {"root": "", "prompt": "x"},
            {"root": "/tmp", "prompt": ""},
            {"root": "/tmp\x00", "prompt": "x"},
            {"root": "/tmp", "prompt": "x\x00y"},
        ):
            with self.subTest(value=value), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.parse_tool_input(value)
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_result_payload_success_and_post_run_failure_are_json_safe(self) -> None:
        success = contracts.result_payload("ok", None, self.completion(), self.artifacts())
        failure = contracts.result_payload("error", "GROK_EXIT_ERROR", None, self.artifacts())
        self.assertEqual(success["outcome"], "ok")
        self.assertEqual(failure["code"], "GROK_EXIT_ERROR")
        json.dumps(success)
        json.dumps(failure)

    def test_result_payload_rejects_invalid_outcome_and_missing_success_result(self) -> None:
        for args in (
            ("other", None, None, None),
            ("ok", None, None, self.artifacts()),
            ("ok", None, self.completion(), None),
            ("error", None, None, None),
        ):
            with self.subTest(args=args), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload(*args)
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_pre_run_failure_cannot_expose_any_artifact_mapping(self) -> None:
        for code in ("INVALID_INPUT", "INVALID_ROOT", "INVALID_WORKTREE"):
            with self.subTest(code=code), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload("error", code, None, self.artifacts())
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_result_payload_rejects_forged_completion_values(self) -> None:
        invalid = (
            contracts.ACPCompletion("end_turn", "x\x00", (), ()),
            contracts.ACPCompletion("end_turn", "x", (contracts.EventSummary("bad", "unknown"),), ()),
            contracts.ACPCompletion("end_turn", "x", (), (contracts.ChangedFile("x", "bad"),)),
        )
        for completion in invalid:
            with self.subTest(completion=completion), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload("ok", None, completion, self.artifacts())
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_final_message_still_rejects_invalid_text(self) -> None:
        for value in ("x\x00", "\ud800"):
            completion = contracts.ACPCompletion("end_turn", value, (), ())
            with self.subTest(size=len(value)), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload("ok", None, completion, self.artifacts())
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_unhashable_failure_code_is_a_typed_input_error(self) -> None:
        with self.assertRaises(contracts.BridgeFailure) as raised:
            contracts.result_payload("error", [], None, None)
        self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_artifact_mapping_rejects_non_string_and_unsafe_paths(self) -> None:
        for value in ({"result": 12}, {"result": "relative/result.json"}, {"result": "/tmp/a/../b"}):
            with self.subTest(value=value), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload("ok", None, self.completion(), value)
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_bridge_failure_rejects_unknown_codes_without_leaking_detail(self) -> None:
        with self.assertRaises(ValueError):
            contracts.BridgeFailure("NOT_A_FAILURE_CODE", "private detail")

    def test_prompt_byte_bound_is_utf8_bytes_not_character_count(self) -> None:
        with mock.patch.object(contracts, "MAX_PROMPT_BYTES", 3):
            with self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.parse_tool_input({"root": "/tmp", "prompt": "éé"})
        self.assertEqual(raised.exception.code, "INVALID_INPUT")

    def test_changed_file_paths_reject_controls_and_invalid_utf8(self) -> None:
        invalid = (
            contracts.ChangedFile("target\x01.txt", "modified"),
            contracts.ChangedFile("\ud800", "modified"),
        )
        for changed in invalid:
            completion = contracts.ACPCompletion("end_turn", None, (), (changed,))
            with self.subTest(path=repr(changed.path)), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload("ok", None, completion, self.artifacts())
            self.assertEqual(raised.exception.code, "INVALID_INPUT")


if __name__ == "__main__":
    unittest.main()
