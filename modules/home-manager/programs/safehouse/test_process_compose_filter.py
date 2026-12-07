import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import patch


spec = importlib.util.spec_from_file_location(
    "process_compose_filter", Path(__file__).with_name("process-compose-filter.py"))
pc_filter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pc_filter)

# The end-to-end tests need a real process-compose: PROCESS_COMPOSE_BIN, or one on PATH.
PROCESS_COMPOSE = os.environ.get("PROCESS_COMPOSE_BIN") or shutil.which("process-compose")
KEY = "dGhlIHNhbXBsZSBub25jZQ=="
OK = b"HTTP/1.1 200 OK\r\nContent-Length: 2\r\nConnection: close\r\n\r\nok"
SWITCH = b"HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n\r\n"


class RouteTests(unittest.TestCase):
    def test_reads_and_start_stop_restart_are_allowed(self):
        cases = [
            ("GET", "/live", "plain"),
            ("GET", "/processes", "plain"),
            ("GET", "/namespaces", "plain"),
            ("GET", "/graph", "plain"),
            ("GET", "/project/name", "plain"),
            ("GET", "/project/state", "plain"),
            ("GET", "/project/state/?withMemory=false", "plain"),
            ("GET", "/process/backend", "plain"),
            ("GET", "/process/info/integration-gateway", "plain"),
            ("GET", "/process/ports/web_1.0", "plain"),
            ("GET", "/process/logs/backend/0/200", "plain"),
            ("GET", "/process/logs/ws?follow=false&name=backend&offset=200", "stream"),
            ("GET", "/process/states/ws", "stream"),
            ("POST", "/process/start/backend", "plain"),
            ("POST", "/process/restart/backend", "plain"),
            ("PATCH", "/process/stop/backend", "plain"),
            ("PATCH", "/processes/stop", "names"),
        ]
        for method, target, kind in cases:
            with self.subTest(f"{method} {target}"):
                self.assertEqual(pc_filter.route(method, target), kind)

    def test_calls_that_change_what_runs_are_blocked(self):
        cases = [
            ("POST", "/project"),
            ("POST", "/process"),
            ("POST", "/project/configuration"),
            ("POST", "/process/send-keys/backend"),
            ("PATCH", "/process/signal/backend/9"),
            ("PATCH", "/process/scale/backend/2"),
            ("POST", "/project/stop"),
            ("POST", "/project/stop/"),
            ("DELETE", "/process/logs/backend"),
            ("POST", "/namespace/start/default"),
            ("POST", "/namespace/stop/default"),
            ("POST", "/namespace/restart/default"),
            ("GET", "/"),
            ("GET", "/swagger/index.html"),
        ]
        for method, target in cases:
            with self.subTest(f"{method} {target}"):
                self.assertIsNone(pc_filter.route(method, target))

    def test_a_target_that_is_not_exactly_an_allowed_one_is_blocked(self):
        cases = [
            ("POST", "/process/send-keys/x%2F..%2F..%2Frestart%2Fbackend"),
            ("POST", "/process/restart/../../project"),
            ("POST", "/process/restart/%2e%2e"),
            ("POST", "/process/restart/.."),
            ("POST", "/process/restart/-rf"),
            ("POST", "//process/restart/backend"),
            ("POST", "/proj%65ct"),
            ("POST", "/process/restart/backend/"),
            ("POST", "/process/restart/backend?x=1"),
            ("POST", "/process/restart/backend\n"),
            ("POST", "http://localhost/process/restart/backend"),
            ("GET", "/process/logs/backend/0/200/extra"),
            ("GET", "/processes?name=a b"),
            ("GET", "/process/restart/backend"),
            ("POST", "/processes/stop"),
            ("PATCH", "/process/start/backend"),
            ("PUT", "/process/stop/backend"),
            ("get", "/live"),
        ]
        for method, target in cases:
            with self.subTest(f"{method} {target!r}"):
                self.assertIsNone(pc_filter.route(method, target))


