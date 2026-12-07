"""Run Safehouse with a process-compose filter bound to one agent launch."""

import json
import os
from pathlib import Path
import re
import select
import signal
import socket
import stat
import sys
import tempfile
import threading


MAX_HEAD_BYTES = 8192
MAX_BODY_BYTES = 16384
MAX_DRAIN_BYTES = 1 << 20
MAX_NAMES = 64
MAX_CONNECTIONS = 32
IO_TIMEOUT = 5
DRAIN_TIMEOUT = 1
POLL_INTERVAL = 0.1
NAME = r"[A-Za-z0-9][A-Za-z0-9_.-]*"
QUERY = r"(?:[?][A-Za-z0-9_.=&-]*)?"
# The whole API an agent gets: reads, and start, stop and restart of a process
# the project defines. Every other call can change what runs outside Safehouse
# (update project, update process, send keys, reload) or stops the stack.
# Targets are matched raw and whole: process-compose routes on the raw path too.
ROUTES = (
    ("GET", "plain", re.compile(
        rf"/(?:live|processes|namespaces|graph|project/name|project/state/?"
        rf"|process/(?:info/|ports/)?{NAME}|process/logs/{NAME}/[0-9]+/[0-9]+){QUERY}")),
    ("GET", "stream", re.compile(rf"/process/(?:logs|states)/ws{QUERY}")),
    ("POST", "plain", re.compile(rf"/process/(?:start|restart)/{NAME}")),
    ("PATCH", "plain", re.compile(rf"/process/stop/{NAME}")),
    ("PATCH", "names", re.compile(r"/processes/stop")),
)
REASONS = {400: "Bad Request", 403: "Forbidden", 502: "Bad Gateway", 503: "Service Unavailable"}
BLOCKED = ("blocked by the process-compose filter: agents may read status and logs, "
           "and start, stop or restart a process")


def route(method, target):
    for allowed_method, kind, pattern in ROUTES:
        if method == allowed_method and pattern.fullmatch(target):
            return kind
    return None


def read_block(connection):
    data = bytearray()
    while b"\r\n\r\n" not in data:
        if len(data) > MAX_HEAD_BYTES:
            raise ValueError("header block too large")
        chunk = connection.recv(4096)
        if not chunk:
            raise ValueError("incomplete header block")
        data.extend(chunk)
    head, rest = bytes(data).split(b"\r\n\r\n", 1)
    if len(head) > MAX_HEAD_BYTES:
        raise ValueError("header block too large")
    return head, rest


def read_head(connection):
    head, rest = read_block(connection)
    request_line, *lines = head.decode("ascii").split("\r\n")
    parts = request_line.split(" ")
    if len(parts) != 3 or parts[2] != "HTTP/1.1":
        raise ValueError("expected an HTTP/1.1 request")
    headers = {}
    for line in lines:
        name, separator, value = line.partition(":")
        if not separator or not re.fullmatch(r"[A-Za-z0-9-]+", name) or name.lower() in headers:
            raise ValueError("invalid or repeated header")
        headers[name.lower()] = value.strip()
    return parts[0], parts[1], headers, rest


def body_length(kind, headers):
    if "transfer-encoding" in headers:
        raise ValueError("chunked requests are not supported")
    length = headers.get("content-length", "0")
    if not re.fullmatch(r"[0-9]{1,6}", length):
        raise ValueError("invalid content length")
    length = int(length)
    if kind != "names":
        if length:
            raise ValueError("this call takes no body")
        return 0
    if not 0 < length <= MAX_BODY_BYTES:
        raise ValueError("expected a short list of process names")
    return length


def read_body(connection, rest, length):
    body = bytearray(rest[:length])
    while len(body) < length:
        chunk = connection.recv(length - len(body))
        if not chunk:
            raise ValueError("incomplete request body")
        body.extend(chunk)
    return bytes(body)


