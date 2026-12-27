"""The sticky pull request comment is updated only when we wrote it. The marker is public: anybody can put it into a
comment of their own, and a result written into that one could be changed by its author afterwards."""
from __future__ import annotations

import contextlib
import io
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from x402conf import cli

BOT, STRANGER, OWNER = ({"login": "github-actions[bot]", "type": "Bot"}, {"login": "stranger", "type": "User"},
                        {"login": "owner", "type": "User"})


class Ours(unittest.TestCase):
    def post(self, there: list[dict[str, Any]], me: dict[str, Any]) -> list[dict[str, Any]]:
        """The comments after one run, by a job's own token (a bot, which may not ask who it is) or a person's."""
        class Host(BaseHTTPRequestHandler):
            def log_message(self, *_: Any) -> None:
                pass

            def say(self, status: int, body: Any) -> None:
                raw = json.dumps(body).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self) -> None:  # noqa: N802
                if self.path == "/user":
                    return self.say(403, {}) if me["type"] == "Bot" else self.say(200, me)
                self.say(200, there)

            def write(self) -> None:
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["body"]
                if self.command == "POST":
                    there.append({"id": len(there) + 1, "body": body, "user": me})
                else:
                    there[int(self.path.rsplit("/", 1)[-1]) - 1]["body"] = body
                self.say(200, {})

            do_POST = do_PATCH = write  # noqa: N815

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Host)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            with tempfile.TemporaryDirectory() as d, contextlib.redirect_stdout(io.StringIO()):
                event, md = os.path.join(d, "event.json"), os.path.join(d, "c.md")
                with open(event, "w", encoding="utf-8") as f:
                    json.dump({"pull_request": {"number": 7}}, f)
                with open(md, "w", encoding="utf-8") as f:
                    f.write("the result")
                self.assertEqual(cli.pr_comment(md, {
                    "GITHUB_EVENT_PATH": event, "GITHUB_TOKEN": "t", "GITHUB_REPOSITORY": "o/r",
                    "GITHUB_API_URL": f"http://127.0.0.1:{srv.server_address[1]}"}), 0)
        finally:
            srv.shutdown()
            srv.server_close()
        return there

    def test_a_marker_in_somebody_elses_comment_is_left_alone(self) -> None:
        for me in (BOT, OWNER):
            for author in (STRANGER, None):   # None: the account is gone
                planted = f"{cli.COMMENT_MARKER} mine"
                got = self.post([{"id": 1, "body": planted, "user": author}], me)
                self.assertEqual((len(got), got[0]["body"], got[1]["user"]), (2, planted, me))
                self.assertIn("the result", got[1]["body"])
                again = self.post(got, me)
                self.assertEqual((len(again), again[0]["body"]), (2, planted), "and the next run updates its own")

    def test_our_own_is_updated_in_place(self) -> None:
        for me in (BOT, OWNER):
            got = self.post([{"id": 1, "body": f"{cli.COMMENT_MARKER} old", "user": me}], me)
            self.assertEqual(len(got), 1)
            self.assertIn("the result", got[0]["body"])


if __name__ == "__main__":
    unittest.main()