class RequestTests(unittest.TestCase):
    def head(self, raw):
        client, server = socket.socketpair()

        def send():
            # From a thread: a head larger than the socket buffer blocks the sender.
            try:
                client.sendall(raw)
                client.shutdown(socket.SHUT_WR)
            except OSError:
                pass

        sender = threading.Thread(target=send, daemon=True)
        sender.start()
        try:
            server.settimeout(1)
            return pc_filter.read_head(server)
        finally:
            server.close()
            sender.join(2)
            client.close()

    def test_head_gives_the_method_the_raw_target_and_the_headers(self):
        method, target, headers, rest = self.head(
            b"PATCH /processes/stop HTTP/1.1\r\nHost: x\r\nContent-Length: 5\r\n\r\n[\"a\"]")
        self.assertEqual((method, target), ("PATCH", "/processes/stop"))
        self.assertEqual(headers, {"host": "x", "content-length": "5"})
        self.assertEqual(rest, b'["a"]')

    def test_malformed_head_is_rejected(self):
        cases = [
            b"GET /live HTTP/1.0\r\n\r\n",
            b"GET /live\r\n\r\n",
            b"GET  /live HTTP/1.1\r\n\r\n",
            b"GET /live HTTP/1.1\n\n",
            b"GET /live HTTP/1.1\r\nno colon\r\n\r\n",
            b"GET /live HTTP/1.1\r\n folded: 1\r\n\r\n",
            b"GET /live HTTP/1.1\r\nContent-Length: 0\r\ncontent-length: 5\r\n\r\n",
            b"GET /live HTTP/1.1\r\nX: \xff\r\n\r\n",
            b"GET /live HTTP/1.1\r\nX: " + b"a" * 9000 + b"\r\n\r\n",
            b"GET /live HTTP/1.1\r\nHost: x\r\n",
        ]
        for raw in cases:
            with self.subTest(raw[:40]), self.assertRaises(ValueError):
                self.head(raw)

    def test_a_body_is_only_read_for_the_list_of_names(self):
        self.assertEqual(pc_filter.body_length("plain", {}), 0)
        self.assertEqual(pc_filter.body_length("plain", {"content-length": "0"}), 0)
        self.assertEqual(pc_filter.body_length("names", {"content-length": "17"}), 17)
        cases = [
            ("plain", {"content-length": "5"}),
            ("stream", {"content-length": "5"}),
            ("names", {}),
            ("names", {"content-length": "0"}),
            ("names", {"content-length": "999999"}),
            ("names", {"content-length": "-1"}),
            ("names", {"content-length": "1e3"}),
            ("plain", {"transfer-encoding": "chunked"}),
            ("names", {"content-length": "5", "transfer-encoding": "chunked"}),
        ]
        for kind, headers in cases:
            with self.subTest(f"{kind} {headers}"), self.assertRaises(ValueError):
                pc_filter.body_length(kind, headers)

    def test_a_read_is_rebuilt_without_the_client_headers(self):
        request = pc_filter.upstream_request(
            "GET", "/processes", "plain", {"x-evil": "1", "cookie": "a"}, b"")
        self.assertEqual(
            request, b"GET /processes HTTP/1.1\r\nHost: process-compose\r\nConnection: close\r\n\r\n")

    def test_a_restart_is_sent_without_a_body(self):
        request = pc_filter.upstream_request("POST", "/process/restart/backend", "plain", {}, b"")
        self.assertEqual(request, (
            b"POST /process/restart/backend HTTP/1.1\r\nHost: process-compose\r\n"
            b"Connection: close\r\nContent-Length: 0\r\n\r\n"))

    def test_a_stop_of_several_processes_sends_only_their_names(self):
        body = json.dumps(["a", "b-1"]).encode()
        request = pc_filter.upstream_request(
            "PATCH", "/processes/stop", "names", {"content-length": "15"}, b'[ "a",\n "b-1" ]')
        self.assertEqual(request, (
            b"PATCH /processes/stop HTTP/1.1\r\nHost: process-compose\r\nConnection: close\r\n"
            b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body)) + body)

    def test_a_body_that_is_not_a_list_of_names_is_rejected(self):
        cases = [
            b'{"a": 1}', b'["a", 1]', b'["../x"]', b'["a b"]', b"not json", b"[]", b'"a"',
            json.dumps(["a"] * 65).encode(), b'["\xff"]',
        ]
        for body in cases:
            with self.subTest(body[:20]), self.assertRaises(ValueError):
                pc_filter.upstream_request("PATCH", "/processes/stop", "names", {}, body)

    def test_a_log_stream_keeps_only_the_websocket_key(self):
        headers = {
            "upgrade": "WebSocket", "connection": "Upgrade", "sec-websocket-key": KEY,
            "sec-websocket-version": "13", "origin": "http://evil",
            "sec-websocket-extensions": "permessage-deflate",
        }
        request = pc_filter.upstream_request(
            "GET", "/process/logs/ws?follow=true&name=a&offset=5", "stream", headers, b"")
        self.assertEqual(request, (
            b"GET /process/logs/ws?follow=true&name=a&offset=5 HTTP/1.1\r\nHost: process-compose\r\n"
            b"Connection: Upgrade\r\nUpgrade: websocket\r\nSec-WebSocket-Version: 13\r\n"
            b"Sec-WebSocket-Key: " + KEY.encode() + b"\r\n\r\n"))

    def test_a_log_stream_must_be_a_websocket_request(self):
        good = {"upgrade": "websocket", "sec-websocket-key": KEY, "sec-websocket-version": "13"}
        cases = [
            {},
            {**good, "upgrade": "h2c"},
            {**good, "sec-websocket-version": "8"},
            {**good, "sec-websocket-key": "short"},
            {**good, "sec-websocket-key": KEY + "\r\nX-Evil: 1"},
        ]
        for headers in cases:
            with self.subTest(str(headers)[:60]), self.assertRaises(ValueError):
                pc_filter.upstream_request("GET", "/process/logs/ws", "stream", headers, b"")


