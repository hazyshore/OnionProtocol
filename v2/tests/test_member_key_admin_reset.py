import sys
import unittest
from unittest.mock import patch
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.cloudflare_r2_mod_mirror_worker import member_key_admin as admin  # noqa: E402


class ResetMemberKeyTests(unittest.TestCase):
    def setUp(self):
        self.member = {
            "key_hash": "intermediate-hash",
            "tier": "paid",
            "status": "active",
            "quota_bytes_day": 5368709120,
            "expires_at": 1789858273,
            "is_permanent": 0,
            "max_devices": 1,
            "label": "afdian-test-user",
            "afdian_user_id": "afdian-user-1",
        }

    def test_partial_state_is_recovered_in_one_d1_request(self):
        queries = [[], [self.member]]
        calls = []

        def query(_database, sql):
            calls.append(sql)
            return queries.pop(0)

        with (
            patch.object(admin, "d1_query", side_effect=query),
            patch.object(admin, "d1_execute_file") as execute,
            patch.object(admin, "generate_key", return_value="opz_paid_test-key"),
            patch.object(admin.time, "sleep"),
        ):
            result = admin.reset_member_key("db", key_hash="old-hash")

        self.assertEqual(result["new_key_hash"], admin.sha256_hex("opz_paid_test-key"))
        execute.assert_called_once()
        sql = execute.call_args.args[1]
        self.assertNotIn("BEGIN", sql)
        self.assertNotIn("COMMIT", sql)
        self.assertIn("UPDATE afdian_orders", sql)
        self.assertIn("DELETE FROM key_devices", sql)
        self.assertIn("DELETE FROM download_tickets", sql)
        self.assertEqual(len([call for call in calls if "SELECT key_hash FROM member_keys" in call]), 0)

    def test_committed_write_with_lost_response_returns_original_candidate(self):
        with (
            patch.object(
                admin,
                "d1_query",
                side_effect=[[self.member], [{"key_hash": "committed"}]],
            ),
            patch.object(admin, "d1_execute_file", side_effect=RuntimeError("response lost")) as execute,
            patch.object(admin, "generate_key", return_value="opz_paid_committed-candidate"),
            patch.object(admin.time, "sleep"),
        ):
            result = admin.reset_member_key("db", key_hash="intermediate-hash")

        execute.assert_called_once()
        self.assertEqual(result["key"], "opz_paid_committed-candidate")

    def test_lost_response_retries_same_candidate_key(self):
        queries = [
            [self.member],
            [],  # first write response was lost; candidate is not visible yet
            [{"key_hash": "new-hash"}],
        ]
        executions = []

        def execute(_database, sql):
            executions.append(sql)
            if len(executions) == 1:
                raise RuntimeError("fetch failed")

        with (
            patch.object(admin, "d1_query", side_effect=lambda _database, _sql: queries.pop(0)),
            patch.object(admin, "d1_execute_file", side_effect=execute),
            patch.object(admin, "generate_key", return_value="opz_paid_same-candidate"),
            patch.object(admin.time, "sleep"),
        ):
            result = admin.reset_member_key("db", key_hash="intermediate-hash")

        self.assertEqual(len(executions), 2)
        self.assertEqual(result["key"], "opz_paid_same-candidate")
        self.assertEqual(executions[0], executions[1])


if __name__ == "__main__":
    unittest.main()
