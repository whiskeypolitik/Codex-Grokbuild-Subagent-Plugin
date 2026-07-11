"""Gate 2 contract tests."""

from __future__ import annotations

import json
import unittest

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
        self.assertEqual(contracts.MAX_PROMPT_BYTES, 65536)
        self.assertEqual(contracts.MAX_FRAME_BYTES, 262144)
        self.assertEqual(contracts.MAX_TRANSCRIPT_BYTES, 1048576)
        self.assertEqual(contracts.MAX_STDERR_BYTES, 262144)
        self.assertEqual(contracts.MAX_FINAL_MESSAGE_CHARS, 8192)
        self.assertEqual(contracts.MAX_EVENT_SUMMARIES, 128)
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
        for prompt in ("x\x01", "Authorization: Bearer secret", "p" * (contracts.MAX_PROMPT_BYTES + 1)):
            with self.subTest(prompt=prompt[:20]), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.parse_tool_input({"root": "/tmp/repo", "prompt": prompt})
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
            contracts.ACPCompletion("end_turn", "x" * (contracts.MAX_FINAL_MESSAGE_CHARS + 1), (), ()),
            contracts.ACPCompletion("end_turn", None, tuple(self.event() for _ in range(129)), ()),
            contracts.ACPCompletion("end_turn", None, (), tuple(contracts.ChangedFile(str(i), "added") for i in range(1025))),
            contracts.ACPCompletion("end_turn", None, (self.event("invalid", "unknown"),), ()),
            contracts.ACPCompletion("end_turn", None, (), (contracts.ChangedFile("x", "invalid"),)),
        )
        for completion in cases:
            with self.subTest(completion=completion), self.assertRaises(contracts.BridgeFailure) as raised:
                contracts.result_payload("ok", None, completion, self.artifacts())
            self.assertEqual(raised.exception.code, "INVALID_INPUT")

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


if __name__ == "__main__":
    unittest.main()