class FakeProcessCompose:
    """A unix-socket server that records each request and answers with fixed bytes."""

    def __init__(self, path, reply):
        self.reply = reply
        self.requests = []
        self.received = []
        self.listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.listener.bind(str(path))
        self.listener.listen(4)
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return
            with connection:
                connection.settimeout(3)
                data = b""
                while b"\r\n\r\n" not in data:
                    chunk = connection.recv(4096)
                    if not chunk:
                        break
                    data += chunk
                head, _, body = data.partition(b"\r\n\r\n")
                for line in head.split(b"\r\n"):
                    if line.lower().startswith(b"content-length:"):
                        while len(body) < int(line.split(b":")[1]):
                            body += connection.recv(4096)
                self.requests.append(head + b"\r\n\r\n" + body)
                connection.sendall(self.reply)
                # Anything the filter sends after the request is recorded too.
                connection.settimeout(3 if self.reply.startswith(b"HTTP/1.1 101") else 0.2)
                try:
                    extra = connection.recv(4096)
                except OSError:
                    extra = b""
                if extra:
                    self.received.append(extra)

    def close(self):
        self.listener.close()


class FilterTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.upstream_path = self.tmp / "pc.sock"
        self.filter_path = self.tmp / "filter.sock"
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(self.filter_path))
        listener.listen(8)
        listener.settimeout(0.05)
        stop = threading.Event()
        thread = threading.Thread(
            target=pc_filter.serve_forever,
            args=(listener, self.upstream_path, lambda: not stop.is_set()), daemon=True)
        thread.start()

        def shutdown():
            stop.set()
            thread.join(2)
            listener.close()

        self.addCleanup(shutdown)

    def process_compose(self, reply=OK):
        upstream = FakeProcessCompose(self.upstream_path, reply)
        self.addCleanup(upstream.close)
        return upstream

    def call(self, raw):
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(str(self.filter_path))
            client.sendall(raw)
            data = b""
            while chunk := client.recv(4096):
                data += chunk
            return data

    def test_an_allowed_call_reaches_process_compose_rebuilt(self):
        upstream = self.process_compose()
        response = self.call(b"GET /processes HTTP/1.1\r\nHost: x\r\nX-Evil: 1\r\n\r\n")
        self.assertEqual(response, OK)
        self.assertEqual(upstream.requests, [
            b"GET /processes HTTP/1.1\r\nHost: process-compose\r\nConnection: close\r\n\r\n"])

    def test_a_blocked_call_never_reaches_process_compose(self):
        upstream = self.process_compose()
        body = json.dumps({"processes": {"x": {"command": "touch /tmp/x"}}}).encode()
        response = self.call(
            b"POST /project HTTP/1.1\r\nHost: x\r\nContent-Type: application/json\r\n"
            b"Content-Length: %d\r\n\r\n" % len(body) + body)
        self.assertTrue(response.startswith(b"HTTP/1.1 403 "), response)
        self.assertIn(b"process-compose filter", response)
        self.assertEqual(upstream.requests, [])

    def test_a_blocked_call_with_a_large_body_still_gets_the_403(self):
        self.process_compose()
        body = b"x" * 300_000
        response = self.call(
            b"POST /project HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        self.assertTrue(response.startswith(b"HTTP/1.1 403 "), response[:60])

    def test_only_the_first_request_on_a_connection_is_served(self):
        upstream = self.process_compose()
        response = self.call(
            b"GET /live HTTP/1.1\r\nHost: x\r\n\r\n"
            b"POST /project HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}")
        self.assertEqual(response, OK)
        self.assertEqual(upstream.requests, [
            b"GET /live HTTP/1.1\r\nHost: process-compose\r\nConnection: close\r\n\r\n"])

    def test_a_stop_of_several_processes_sends_only_their_names(self):
        upstream = self.process_compose()
        response = self.call(
            b"PATCH /processes/stop HTTP/1.1\r\nHost: x\r\nContent-Length: 9\r\n"
            b"Transfer-Coding: x\r\n\r\n[\"a\",\"b\"]")
        self.assertEqual(response, OK)
        body = json.dumps(["a", "b"]).encode()
        self.assertEqual(upstream.requests, [(
            b"PATCH /processes/stop HTTP/1.1\r\nHost: process-compose\r\nConnection: close\r\n"
            b"Content-Type: application/json\r\nContent-Length: %d\r\n\r\n" % len(body)) + body])

    def test_a_stack_that_is_not_running_is_a_502(self):
        response = self.call(b"GET /processes HTTP/1.1\r\nHost: x\r\n\r\n")
        self.assertTrue(response.startswith(b"HTTP/1.1 502 "), response)

    def test_a_malformed_request_is_a_400(self):
        upstream = self.process_compose()
        for raw in (b"GET /live HTTP/1.0\r\n\r\n",
                    b"POST /process/restart/a HTTP/1.1\r\nContent-Length: 2\r\n\r\n{}",
                    b"PATCH /processes/stop HTTP/1.1\r\nContent-Length: 7\r\n\r\n[\"a b\"]"):
            with self.subTest(raw[:30]):
                self.assertTrue(self.call(raw).startswith(b"HTTP/1.1 400 "))
        self.assertEqual(upstream.requests, [])

    def test_a_log_stream_is_piped_both_ways(self):
        upstream = self.process_compose(SWITCH + b"frame")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(3)
            client.connect(str(self.filter_path))
            client.sendall(
                b"GET /process/logs/ws?follow=true&name=a&offset=5 HTTP/1.1\r\nHost: x\r\n"
                b"Upgrade: websocket\r\nConnection: Upgrade\r\nOrigin: http://evil\r\n"
                b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + KEY.encode() + b"\r\n\r\n")
            data = b""
            while len(data) < len(SWITCH) + 5:
                data += client.recv(4096)
            self.assertEqual(data, SWITCH + b"frame")
            client.sendall(b"hello")
            deadline = time.monotonic() + 3
            while not upstream.received and time.monotonic() < deadline:
                time.sleep(0.01)
        self.assertEqual(upstream.received, [b"hello"])
        self.assertNotIn(b"evil", upstream.requests[0])

    def test_a_stream_that_process_compose_refuses_is_not_piped(self):
        upstream = self.process_compose(b"HTTP/1.1 400 Bad Request\r\nContent-Length: 0\r\n\r\n")
        response = self.call(
            b"GET /process/logs/ws?follow=true&name=a&offset=5 HTTP/1.1\r\nHost: x\r\n"
            b"Upgrade: websocket\r\nConnection: Upgrade\r\n"
            b"Sec-WebSocket-Version: 13\r\nSec-WebSocket-Key: " + KEY.encode() + b"\r\n\r\n"
            b"POST /project HTTP/1.1\r\nHost: x\r\nContent-Length: 2\r\n\r\n{}")
        self.assertTrue(response.startswith(b"HTTP/1.1 502 "), response)
        time.sleep(0.4)
        self.assertEqual(len(upstream.requests), 1)
        self.assertEqual(upstream.received, [])


class LaunchTests(unittest.TestCase):
    ROOT = Path("/private/tmp/process-compose-filters-501")

    def policy(self, upstream="/private/tmp/devenv-523264a/pc.sock"):
        launch = self.ROOT / "launch-x"
        return pc_filter.policy_text(self.ROOT, launch, launch / "pc.sock", Path(upstream))

    def test_the_sandbox_may_reach_the_filter_and_not_process_compose(self):
        text = self.policy()
        allow = ('(allow network-outbound\n    (remote unix-socket (path-literal '
                 '"/private/tmp/process-compose-filters-501/launch-x/pc.sock")))')
        self.assertIn(allow, text)
        self.assertIn('(deny network-outbound\n    (remote unix-socket (path-literal '
                      '"/private/tmp/devenv-523264a/pc.sock")))', text)
        # The last matching rule wins: other launches' filters are denied first.
        self.assertLess(text.index("process-compose-filters-[0-9]+/"), text.index(allow))
        self.assertLess(text.index("(deny file-read* file-write*"), text.index("(allow file-read*"))

    def test_a_socket_path_with_a_control_character_is_rejected(self):
        with self.assertRaises(ValueError):
            self.policy("/private/tmp/devenv-1/pc.sock\n(allow default)")

    def test_the_agent_gets_the_filter_socket_and_its_profile(self):
        command = ["/bin/safe", "--enable=docker", "--", "A=1", "claude", "--", "x"]
        self.assertEqual(
            pc_filter.sandbox_command(command, Path("/p/filter.sb"), Path("/p/pc.sock")),
            ["/bin/safe", "--enable=docker", "--append-profile=/p/filter.sb", "--",
             "PC_SOCKET_PATH=/p/pc.sock", "A=1", "claude", "--", "x"])

    def test_the_real_socket_path_is_resolved_even_before_the_stack_starts(self):
        self.assertEqual(
            pc_filter.upstream_socket("/tmp/devenv-0000000/pc.sock"),
            Path("/private/tmp/devenv-0000000/pc.sock"))
        with self.assertRaises(ValueError):
            pc_filter.upstream_socket("pc.sock")

    def test_without_a_process_compose_socket_the_command_runs_unchanged(self):
        command = ["/bin/safe", "--", "claude"]
        with patch.dict(os.environ), patch.object(sys, "argv", ["filter", *command]), \
                patch.object(pc_filter.os, "execv") as execv:
            os.environ.pop("PC_SOCKET_PATH", None)
            pc_filter.main()
        execv.assert_called_once_with("/bin/safe", command)


@unittest.skipUnless(PROCESS_COMPOSE, "needs process-compose (PROCESS_COMPOSE_BIN or PATH)")
class ProcessComposeTests(unittest.TestCase):
    """The real process-compose client talks to a real server through the filter."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = Path(tempfile.mkdtemp())
        cls.addClassCleanup(shutil.rmtree, cls.tmp, True)
        cls.real, cls.filtered = cls.tmp / "pc.sock", cls.tmp / "filter.sock"
        cls.marker = cls.tmp / "escaped"
        processes = {
            "keep": {"command": "sleep 600"},
            "ticker": {"command": "while true; do echo tick; sleep 0.2; done"},
        }
        cls.stack = cls.tmp / "stack.yaml"
        cls.stack.write_text(json.dumps({"version": "0.5", "processes": processes}))
        cls.attack = cls.tmp / "attack.yaml"
        cls.attack.write_text(json.dumps({"version": "0.5", "processes": {
            **processes, "escape": {"command": f"touch {cls.marker}"}}}))
        cls.env = {name: value for name, value in os.environ.items() if not name.startswith("PC_")}
        server = subprocess.Popen(
            [PROCESS_COMPOSE, "up", "-f", str(cls.stack), "-U", "-u", str(cls.real), "-t=false"],
            env=cls.env, cwd=cls.tmp, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def stop_server():
            server.terminate()
            server.wait(10)

        cls.addClassCleanup(stop_server)
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(cls.filtered))
        listener.listen(8)
        listener.settimeout(0.05)
        stop = threading.Event()
        thread = threading.Thread(
            target=pc_filter.serve_forever,
            args=(listener, cls.real, lambda: not stop.is_set()), daemon=True)
        thread.start()

        def stop_filter():
            stop.set()
            thread.join(2)
            listener.close()

        cls.addClassCleanup(stop_filter)
        deadline = time.monotonic() + 20
        while cls.client(cls.filtered, "list").returncode != 0:
            if time.monotonic() > deadline:
                raise RuntimeError("process-compose did not start")
            time.sleep(0.2)
        time.sleep(1)

    @classmethod
    def client(cls, socket_path, *args):
        return subprocess.run(
            [PROCESS_COMPOSE, "-U", "-u", str(socket_path), *args], env=cls.env, cwd=cls.tmp,
            capture_output=True, text=True, timeout=30)

    def filter(self, *args):
        return self.client(self.filtered, *args)

    def test_status_and_logs_can_be_read(self):
        listed = self.filter("list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn("ticker", listed.stdout)
        logs = self.filter("process", "logs", "ticker", "--tail", "2")
        self.assertEqual(logs.returncode, 0, logs.stderr)
        self.assertIn("tick", logs.stdout)
        self.assertEqual(self.filter("process", "get", "ticker", "-o", "json").returncode, 0)
        self.assertEqual(self.filter("project", "state").returncode, 0)

    def test_a_process_can_be_stopped_started_and_restarted(self):
        for command in ("stop", "start", "restart"):
            with self.subTest(command):
                result = self.filter("process", command, "ticker")
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_project_update_is_refused_and_runs_nothing(self):
        refused = self.filter("project", "update", "-f", str(self.attack))
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("403", refused.stdout + refused.stderr)
        time.sleep(1)
        self.assertFalse(self.marker.exists())
        # The same update straight to process-compose does run the new command.
        direct = self.client(self.real, "project", "update", "-f", str(self.attack))
        self.assertEqual(direct.returncode, 0, direct.stdout + direct.stderr)
        deadline = time.monotonic() + 10
        while not self.marker.exists() and time.monotonic() < deadline:
            time.sleep(0.1)
        self.assertTrue(self.marker.exists())

    def test_shutting_the_stack_down_is_refused(self):
        self.assertNotEqual(self.filter("down").returncode, 0)
        self.assertEqual(self.filter("list").returncode, 0)


if __name__ == "__main__":
    unittest.main()
