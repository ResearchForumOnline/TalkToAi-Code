"""Small, metadata-only OpenSSH integration for TalkToAi Code.

The app deliberately delegates authentication to the user's OpenSSH config,
agent, and keychain.  It never reads private keys or credential files.
"""
from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path


SAFE_ALIAS = re.compile(r"^[A-Za-z0-9_.@:-]{1,128}$")

def discover_aliases(config=None):
    """Read only Host declarations, including bounded OpenSSH Include files."""
    import shlex
    import glob
    root=Path(config) if config else Path.home()/'.ssh/config'
    aliases=[]; seen=set()
    def visit(path):
        path=Path(path).expanduser().resolve()
        if path in seen or len(seen)>=20:return
        seen.add(path)
        try: lines=path.read_text(encoding='utf-8-sig').splitlines()
        except (OSError,UnicodeError):return
        for line in lines:
            try: parts=shlex.split(line,comments=True)
            except ValueError:continue
            if not parts:continue
            if parts[0].lower()=='host':
                for alias in parts[1:]:
                    if SAFE_ALIAS.fullmatch(alias) and not alias.startswith('-') and alias not in aliases:aliases.append(alias)
            elif parts[0].lower()=='include':
                for pattern in parts[1:]:
                    candidate=Path(pattern).expanduser()
                    if not candidate.is_absolute():candidate=root.parent/candidate
                    for match in sorted(glob.glob(str(candidate)))[:20]:visit(match)
    visit(root)
    return aliases[:200]


def validate_alias(alias: str) -> str:
    value = str(alias or "").strip()
    if not SAFE_ALIAS.fullmatch(value) or value.startswith("-"):
        raise ValueError("SSH host alias must be a simple OpenSSH config alias.")
    return value


class SSHProfile:
    def __init__(self, label: str, alias: str, remote_path: str = "", username="", port=None):
        alias = str(alias or "").strip()
        if alias.startswith("[") and alias.endswith("]"):
            alias = alias[1:-1]
        self.label = str(label or alias).strip()[:80]
        self.alias = validate_alias(alias)
        self.username = str(username or "").strip()
        if self.username and not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@\\-]{0,127}", self.username):
            raise ValueError("Enter a valid SSH username.")
        if self.username and "@" in self.alias:
            raise ValueError("Enter the hostname and username in their separate fields.")
        if port not in (None, "") and (not re.fullmatch(r"[0-9]{1,5}", str(port)) or not 1 <= int(port) <= 65535):
            raise ValueError("The SSH port must be between 1 and 65535.")
        self.port = int(port) if port not in (None, "") else None
        self.remote_path = str(remote_path or "").strip()[:500]

    @property
    def connection_id(self):
        if not self.username and self.port is None:
            return self.alias
        host = f"[{self.alias}]" if ":" in self.alias else self.alias
        user = self.username + "@" if self.username else ""
        return f"{user}{host}:{self.port}" if self.port else user + host

    def ssh_args(self):
        args = ["-p", str(self.port)] if self.port else []
        if self.username:
            args.extend(["-l", self.username])
        return [*args, "--", self.alias]

    def as_dict(self):
        result = {"label": self.label, "alias": self.alias, "remote_path": self.remote_path}
        if self.username:
            result["username"] = self.username
        if self.port:
            result["port"] = self.port
        return result


