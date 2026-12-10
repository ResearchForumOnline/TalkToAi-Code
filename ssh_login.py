"""Interactive SSH login and authenticated channels scoped to this app process."""
from dataclasses import dataclass
import re
import threading
import time
from urllib.parse import urlsplit


_sessions = {}
_lock = threading.Lock()


class HostApprovalRequired(Exception):
    def __init__(self, host, fingerprint):
        super().__init__("Verify the server fingerprint before signing in.")
        self.host = host
        self.fingerprint = fingerprint


@dataclass
class Login:
    client: object
    endpoint: tuple

    def close(self):
        self.client.close()


def sign_in(profile, password, fingerprint="", known_hosts=None):
    """Verify the server before sending the password, even after an approval."""
    import paramiko
    from ssh_tools import SSHSession

    if profile.username and profile.port:
        host, username, port = profile.alias, profile.username, profile.port
    else:
        resolved = SSHSession(profile).resolve()
        host, username, port = resolved["hostname"], resolved["user"], int(resolved["port"])

    class VerifyHost(paramiko.MissingHostKeyPolicy):
        def missing_host_key(self, client, hostname, key):
            if not fingerprint:
                raise HostApprovalRequired(hostname, key.fingerprint)
            if key.fingerprint != fingerprint:
                raise ValueError("The server fingerprint changed during sign-in.")

    client = paramiko.SSHClient()
    try:
        client.load_system_host_keys(known_hosts)
        client.set_missing_host_key_policy(VerifyHost())
        client.connect(host, port=port, username=username, password=password, allow_agent=False,
                       look_for_keys=False, timeout=12, banner_timeout=12, auth_timeout=20,
                       channel_timeout=12)
        if not client.get_transport().is_authenticated():
            raise ConnectionError("The server requires another authentication step. Use Open terminal.")
        return Login(client, (host, username, port))
    except BaseException:
        client.close()
        raise


def remember_client(profile, login):
    with _lock:
        previous = _sessions.get(profile.connection_id)
        _sessions[profile.connection_id] = login
    if previous:
        previous.close()


def active_client(profile):
    with _lock:
        login = _sessions.get(profile.connection_id)
    if login:
        transport = login.client.get_transport()
        if transport is None or not transport.is_authenticated() or not transport.is_active():
            raise ConnectionError("This SSH session ended. Sign in to the server again.")
    return login


def disconnect(connection_id=None):
    with _lock:
        if connection_id is None:
            clients = list(_sessions.values())
            _sessions.clear()
        else:
            login = _sessions.pop(connection_id, None)
            clients = [login] if login else []
    for login in clients:
        login.close()


def run_channel(login, command, cancel=None, timeout=180):
    transport = login.client.get_transport()
    if not transport or not transport.is_active():
        raise ConnectionError("The SSH connection closed. Sign in again.")
    deadline = time.monotonic() + timeout
    output = bytearray()
    with transport.open_session(timeout=min(timeout, 12)) as channel:
        channel.settimeout(min(timeout, 12))
        channel.set_combine_stderr(True)
        channel.exec_command(command)
        channel.shutdown_write()
        while True:
            if cancel is not None and cancel.is_set():
                raise InterruptedError("Stopped waiting for the remote command.")
            if time.monotonic() >= deadline:
                raise TimeoutError("The remote command timed out.")
            if channel.recv_ready():
                output.extend(channel.recv(32768))
                del output[:-20000]
            elif channel.exit_status_ready() and (channel.eof_received or channel.closed):
                return channel.recv_exit_status(), output.decode("utf-8", errors="replace")
            else:
                time.sleep(.025)


_REQUEST = re.compile(
    r"^(?:(?:please|sir|can you|could you)\s+)*(?:"
    r"(?:open|launch|start)\s+(?:an?\s+|my\s+|the\s+)?(?:ssh\b|(?:powershell|command prompt|command line|terminal)\b.*\b(?:ssh|server|vps)\b)"
    r"|(?:connect|log\s*in|sign\s*in)\s+(?:(?:to|into|on)\s+)?(?:(?:my|our|a|an|the|new|remote|ssh)\s+)*(?:server|vps|ssh)\b"
    r"|ssh(?:\s|://|$))", re.I)
_SECRET = re.compile(r"\b(?:pass(?:word|phrase)?|pwd)(?:\s*[:=]\s*|\s+)(?:is\s+)?\S|ssh://[^/\s@]+:[^/\s@]+@", re.I)


def safe_draft(text):
    return "Connect to my server" if _REQUEST.search(text.strip()) and _SECRET.search(text) else text


def login_request(text):
    body = text.strip()
    if not _REQUEST.search(body):
        return None
    if _SECRET.search(body):
        return {"secret_omitted": True}
    follow = re.search(r"\s+(?:and(?:\s+then)?|then|to)\s+((?:inspect|fix|edit|build|deploy|run|check)\b.+)", body, re.I | re.S)
    request = {"terminal": "powershell" if re.search(r"\bpowershell\b", body, re.I)
               else "cmd" if re.search(r"\b(?:command prompt|command line|cmd)\b", body, re.I) else "system"}
    if follow:
        request["followup"] = follow[1].strip()
        body = body[:follow.start()]
    match = re.search(r"\bssh://[^\s]+", body, re.I)
    if match:
        try:
            url = urlsplit(match.group(0))
            if url.hostname and url.password is None:
                request.update(host=url.hostname, username=url.username or "", port=url.port)
        except ValueError:
            pass
        return request
    address = re.search(r"(?<![\w.])([\w.\\-]+)@(\[[0-9a-fA-F:]+\]|[A-Za-z0-9_.-]+)(?::(\d+))?", body)
    if address:
        request.update(username=address[1], host=address[2].strip("[]"), port=address[3])
    else:
        host = re.search(r"(?:\b(?:ip|host(?:name)?|server|vps)\s*(?:is|at|=|:)\s*|\bat\s+|\bssh\s+(?:-p\s+\d+\s+)?)([\w.:-]+)", body, re.I)
        if host and host[1].lower() not in ("window", "terminal", "server", "connection", "to"):
            request["host"] = host[1].rstrip(".")
        user = re.search(r"\b(?:as|user(?:name)?)\s*[:=]?\s+([\w.\\-]+)", body, re.I)
        if user:
            request["username"] = user[1]
    port = re.search(r"(?:\bport\s*[:=]?\s*|(?<!\w)-p\s+)(\d+)\b", body, re.I)
    if port:
        request["port"] = port[1]
    return request