def upstream_request(method, target, kind, headers, body):
    # Build a new request: never forward a client header or a client-encoded body.
    lines = [f"{method} {target} HTTP/1.1", "Host: process-compose"]
    payload = b""
    if kind == "stream":
        key = headers.get("sec-websocket-key", "")
        if (
            headers.get("upgrade", "").lower() != "websocket"
            or headers.get("sec-websocket-version") != "13"
            or not re.fullmatch(r"[A-Za-z0-9+/]{22}==", key)
        ):
            raise ValueError("expected a WebSocket request")
        lines += [
            "Connection: Upgrade", "Upgrade: websocket", "Sec-WebSocket-Version: 13",
            f"Sec-WebSocket-Key: {key}",
        ]
    else:
        lines.append("Connection: close")
        if kind == "names":
            names = json.loads(body)
            if (
                not isinstance(names, list)
                or not 0 < len(names) <= MAX_NAMES
                or not all(isinstance(name, str) and re.fullmatch(NAME, name) for name in names)
            ):
                raise ValueError("expected a list of process names")
            payload = json.dumps(names).encode()
            lines += ["Content-Type: application/json", f"Content-Length: {len(payload)}"]
        elif method != "GET":
            lines.append("Content-Length: 0")
    return ("\r\n".join(lines) + "\r\n\r\n").encode("ascii") + payload


