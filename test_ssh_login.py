import os
from pathlib import Path
import secrets
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

import paramiko
import ssh_login
from ssh_tools import SSHProfile, SSHSession, load_profiles, save_profiles


class LocalServer(paramiko.ServerInterface):
    """Loopback-only fixture with a single echo command and ephemeral credentials."""
    def __init__(self):
        self.password = secrets.token_urlsafe(24)
        self.auth_count = 0
        self.key = paramiko.RSAKey.generate(2048)
        self.stop = threading.Event()
        self.commands = []
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen()
        self.listener.settimeout(.15)
        self.port = self.listener.getsockname()[1]
        self.connections = []
        self.worker = threading.Thread(target=self.serve, daemon=True)
        self.worker.start()

    def serve(self):
        while not self.stop.is_set():
            try:
                sock, _ = self.listener.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            transport = paramiko.Transport(sock)
            self.connections.append(transport)
            transport.add_server_key(self.key)
            channels = []
            try:
                transport.start_server(server=self)
                while not self.stop.is_set() and transport.is_active():
                    channel = transport.accept(.1)
                    if channel is not None:
                        channels.append(channel)
            except (EOFError, OSError, paramiko.SSHException):
                pass

    def close(self):
        self.stop.set()
        self.listener.close()
        for transport in self.connections:
            transport.close()
        self.worker.join(4)

    def get_allowed_auths(self, username):
        return "password"

    def check_auth_password(self, username, password):
        self.auth_count += 1
        return paramiko.AUTH_SUCCESSFUL if username == "qa" and password == self.password else paramiko.AUTH_FAILED

    def check_channel_request(self, kind, chanid):
        return paramiko.OPEN_SUCCEEDED if kind == "session" else paramiko.OPEN_FAILED_ADMINISTRATIVELY_PROHIBITED

    def check_channel_exec_request(self, channel, command):
        commands = {
            b"echo TALKTOAI_SSH_OK": b"TALKTOAI_SSH_OK\n",
            b"echo SSH_SESSION_REUSED": b"SSH_SESSION_REUSED\n",
            b"printf 'TALKTOAI_REMOTE_OK\\n'; printf 'HOST='; hostname; printf '\\nPWD='; pwd":
                b"TALKTOAI_REMOTE_OK\nHOST=loopback\nPWD=/qa\n",
        }
        if command not in commands:
            return False
        self.commands.append(command.decode())
        def answer():
            channel.sendall(commands[command])
            channel.send_exit_status(0)
            channel.shutdown_write()
        threading.Timer(.03, answer).start()
        return True


class SSHLoginTests(unittest.TestCase):
    def test_login_reuses_one_authenticated_connection_and_checks_the_host_before_the_password(self):
        server = LocalServer()
        self.addCleanup(server.close)
        profile = SSHProfile("Test server", "127.0.0.1", username="qa", port=server.port)
        self.addCleanup(ssh_login.disconnect, profile.connection_id)
        with tempfile.TemporaryDirectory() as root:
            known = Path(root, "known_hosts")
            known.touch()
            with self.assertRaises(ssh_login.HostApprovalRequired) as prompt:
                ssh_login.sign_in(profile, server.password, known_hosts=str(known))
            self.assertEqual(prompt.exception.fingerprint, server.key.fingerprint)
            with self.assertRaisesRegex(ValueError, "changed"):
                ssh_login.sign_in(profile, server.password, "SHA256:wrong", str(known))
            self.assertEqual(server.auth_count, 0)
            with self.assertRaises(paramiko.AuthenticationException):
                ssh_login.sign_in(profile, "wrong", server.key.fingerprint, str(known))
            known.write_text(f"[127.0.0.1]:{server.port} {server.key.get_name()} {server.key.get_base64()}\n")
            login = ssh_login.sign_in(profile, server.password, known_hosts=str(known))
            ssh_login.remember_client(profile, login)
            saved = Path(root, "connections.json")
            save_profiles(saved, [profile])
            self.assertNotIn(server.password, saved.read_text())
            restored, = load_profiles(saved)
            self.assertIn(f"qa@127.0.0.1:{server.port}", SSHSession(restored).test())
            self.assertEqual(SSHSession(restored).run("echo SSH_SESSION_REUSED").strip(), "Exit 0\nSSH_SESSION_REUSED")
            self.assertEqual(server.auth_count, 2)
            self.assertEqual(len(server.commands), 2)
            ssh_login.disconnect(restored.connection_id)
            self.assertIsNone(ssh_login.active_client(restored))

    def test_chat_addresses_and_untrusted_arguments(self):
        for text in ("ssh -p 2222 qa@127.0.0.1", "Connect to my server at 127.0.0.1 on port 2222 as qa"):
            parsed = ssh_login.login_request(text)
            self.assertEqual((parsed["host"], parsed["username"], str(parsed["port"])), ("127.0.0.1", "qa", "2222"))
        self.assertEqual(ssh_login.login_request("ssh://qa@[::1]:2222")["host"], "::1")
        self.assertEqual(ssh_login.login_request("Open PowerShell and log in to my server")["terminal"], "powershell")
        self.assertEqual(ssh_login.login_request("Connect to my server and inspect the app")["followup"], "inspect the app")
        self.assertIsNone(ssh_login.login_request("Explain how SSH authentication works"))
        for text in ("ssh://qa:private@localhost", "Connect to my server password=private"):
            self.assertEqual(ssh_login.safe_draft(text), "Connect to my server")
            self.assertEqual(ssh_login.login_request(text), {"secret_omitted": True})
        for host,user,port in (("-oProxyCommand", "qa", 22), ("localhost", "x&whoami", 22), ("localhost","qa",65536)):
            with self.assertRaises(ValueError):
                SSHProfile("", host, username=user, port=port)

    def test_native_terminal_receives_the_selected_endpoint(self):
        profile = SSHProfile("", "127.0.0.1", username="qa", port=2222)
        with patch("ssh_tools.shutil.which", return_value="available"), patch("ssh_tools.subprocess.Popen") as launch:
            SSHSession(profile).open_terminal()
            args = launch.call_args.args[0]
            if os.name == "nt":
                self.assertEqual(args, ["ssh", "-p", "2222", "-l", "qa", "--", "127.0.0.1"])
                for choice, command in (("powershell","powershell.exe"), ("cmd","cmd.exe")):
                    SSHSession(profile).open_terminal(choice)
                    self.assertEqual(launch.call_args.args[0][0], command)
            else:
                self.assertIn("127.0.0.1", " ".join(args))
