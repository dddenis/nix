"""Consumer-visible restart safety regressions; no live agents are touched."""

import unittest

from adapters import Unsupported, restart_options


SESSION_ID = "01234567-89ab-4cde-8fab-0123456789ab"


class OptionsTests(unittest.TestCase):
    def test_resume_drops_old_prompt_but_keeps_configuration(self):
        self.assertEqual(
            restart_options("codex", ["--dangerously-bypass-approvals-and-sandbox", "--no-daemon", "-m", "gpt-5", "-c", "model_reasoning_effort=high", "resume", SESSION_ID, "repeat this destructive prompt", "-p", "work", "--image", "secret.png"], "/work"),
            ["-m", "gpt-5", "-c", "model_reasoning_effort=high", "-p", "work"],
        )

    def test_unsafe_shapes_fail_closed(self):
        cases = [("codex", ["exec", "hi"]), ("codex", ["--remote", "ws://host"]), ("codex", ["fork", SESSION_ID]), ("claude", ["--fork-session"]), ("claude", ["--print", "hi"])]
        for kind, argv in cases:
            with self.subTest(kind=kind, argv=argv), self.assertRaises(Unsupported):
                restart_options(kind, argv, "/work")

    def test_credentials_are_not_copied_into_restart_recipes(self):
        for kind, argv in [("codex", ["-c", "mcp_servers.private.env.TOKEN=secret"]), ("claude", ["--settings", '{"env":{"TOKEN":"secret"}}']), ("claude", ["--mcp-config", '{"server":{"token":"secret"}}'])]:
            with self.subTest(kind=kind), self.assertRaises(Unsupported):
                restart_options(kind, argv, "/work")


if __name__ == "__main__":
    unittest.main()