class SSHSession:
    def __init__(self, profile: SSHProfile, timeout: int = 12):
        self.profile = profile
        self.timeout = timeout

    def _run(self, args, timeout=None):
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        return subprocess.run(
            ["ssh", "-o", "BatchMode=yes", "-o", f"ConnectTimeout={self.timeout}",
             *self.profile.ssh_args(), *args],
            capture_output=True, text=True, timeout=timeout or self.timeout + 8,
            creationflags=flags,
        )

    def resolve(self):
        """Validate the alias without connecting and omit sensitive fields."""
        if self.profile.username and self.profile.port:
            return {"hostname": self.profile.alias, "user": self.profile.username, "port": str(self.profile.port)}
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        result = subprocess.run(
            ["ssh", "-G", *self.profile.ssh_args()], capture_output=True, text=True,
            timeout=8, creationflags=flags,
        )
        if result.returncode:
            raise RuntimeError((result.stderr or "SSH alias was not found.").strip()[-1200:])
        fields = {}
        for line in result.stdout.splitlines():
            key, _, value = line.partition(" ")
            if key in {"hostname", "user", "port"}:
                fields[key] = value.strip()
        return fields

    def test(self, *, reuse_session=True):
        from ssh_login import active_client, run_channel
        live = active_client(self.profile) if reuse_session else None
        if live:
            code, output = run_channel(live, "echo TALKTOAI_SSH_OK", timeout=self.timeout + 8)
            host, user, port = live.endpoint
            resolved = {"hostname": host, "user": user, "port": str(port)}
        else:
            result = self._run(["echo", "TALKTOAI_SSH_OK"], timeout=self.timeout + 8)
            code, output = result.returncode, result.stdout if not result.returncode else result.stderr or result.stdout
            resolved = self.resolve() if not code else {}
        if code:
            raise RuntimeError((output or "SSH connection failed.").strip()[-1600:])
        if "TALKTOAI_SSH_OK" not in output.splitlines():
            raise RuntimeError("SSH connected but the verification marker was not returned.")
        return "SSH connected: " + resolved.get("user", "configured user") + "@" + resolved.get("hostname", self.profile.alias) + ":" + resolved.get("port", "22")

    def open_terminal(self, terminal="system"):
        if not shutil.which("ssh"):
            raise RuntimeError("Install the OpenSSH client to open an SSH terminal.")
        args = ["ssh", *self.profile.ssh_args()]
        if os.name == "nt":
            if terminal == "powershell":
                quoted = " ".join("'" + word.replace("'", "''") + "'" for word in args)
                args = ["powershell.exe", "-NoProfile", "-NoExit", "-Command", "& " + quoted]
            elif terminal == "cmd":
                args = ["cmd.exe", "/d", "/k", *args]
            return subprocess.Popen(args, creationflags=subprocess.CREATE_NEW_CONSOLE)
        if sys.platform == "darwin":
            script = ('on run argv\n tell application "Terminal"\n activate\n'
                      ' do script (item 1 of argv)\n end tell\nend run')
            return subprocess.Popen(["osascript", "-e", script, "exec " + shlex.join(args)])
        for program, option in (("x-terminal-emulator", "-e"), ("gnome-terminal", "--"),
                                ("konsole", "-e"), ("xterm", "-e")):
            if shutil.which(program):
                return subprocess.Popen([program, option, *args])
        raise RuntimeError("Install a terminal emulator or use Sign in for agent.")

    def run(self, command: str, cwd: str = "", cancel=None):
        command = str(command or "").strip()
        if not command:
            raise ValueError("Remote command cannot be empty.")
        remote_cwd = str(cwd or self.profile.remote_path or "").strip()
        if remote_cwd:
            directory = ('"$HOME"' + _quote_posix(remote_cwd[1:])) if remote_cwd == '~' or remote_cwd.startswith('~/') else _quote_posix(remote_cwd)
            command = "cd -- " + directory + " && " + command
        from ssh_login import active_client, run_channel
        live = active_client(self.profile)
        if live:
            code, output = run_channel(live, command, cancel)
            return f"Exit {code}\n" + output
        if cancel is None:
            result = self._run([command], timeout=180)
        else:
            flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            process = subprocess.Popen(['ssh', '-o', 'BatchMode=yes', '-o', f'ConnectTimeout={self.timeout}', *self.profile.ssh_args(), command], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, creationflags=flags)
            deadline = time.monotonic() + 180
            while True:
                try:
                    stdout, stderr = process.communicate(timeout=.15)
                    result = subprocess.CompletedProcess(process.args, process.returncode, stdout, stderr)
                    break
                except subprocess.TimeoutExpired:
                    if cancel.is_set() or time.monotonic() >= deadline:
                        process.kill(); process.communicate()
                        raise InterruptedError('SSH client stopped. A detached remote process may still be running.')
        output = (result.stdout or "") + (result.stderr or "")
        return f"Exit {result.returncode}\n" + output[-20000:]


def _quote_posix(value: str) -> str:
    return "'" + value.replace("'", "'\\''") + "'"


def load_profiles(path: Path):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        profiles = []
        for item in data:
            if isinstance(item, dict) and item.get("alias"):
                try:
                    profiles.append(SSHProfile(item.get("label", ""), item["alias"], item.get("remote_path", ""),
                                               item.get("username", ""), item.get("port")))
                except (TypeError, ValueError):
                    continue
        return profiles
    except (OSError, ValueError, KeyError, TypeError):
        return []


def save_profiles(path: Path, profiles):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps([p.as_dict() for p in profiles], indent=2), encoding="utf-8")
    tmp.replace(path)
