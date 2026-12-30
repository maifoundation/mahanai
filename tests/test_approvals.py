from __future__ import annotations

import json
import threading
import unittest
import urllib.error
import urllib.request

from mahanai import approvals, server


class DiffRowTests(unittest.TestCase):
    def test_side_by_side_aligns_changes_and_collapses_context(self) -> None:
        old = "\n".join(f"l{i}" for i in range(20))
        new = old.replace("l10", "L10") + "\nextra"
        rows = approvals.side_by_side(old, new)
        kinds = [r["t"] for r in rows]
        self.assertEqual(["skip"], kinds[:1])
        chg = next(r for r in rows if r["t"] == "chg")
        self.assertEqual(("l10", "L10", 11, 11), (chg["l"], chg["r"], chg["ln"], chg["rn"]))
        self.assertEqual("extra", rows[-1]["r"])
        self.assertEqual("add", rows[-1]["t"])
        self.assertLess(len(rows), 20)

    def test_identical_text_has_only_equal_rows(self) -> None:
        self.assertTrue(all(r["t"] == "eq" for r in approvals.side_by_side("a\nb", "a\nb")))


class QueueTests(unittest.TestCase):
    def test_submit_decide_wait(self) -> None:
        q = approvals.ApprovalQueue()
        item_id = q.submit("shell", command="ls")
        self.assertEqual(approvals.PENDING, q.wait(item_id, 0.01))
        threading.Timer(0.05, q.decide, args=(item_id, True)).start()
        self.assertEqual(approvals.APPROVED, q.wait(item_id, 2))
        self.assertFalse(q.decide(item_id, False))  # already decided
        self.assertEqual(1, len(q.list()["history"]))

    def test_rejects_bad_kind_and_oversized(self) -> None:
        q = approvals.ApprovalQueue()
        with self.assertRaises(ValueError):
            q.submit("rm")
        with self.assertRaises(ValueError):
            q.submit("file_edit", path="x", new="a" * 500_000)

    def test_remote_decide_is_none_without_gateway(self) -> None:
        import os
        from unittest.mock import patch

        with patch.dict(os.environ, {"MAHANAI_APPROVAL_URL": ""}):
            self.assertIsNone(approvals.remote_decide("shell", command="ls"))
        with patch.dict(os.environ, {"MAHANAI_APPROVAL_URL": "http://127.0.0.1:9"}):
            self.assertIsNone(approvals.remote_decide("shell", command="ls"))  # falls back to terminal


class GatewayApprovalApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.cfg = server.ServerConfig("openai", 0, None, None, None, None, None, None)
        cls.httpd = server._QuietHTTPServer(("127.0.0.1", 0), server._make_handler(cls.cfg))
        cls.port = cls.httpd.server_address[1]
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def _call(self, method, path, body=None, headers=None):
        req = urllib.request.Request(
            f"http://127.0.0.1:{self.port}{path}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Content-Type": "application/json", **(headers or {})},
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, json.loads(r.read()), dict(r.headers)
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read()), dict(e.headers)

    def test_full_flow_edit_approved_and_command_denied(self) -> None:
        st, body, hdrs = self._call("POST", "/api/approvals", {
            "kind": "file_edit", "path": "a.py", "old": "x = 1\n", "new": "x = 2\n"})
        self.assertEqual(200, st)
        self.assertNotIn("Access-Control-Allow-Origin", hdrs)
        eid = body["id"]
        _, shell, _ = self._call("POST", "/api/approvals", {"kind": "shell", "command": "rm -rf build"})
        _, listing, _ = self._call("GET", "/api/approvals")
        pending = {i["id"]: i for i in listing["pending"]}
        self.assertEqual(("chg", 1, 1), (pending[eid]["rows"][0]["t"], pending[eid]["added"], pending[eid]["removed"]))
        self.assertEqual("rm -rf build", pending[shell["id"]]["command"])

        self.assertEqual(200, self._call("POST", f"/api/approvals/{eid}/decision", {"decision": "approve"})[0])
        self.assertEqual(409, self._call("POST", f"/api/approvals/{eid}/decision", {"decision": "deny"})[0])
        self.assertEqual(400, self._call("POST", f"/api/approvals/{shell['id']}/decision", {"decision": "maybe"})[0])
        self._call("POST", f"/api/approvals/{shell['id']}/decision", {"decision": "deny", "note": "no"})
        self.assertEqual("approved", self._call("GET", f"/api/approvals/{eid}?wait=1")[1]["status"])
        self.assertEqual("denied", self._call("GET", f"/api/approvals/{shell['id']}")[1]["status"])

    def test_cross_origin_and_rebinding_requests_are_refused(self) -> None:
        st, _, _ = self._call("POST", "/api/approvals", {"kind": "shell", "command": "ls"},
                              headers={"Origin": "https://evil.example"})
        self.assertEqual(403, st)
        st, _, _ = self._call("GET", "/api/approvals", headers={"Host": "evil.example"})
        self.assertEqual(403, st)

    def test_demo_seed_and_ui_contains_approval_panel(self) -> None:
        st, body, _ = self._call("POST", "/api/approvals/demo", {})
        self.assertEqual((200, 2), (st, len(body["ids"])))
        html = server._webui_bytes().decode()
        self.assertIn("approvals-view", html)
        self.assertNotIn("innerHTML = it.", html)

    def test_gateway_key_protects_approvals(self) -> None:
        cfg = server.ServerConfig("openai", 0, "s3cret", None, None, None, None, None)
        httpd = server._QuietHTTPServer(("127.0.0.1", 0), server._make_handler(cfg))
        threading.Thread(target=httpd.serve_forever, daemon=True).start()
        try:
            url = f"http://127.0.0.1:{httpd.server_address[1]}/api/approvals"
            with self.assertRaises(urllib.error.HTTPError) as cm:
                urllib.request.urlopen(url, timeout=5)
            self.assertEqual(401, cm.exception.code)
            req = urllib.request.Request(url, headers={"Authorization": "Bearer s3cret"})
            self.assertEqual(200, urllib.request.urlopen(req, timeout=5).status)
        finally:
            httpd.shutdown()
            httpd.server_close()


if __name__ == "__main__":
    unittest.main()