def respond(connection, status, message):
    body = message.encode()
    try:
        connection.sendall((
            f"HTTP/1.1 {status} {REASONS[status]}\r\nContent-Type: text/plain; charset=utf-8\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body)
        # A client that is still sending its body must be able to read the answer.
        connection.shutdown(socket.SHUT_WR)
        connection.settimeout(DRAIN_TIMEOUT)
        drained = 0
        while drained < MAX_DRAIN_BYTES:
            chunk = connection.recv(65536)
            if not chunk:
                break
            drained += len(chunk)
    except OSError:
        pass


def pipe(first, second):
    peers = {first: second, second: first}
    while True:
        for source in select.select(list(peers), [], [])[0]:
            chunk = source.recv(65536)
            if not chunk:
                return
            peers[source].sendall(chunk)


def handle(connection, upstream_path):
    with connection:
        try:
            connection.settimeout(IO_TIMEOUT)
            method, target, headers, rest = read_head(connection)
            kind = route(method, target)
            if kind is None:
                return respond(connection, 403, BLOCKED)
            body = read_body(connection, rest, body_length(kind, headers))
            request = upstream_request(method, target, kind, headers, body)
        except (OSError, ValueError, RecursionError):
            return respond(connection, 400, "the process-compose filter did not understand this request")
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as upstream:
            try:
                upstream.settimeout(IO_TIMEOUT)
                upstream.connect(str(upstream_path))
                upstream.sendall(request)
                if kind == "stream":
                    # Without the switch process-compose still speaks HTTP on this
                    # connection: piping would hand the agent the whole API.
                    head, early = read_block(upstream)
                    if not head.startswith(b"HTTP/1.1 101 "):
                        raise ValueError("process-compose refused the stream")
            except (OSError, ValueError):
                return respond(connection, 502, "process-compose is not running, or refused the call")
            try:
                connection.settimeout(None)
                upstream.settimeout(None)
                if kind == "stream":
                    connection.sendall(head + b"\r\n\r\n" + early)
                    if rest:
                        upstream.sendall(rest)
                    pipe(connection, upstream)
                else:
                    # One request was sent with Connection: close; the reply ends at EOF.
                    while chunk := upstream.recv(65536):
                        connection.sendall(chunk)
            except OSError:
                pass


def serve_forever(listener, upstream_path, alive):
    slots = threading.BoundedSemaphore(MAX_CONNECTIONS)

    def serve(connection):
        try:
            handle(connection, upstream_path)
        finally:
            slots.release()

    while alive():
        try:
            connection, _ = listener.accept()
        except socket.timeout:
            continue
        if not slots.acquire(blocking=False):
            with connection:
                respond(connection, 503, "too many open process-compose calls")
            continue
        threading.Thread(target=serve, args=(connection,), daemon=True).start()


def policy_text(filter_root, launch_dir, filter_socket, upstream_socket):
    def quoted(path):
        text = str(path)
        if any(ord(character) < 32 or ord(character) == 127 for character in text):
            raise ValueError("control characters are not allowed in socket paths")
        return json.dumps(text, ensure_ascii=False)

    return f""";; Only this launch's filter may be contacted; its files stay immutable.
(deny file-read* file-write* (subpath {quoted(filter_root)}))
(allow file-read* (literal {quoted(filter_root)}) (subpath {quoted(launch_dir)}))
(deny network-outbound
    (remote unix-socket (path-regex #"^(/private)?/tmp/process-compose-filters-[0-9]+/")))
(allow network-outbound
    (remote unix-socket (path-literal {quoted(filter_socket)})))
;; Keep the full process-compose API blocked even with broader user profiles.
(deny network-outbound
    (remote unix-socket (path-literal {quoted(upstream_socket)})))
"""


def sandbox_command(command, profile, filter_socket):
    if "--" not in command:
        raise ValueError("expected the Safehouse command")
    separator = command.index("--")
    return [
        *command[:separator],
        f"--append-profile={profile}",
        "--",
        f"PC_SOCKET_PATH={filter_socket}",
        *command[separator + 1:],
    ]


def upstream_socket(socket_path):
    path = Path(socket_path)
    if not path.is_absolute():
        raise ValueError("PC_SOCKET_PATH must be an absolute path")
    # The stack may start after the agent: the socket need not exist yet.
    return path.resolve()


def run_filter(command, upstream_path):
    # Keep Unix socket paths below macOS's 104-byte limit. This parent is shared
    # across launches so every filter policy protects every filter's files.
    filter_root = Path("/private/tmp") / f"process-compose-filters-{os.getuid()}"
    filter_root.mkdir(mode=0o700, exist_ok=True)
    root_info = filter_root.lstat()
    if (
        not stat.S_ISDIR(root_info.st_mode)
        or root_info.st_uid != os.getuid()
        or stat.S_IMODE(root_info.st_mode) != 0o700
    ):
        raise ValueError("filter directory must be a private directory owned by this user")

    with tempfile.TemporaryDirectory(prefix="launch-", dir=filter_root) as directory:
        launch_dir = Path(directory)
        filter_socket = launch_dir / "pc.sock"
        profile = launch_dir / "filter.sb"
        profile.write_text(
            policy_text(filter_root, launch_dir, filter_socket, upstream_path),
            encoding="utf-8",
        )
        command = sandbox_command(command, profile, filter_socket)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as listener:
            listener.bind(str(filter_socket))
            os.chmod(filter_socket, 0o600)
            listener.listen(16)
            listener.settimeout(POLL_INTERVAL)
            owner_pid = os.getpid()
            ready_read, ready_write = os.pipe()
            filter_pid = os.fork()
            if filter_pid:
                os.close(ready_write)
                listener.close()
                try:
                    if not select.select([ready_read], [], [], 2)[0]:
                        raise ValueError("process-compose filter did not start")
                    if os.read(ready_read, 1) != b"1":
                        raise ValueError("process-compose filter failed to start")
                    os.close(ready_read)
                    # Keep Safehouse's PID, process group and terminal handling:
                    # no supervisor stays between the terminal and the agent.
                    os.execv(command[0], command)
                finally:
                    # Successful exec never reaches here. The helper owns normal
                    # cleanup after the agent's process exits.
                    try:
                        os.kill(filter_pid, signal.SIGTERM)
                    except ProcessLookupError:
                        pass
                    os.waitpid(filter_pid, 0)

            os.close(ready_read)
            os.setsid()
            # The helper must neither receive terminal Ctrl-C nor keep the pane's
            # terminal open. It exits when its original launcher parent exits.
            with open(os.devnull, "r+b", buffering=0) as devnull:
                for descriptor in (0, 1, 2):
                    os.dup2(devnull.fileno(), descriptor)
            stopping = False

            def stop(_signum, _frame):
                nonlocal stopping
                stopping = True

            for signum in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
                signal.signal(signum, stop)
            os.write(ready_write, b"1")
            os.close(ready_write)
            serve_forever(
                listener, upstream_path, lambda: not stopping and os.getppid() == owner_pid)
            return 0


def main():
    command = sys.argv[1:]
    if not command:
        raise ValueError("expected the Safehouse command")
    socket_path = os.environ.get("PC_SOCKET_PATH", "")
    if not socket_path:
        # devenv sets it only where a project runs its processes under process-compose.
        return os.execv(command[0], command)
    return run_filter(command, upstream_socket(socket_path))


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError) as error:
        print(f"process-compose-filter: {error}", file=sys.stderr)
        sys.exit(1)
