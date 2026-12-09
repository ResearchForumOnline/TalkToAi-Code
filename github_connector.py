"""GitHub repository discovery and project import with scoped authentication."""
import base64
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, Request, build_opener


TOKEN = re.compile(r'[A-Za-z0-9_]{20,255}\Z')
REPOSITORY = re.compile(r'https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})(?:/)?\Z', re.I)
REPO_URL = re.compile(r'https://github\.com/[^\s<>`]+', re.I)
ACCOUNT = re.compile(r'(?:check|list|show|inspect|review|open) (?:my )?github(?: repos(?:itories)?)?(?: and improve it)?[.!?]*', re.I)
ACTION = re.compile(r'^(?:check|inspect|review|open|clone|import|build|compile|improve|fix)\b', re.I)


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def repo_slug(url):
    match = REPOSITORY.fullmatch(url)
    if not match:
        raise ValueError('Use a GitHub repository URL, such as https://github.com/owner/repository.')
    owner, name = match.groups()
    if name.endswith('.git'):
        name = name[:-4]
    if name in ('', '.', '..') or name.endswith('.') or (os.name == 'nt' and
            re.fullmatch(r'(?:CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(?:\..*)?', name, re.I)):
        raise ValueError('That repository name is unsuitable for a local checkout.')
    return f'{owner}/{name}'


def github_request(body):
    if ACCOUNT.fullmatch(body):
        return 'account', ''
    action = ACTION.match(body)
    url = REPO_URL.search(body)
    if action and url:
        verb = action[0].lower()
        if re.search(r'\b(?:build|compile)\b', body[:url.start()], re.I):
            verb = 'build'
        elif re.search(r'\b(?:improve|fix)\b', body[:url.start()], re.I):
            verb = 'improve'
        return verb, url[0].rstrip('.,!?)')
    return None


def _api(endpoint, token=''):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'TalkToAi-Code'}
    if token:
        if not TOKEN.fullmatch(token):
            raise ValueError('Enter a GitHub token in the GitHub connection dialog.')
        headers['Authorization'] = 'Bearer ' + token
    try:
        with build_opener(_NoRedirect).open(Request('https://api.github.com' + endpoint, headers=headers), timeout=15) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if code in (401, 404):
            raise ValueError('GitHub could not open that repository. Check the URL and the connected token’s repository access.') from None
        raise RuntimeError(f'GitHub returned HTTP {code}. Check token access or the API rate limit.') from None
    except (URLError, TimeoutError):
        raise ConnectionError('GitHub could not be reached.') from None
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError('GitHub returned too much repository metadata.')
    return json.loads(raw)


def _summary(repo):
    slug = repo.get('full_name', '')
    repo_slug('https://github.com/' + slug)
    return {
        'name': slug,
        'url': 'https://github.com/' + slug,
        'branch': str(repo.get('default_branch') or '')[:180],
        'language': str(repo.get('language') or 'unspecified')[:80],
        'private': repo.get('private') is True,
    }


def repositories(token):
    if not token:
        raise ValueError('Open More → GitHub connection and enter a token to list your repositories.')
    rows = _api('/user/repos?sort=updated&per_page=12&affiliation=owner,collaborator,organization_member', token)
    if not isinstance(rows, list):
        raise ValueError('GitHub did not return a repository list.')
    return [_summary(row) for row in rows if isinstance(row, dict)]


def repository(url, token=''):
    return _summary(_api('/repos/' + repo_slug(url), token))


def checkout(repo, state, token, cancel):
    """Import a fresh working tree and keep the token out of Git config and logs."""
    slug = repo_slug(repo['url'])
    if cancel.is_set():
        raise InterruptedError()
    git = shutil.which('git')
    if not git:
        raise ValueError('Install Git on this computer to open repositories locally.')
    root = (Path(state) / 'github-projects').resolve()
    root.mkdir(parents=True, exist_ok=True)
    destination = root / slug.replace('/', '@')
    env = {key: value for key, value in os.environ.items() if not key.startswith('GIT_') and key not in ('GH_TOKEN', 'GITHUB_TOKEN')}
    env.update(GIT_TERMINAL_PROMPT='0', GIT_LFS_SKIP_SMUDGE='1', GCM_INTERACTIVE='never',
               GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1')
    if destination.exists() or destination.is_symlink():
        if destination.resolve() == destination and (destination / '.git').is_dir():
            origin = subprocess.run([git, '-C', str(destination), 'remote', 'get-url', 'origin'], env=env,
                                    capture_output=True, text=True, timeout=8,
                                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if origin.returncode == 0 and origin.stdout.strip() == repo['url'] + '.git':
                return destination
        raise ValueError(f'A different project already exists at {destination}.')
    if token:
        if not TOKEN.fullmatch(token):
            raise ValueError('Enter a GitHub token in the GitHub connection dialog.')
        basic = base64.b64encode(('x-access-token:' + token).encode()).decode()
        env.update(GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0='http.https://github.com/.extraHeader',
                   GIT_CONFIG_VALUE_0='Authorization: Basic ' + basic)
    with tempfile.TemporaryDirectory(prefix='import-', dir=root) as directory:
        scratch = Path(directory)
        project = scratch / 'project'
        command = [git, '-c', f'core.hooksPath={scratch / "empty-hooks"}', '-c', 'http.followRedirects=false',
                   '-c', 'credential.helper=', 'clone', '--depth', '1', '--', repo['url'] + '.git', str(project)]
        with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as process:
            deadline = time.monotonic() + 180
            try:
                while True:
                    if cancel.is_set():
                        raise InterruptedError()
                    if time.monotonic() >= deadline:
                        raise TimeoutError('The GitHub checkout timed out.')
                    try:
                        result = process.wait(timeout=.25)
                        break
                    except subprocess.TimeoutExpired:
                        continue
            finally:
                if process.poll() is None:
                    process.kill()
        if result:
            raise RuntimeError('Git could not clone the repository. Check access and available disk space.')
        if cancel.is_set():
            raise InterruptedError()
        # Rename into place only after a complete clone. Keep an existing project.
        if destination.exists() or destination.is_symlink():
            raise ValueError('A checkout already exists. Open it with New session in folder…')
        project.rename(destination)
    return destination
