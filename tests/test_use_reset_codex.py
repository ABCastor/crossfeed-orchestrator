"""BR-QUOTA-003 for Codex: the operator picks a Codex limit reset by its handle, and it is consumed once.

Every request here is a fake opener; the checks are the requests themselves (no POST without --yes, the exact
URL and body), the outcome codes Codex answers with, and a stdout that never carries a credit or request id.
"""
import contextlib
import datetime as dt
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tests.test_fleetctl import fleetctl
from tests.test_native_usage import Response

native = fleetctl.native_usage
HEADERS = {"Authorization": "Bearer placeholder-token", "User-Agent": "CodexBar", "Accept": "application/json"}
REQUEST_ID = "consume-rate-limit-reset-fixed"


def inventory(count=2):
    now = dt.datetime.now(dt.timezone.utc)
    credits = [{"id": f"private-credit-{n}", "status": "available", "reset_type": "codex_rate_limits",
                "title": "Full reset", "expires_at": native._iso(now + dt.timedelta(days=6 + 10 * n))}
               for n in range(count)]
    return {"credits": credits, "available_count": count}


class FakeOpenAI:
    """A credit inventory that loses the consumed credit, and the consume POSTs it saw."""

    def __init__(self, code="reset", status=200):
        self.code, self.status = code, status
        self.reads, self.posts = 0, []

    def __call__(self, request, timeout=5):
        if request.get_method() == "POST":
            self.posts.append(request)
            return Response(json.dumps({"code": self.code, "credit": None, "windows_reset": 2 if self.code == "reset" else 0}),
                            self.status)
        self.reads += 1
        return Response(json.dumps(inventory(1 if self.posts and self.code == "reset" else 2)))


class UseCodexResetTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for patcher in (patch.object(native, "codex_auth_headers", return_value=dict(HEADERS)),
                        patch.object(native, "codex_reset_request_id", return_value=REQUEST_ID)):
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_command(self, fake, *extra, key="codex-weekly"):
        argv = ["fleetctl.py", "--state-dir", str(self.root), "--overlay", str(self.root / "no-overlay.json"),
                "use-reset", "codex", "--key", key, *extra]
        out, err = io.StringIO(), io.StringIO()
        with patch.object(native.urllib.request, "build_opener") as build:
            build.return_value.open = fake
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                    patch.object(fleetctl.sys, "argv", argv):
                code = fleetctl.main()
        return code, out.getvalue(), err.getvalue()

    # BR-QUOTA-003
    def test_without_yes_it_says_which_reset_and_sends_nothing(self):
        fake = FakeOpenAI()
        code, out, _ = self.run_command(fake, "--json")
        self.assertEqual(code, 0)
        self.assertEqual(fake.posts, [])
        outcome = json.loads(out)
        self.assertEqual((outcome["would_use"], outcome["sent"], outcome["left"]), (True, False, 2))

    # BR-QUOTA-003
    def test_yes_reads_again_then_consumes_exactly_the_soonest_credit_once(self):
        fake = FakeOpenAI()
        code, out, _ = self.run_command(fake, "--yes", "--json")
        self.assertEqual(code, 0, out)
        self.assertEqual(len(fake.posts), 1)
        post = fake.posts[0]
        self.assertEqual(post.full_url, "https://chatgpt.com/backend-api/wham/rate-limit-reset-credits/consume")
        self.assertEqual(json.loads(post.data), {"credit_id": "private-credit-0", "redeem_request_id": REQUEST_ID})
        self.assertEqual(post.get_header("Content-type"), "application/json")
        self.assertEqual(post.get_header("Authorization"), "Bearer placeholder-token")
        outcome = json.loads(out)
        self.assertEqual((outcome["ok"], outcome["sent"], outcome["left"]), (True, True, 1))
        self.assertNotIn("private-credit", out)
        self.assertNotIn(REQUEST_ID, out)

    # BR-QUOTA-003
    def test_codex_refusals_are_one_plain_failure(self):
        for answer, words in (("nothing_to_reset", "nothing to reset"), ("no_credit", "no longer available"),
                              ("already_redeemed", "already used")):
            fake = FakeOpenAI(code=answer)
            code, out, _ = self.run_command(fake, "--yes", "--json")
            self.assertEqual(code, 1)
            self.assertEqual(len(fake.posts), 1, "never a retry")
            self.assertIn(words, json.loads(out)["error"])

    # BR-QUOTA-003
    def test_an_unknown_key_or_no_sign_in_sends_nothing(self):
        fake = FakeOpenAI()
        code, out, _ = self.run_command(fake, "--yes", "--json", key="codex-session-9")
        self.assertEqual((code, fake.posts), (1, []))
        self.assertIn("no limit reset", json.loads(out)["error"])
        with patch.object(native, "codex_auth_headers", return_value=None):
            code, out, _ = self.run_command(fake, "--yes", "--json")
        self.assertEqual((code, fake.posts), (1, []))
