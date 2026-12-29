"""Unit tests for the build-spec extraction, release diffing, and harness sync pipeline."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import diff_builds  # noqa: E402
import extract_spec  # noqa: E402
import sync_harness  # noqa: E402


SAMPLE_STRINGS = [
    "https://api.anthropic.com/v1/messages\n",
    "https://api-staging.anthropic.comno\n",
    "wss://bridge.claudeusercontent.com/v1/environments/bridge\n",
    "https://browser-intake-us5-datadoghq.com/api/v2/logs\n",
    "https://mcp.linear.app\n",
    "https://registry.npmjs.org\n",
    "https://example.invalid\n",
    "https://REGION-aiplatform-ENDPOINT.googleapis.com\n",
    "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC DISABLE_TELEMETRY DISABLE_AUTOUPDATER\n",
    "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT\n",
    "CLAUDE_CODE_ENABLE_TELEMETRY ANTHROPIC_BASE_URL\n",
    "anthropic-version 2023-06-01 message_start content_block_delta text_delta message_stop\n",
    "/v1/messages/count_tokens /api/event_logging/v2/batch /v1/code/sessions\n",
    "/etc/machine-id IOPlatformUUID claude-sonnet-4-5\n",
]


class SpecPipelineTest(unittest.TestCase):
    def test_extract_categorizes_hosts_and_cleans_glued_tlds(self):
        spec = extract_spec.extract_spec(SAMPLE_STRINGS, version="2.1.357")
        self.assertIn("api.anthropic.com", spec["hosts"]["first_party"])
        self.assertIn("api-staging.anthropic.com", spec["hosts"]["first_party"])
        self.assertIn("bridge.claudeusercontent.com", spec["hosts"]["bridge_realtime"])
        self.assertIn("browser-intake-us5-datadoghq.com", spec["hosts"]["telemetry_crash"])
        self.assertIn("mcp.linear.app", spec["hosts"]["mcp_connectors"])
        self.assertIn("registry.npmjs.org", spec["hosts"]["registries"])
        self.assertEqual(spec["hosts"]["uncategorized"], [])
        self.assertFalse(spec["protocol"]["openai_dialect_present"])
        self.assertIn("2023-06-01", spec["protocol"]["anthropic_versions"])
        self.assertIn("claude-sonnet-4-5", spec["models"])

    def test_diff_flags_new_bridge_host_and_removed_kill_switch(self):
        old_spec = extract_spec.extract_spec(SAMPLE_STRINGS, version="2.1.357")
        updated = [
            line.replace("DISABLE_TELEMETRY", "")
            for line in SAMPLE_STRINGS
        ] + [
            "wss://relay2.claudeusercontent.com\n",
            "https://brandnew-mystery-host.io\n",
            "CLAUDE_CODE_ENABLE_CLOUD_SYNC\n",
        ]
        new_spec = extract_spec.extract_spec(updated, version="2.1.358")
        diff = diff_builds.compare_specs(old_spec, new_spec)

        self.assertIn("relay2.claudeusercontent.com", diff["sections"]["hosts.bridge_realtime"]["added"])
        self.assertIn("brandnew-mystery-host.io", diff["sections"]["hosts.uncategorized"]["added"])
        self.assertIn("DISABLE_TELEMETRY", diff["sections"]["env_vars.kill_switches"]["removed"])
        self.assertTrue(any("bridge_realtime" in r for r in diff["risks"]))
        self.assertTrue(any("uncategorized" in r for r in diff["risks"]))
        self.assertTrue(any("Removed kill switch" in r for r in diff["risks"]))

    def test_sync_harness_writes_and_checks_cleanly(self):
        spec = extract_spec.extract_spec(SAMPLE_STRINGS, version="2.1.357")
        with tempfile.TemporaryDirectory() as tmp:
            t = Path(tmp)
            spec_path = t / "spec.json"
            harness_path = t / "run_harness.sh"
            bl_path = t / "hosts.blocklist"
            spec_path.write_text(json.dumps(spec), encoding="utf-8")

            # Check fails before sync
            self.assertEqual(
                sync_harness.main([str(spec_path), "--harness", str(harness_path), "--blocklist", str(bl_path), "--check"]),
                1,
            )
            # Sync writes both files
            self.assertEqual(
                sync_harness.main([str(spec_path), "--harness", str(harness_path), "--blocklist", str(bl_path)]),
                0,
            )
            # Strict check now passes
            self.assertEqual(
                sync_harness.main([str(spec_path), "--harness", str(harness_path), "--blocklist", str(bl_path), "--check", "--strict"]),
                0,
            )
            harness_text = harness_path.read_text(encoding="utf-8")
            self.assertIn('export CLAUDE_CODE_DISABLE_UNKNOWN_MODEL_WINDOW_ENFORCEMENT="1"', harness_text)
            self.assertIn("unset CLAUDE_CODE_ENABLE_TELEMETRY", harness_text)
            self.assertIn("0.0.0.0 bridge.claudeusercontent.com", bl_path.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
