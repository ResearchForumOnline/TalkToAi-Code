"""GitHub repository discovery and project import with scoped authentication."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener


TOKEN = re.compile(r'[A-Za-z0-9_]{20,255}\Z')
REPOSITORY = re.compile(r'https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})(?:/)?\Z', re.I)
REPO_URL = re.compile(r'https://github\.com/[^\s<>`]+', re.I)
ACCOUNT = re.compile(r'(?:check|list|show|inspect|review|open) (?:my )?github(?: repos(?:itories)?)?(?: and improve it)?[.!?]*', re.I)
CONNECT = re.compile(r'(?:(?:connect|link)(?: me)?(?: to)?|set ?up|configure|sign ?in(?: to)?|log ?in(?: to)?|log into)'
                     r' (?:my |a |the )?github(?: account| connection| integration| sign-in)?'
                     r'(?: (?:in (?:my |the )?browser|for me))?[.!?]*|github (?:connection|sign-in)[.!?]*', re.I)
ACTION = re.compile(r'^(?:check|inspect|review|open|clone|import|build|compile|improve|fix|update|rewrite|redesign)\b', re.I)
_PROFILE = re.compile(r'^(?:improve|fix|update|rewrite|redesign)\b.{0,100}\bmy github (?:profile|'
                      r'(?:main|home|landing) page|profile readme)\b', re.I)
_README = re.compile(r'(?:\breadme\b|\blanding page\b)', re.I)
_PUBLISH_README = re.compile(r'(?:publish|commit|push) (?:the |this |my )?github (?:profile )?readme[.!?]*', re.I)
_README_FILE = re.compile(r'README\.md\Z', re.I)
_SHA = re.compile(r'[0-9a-f]{40}\Z')
_WORKFLOW_URL = re.compile(r'(https://github\.com/[\w-]+/[\w.-]+)/actions'
                           r'(?:/runs/([1-9]\d{0,19})(?:/job/[1-9]\d{0,19})?)?/?(?:[?#][^\s<>]*)?', re.I)
_BUILD_QUERY = re.compile(r'\b(?:github actions?|(?:ci|workflow|build) (?:status|runs?|results?|failures?|errors?)|'
                          r'(?:latest|last|failed|cancelled|canceled) (?:github )?(?:workflows?|builds?|runs?)|'
                          r'(?:workflow|build|ci) (?:fail(?:ed)?|was cancelle?d))\b', re.I)


def workflow_request(body, current=''):
    """Route only a direct run link or a read request. Discard email tracking parameters."""
    body = re.sub(r'^(?:(?:please|zero|hey|sir)[, ]+|(?:can|could|would) you )+', '', body.strip(), flags=re.I)
    url = REPO_URL.search(body)
    link = url[0].rstrip('.,!?)') if url else ''
    run = _WORKFLOW_URL.fullmatch(link)
    question = re.match(r'^(?:what|which|show|list|check|get|find|any|are there|why|how did|did|has|is|inspect|review|investigate)\b', body, re.I)
    if run and (question or body.rstrip('.,!?)') == link):
        return 'workflow', run[1] + ('/actions/runs/' + run[2] if run[2] else '')
    if not question or not _BUILD_QUERY.search(body) or re.match(
            r'^(?:what (?:is|are) github actions?\b|how (?:do|can|to)\b)', body, re.I):
        return None
    if url and not REPOSITORY.fullmatch(link):
        return None
    short = re.search(r'(?<![\w/:.-])([A-Za-z0-9][\w-]{0,38}/[A-Za-z0-9_.-]+)(?=[\s!?,.]|$)', body)
    if not link and short:
        link = 'https://github.com/' + short[1].rstrip('.')
    if not link and re.search(r'\btalk\s*to\s*ai\s*code\b', body, re.I):
        link = 'https://github.com/ResearchForumOnline/TalkToAi-Code'
    if not link and not current and not re.search(r'\bgithub\b', body, re.I):
        return None
    return ('failed_workflow' if re.search(r'\bfailed (?:github )?(?:workflow|build|run)\b', body, re.I)
            else 'workflow'), link or current


def clean_run_links(text):
    def clean(match):
        run = _WORKFLOW_URL.fullmatch(match[0])
        return re.split(r'[?#]', match[0], 1)[0] if run else match[0]
    return REPO_URL.sub(clean, text)


def workflow_report(url, token, cancel, *, failed=False):
    """Return an observed status with a short spoken version and canonical GitHub links."""
    def get(path):
        if cancel.is_set():
            raise InterruptedError()
        result = _api(endpoint + path, token)
        if cancel.is_set():
            raise InterruptedError()
        if not isinstance(result, dict):
            raise ValueError('GitHub returned an unexpected workflow response.')
        return result

    def label(value):
        return re.sub(r'[^\w .+()/-]', '', ' '.join(str(value or '').split()))[:100].strip()

    if not url:
        raise ValueError('Which repository should I check? Paste a GitHub repository or Actions run link.')
    match = _WORKFLOW_URL.fullmatch(url)
    slug = repo_slug(match[1] if match else url)
    base = 'https://github.com/' + slug
    endpoint = '/repos/' + slug + '/actions/runs'
    number = match[2] if match else None
    if number:
        run = get('/' + number)
    else:
        runs = get('?per_page=1' + ('&status=failure' if failed else '')).get('workflow_runs')
        if not isinstance(runs, list):
            raise ValueError('GitHub did not return a workflow list.')
        if not runs:
            noun = 'failed runs' if failed else 'workflow runs'
            return base, f'I found no {noun} for {slug}.', [{'title':'GitHub Actions', 'url':base+'/actions'}]
        run = runs[0]
    if (not isinstance(run, dict) or type(run.get('id')) is not int or run['id'] <= 0
            or (number and int(number) != run['id'])):
        raise ValueError('GitHub returned an unexpected workflow run.')
    path = '/' + str(run['id'])
    link = base + '/actions/runs' + path
    title = label(run.get('name')) or 'Workflow'
    state = label(run.get('conclusion') or run.get('status')).replace('_', ' ') or 'unknown'
    sources = [{'title':f'{title} · run {run["id"]}', 'url':link}]
    outcome = {'success':'passed','failure':'failed','cancelled':'was cancelled',
               'in progress':'is running','queued':'is queued','timed out':'timed out'}.get(state,'has status '+state)
    summary = f'The {title} run for {slug.split("/")[-1]} {outcome}.'
    jobs = get(path + '/jobs?filter=latest&per_page=50')
    items = jobs.get('jobs')
    if not isinstance(items, list):
        raise ValueError('GitHub did not return workflow jobs.')
    details = []
    for job in items:
        if not isinstance(job, dict):
            continue
        result = label(job.get('conclusion') or job.get('status')).replace('_', ' ') or 'unknown'
        name = label(job.get('name')) or 'Job'
        if result in ('success', 'skipped', 'neutral'):
            continue
        detail = name + ' · ' + result
        steps = job.get('steps')
        if isinstance(steps, list):
            problem = next((label(step.get('name')) for step in steps if isinstance(step, dict)
                            and step.get('conclusion') in ('failure', 'cancelled', 'timed_out')), '')
            if problem:
                detail += ' at ' + problem
        details.append(detail)
        if type(job.get('id')) is int and job['id'] > 0 and len(sources) < 4:
            sources.append({'title':name, 'url':link+'/job/'+str(job['id'])})
    if details:
        summary += ' ' + '. '.join(details[:4]) + '.'
    if len(details) > 4 or jobs.get('total_count', len(items)) != len(items):
        summary += ' See the run for more jobs.'
    return base, summary, sources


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


def github_request(body, current=''):
    body = body.strip()
    if request := workflow_request(body, current):
        return request
    if CONNECT.fullmatch(body):
        return 'connect', ''
    parts = re.split(r'\s+and(?: then)?\s+', body, maxsplit=1, flags=re.I)
    if len(parts) == 2 and CONNECT.fullmatch(parts[0]) and re.fullmatch(
            r'(?:list|show|check) (?:me )?(?:my )?(?:github )?repos(?:itories)?[.!?]*', parts[1], re.I):
        return 'account', ''
    if url := re.fullmatch(r'(?:https://)?github\.com/([\w.-]+/[\w.-]+)/?[.!?]?', body, re.I):
        return 'check', 'https://github.com/' + url[1].rstrip('.')
    short = re.search(r'(?<![\w/:.-])([A-Za-z0-9][\w-]{0,38}/[\w.-]+)(?=[\s!?,.]|$)', body)
    if short and not REPO_URL.search(body) and (re.search(r'\b(?:github|repo(?:sitory)?)\b', body, re.I)
            or re.fullmatch(r'(?:open|clone|review|inspect|build|check)\s+' + re.escape(short[0]) + r'[.!?]?', body, re.I)):
        body = body[:short.start()] + 'https://github.com/' + short[1] + body[short.end():]
    linked = REPO_URL.search(body)
    target = linked[0].rstrip('.,!?)') if linked else current
    if target and re.match(r'^(?:what|which|show|list|check|get|find|any|are there)\b', body, re.I):
        if re.search(r'\b(?:latest|newest|last) (?:github )?release\b|\brelease notes\b', body, re.I):
            return 'release', target
        if re.search(r'\b(?:open |github )?(?:issues|pull requests)\b', body, re.I):
            return ('pulls' if re.search(r'\bpull requests\b', body, re.I) else 'issues'), target
    if _PUBLISH_README.fullmatch(body):
        return 'publish_readme', ''
    if ACCOUNT.fullmatch(body):
        return 'account', ''
    action = ACTION.match(body)
    url = REPO_URL.search(body)
    if action and url and _README.search(body) and action[0].lower() in ('improve','fix','update','rewrite','redesign'):
        return 'readme', url[0].rstrip('.,!?)')
    if _PROFILE.match(body) and not url:
        return 'profile', ''
    if not url and action and _README.search(body) and re.search(r'\b(?:my|this) github (?:repo|repository)\b', body, re.I):
        return 'readme', ''
    if not url and current and action and re.search(r'\b(?:this|that|the|same) (?:github )?(?:repo(?:sitory)?|project)\b', body, re.I):
        return github_request(body + ' ' + current)
    if action and url:
        verb = action[0].lower()
        if re.search(r'\b(?:build|compile)\b', body[:url.start()], re.I):
            verb = 'build'
        elif re.search(r'\b(?:improve|fix|update|rewrite|redesign)\b', body[:url.start()], re.I):
            verb = 'improve'
        verb = {'compile':'build','fix':'improve','rewrite':'improve','redesign':'improve','update':'improve'}.get(verb,verb)
        return verb, url[0].rstrip('.,!?)')
    return None


def _api(endpoint, token='', *, update=None):
    headers = {'Accept': 'application/vnd.github+json', 'User-Agent': 'TalkToAi-Code'}
    if update is not None:
        headers['Content-Type'] = 'application/json'
    if token:
        if not TOKEN.fullmatch(token):
            raise ValueError('Enter a GitHub token in the GitHub connection dialog.')
        headers['Authorization'] = 'Bearer ' + token
    try:
        request = Request('https://api.github.com' + endpoint, headers=headers,
                          data=json.dumps(update).encode('utf-8') if update is not None else None,
                          method='PUT' if update is not None else 'GET')
        with build_opener(_NoRedirect).open(request, timeout=15) as response:
            raw = response.read(2 * 1024 * 1024 + 1)
    except HTTPError as exc:
        code = exc.code
        exc.close()
        if update is not None and code in (409, 422):
            raise ValueError('GitHub rejected the README update. Check the latest file revision and branch rules before retrying.') from None
        if code==401:
            raise ValueError('GitHub did not accept the sign-in. Open Connections → GitHub to reconnect or use another token.') from None
        if code==404:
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


def repositories(token, *, page=None):
    if not token:
        raise ValueError('Open More → GitHub connection and enter a token to list your repositories.')
    if page is not None and (type(page) is not int or not 1<=page<=1000):
        raise ValueError('Invalid repository page.')
    paging='per_page=12' if page is None else f'per_page=50&page={page}'
    rows = _api('/user/repos?sort=updated&'+paging+'&affiliation=owner,collaborator,organization_member', token)
    if not isinstance(rows, list):
        raise ValueError('GitHub did not return a repository list.')
    return [_summary(row) for row in rows if isinstance(row, dict)]


def repository(url, token=''):
    return _summary(_api('/repos/' + repo_slug(url), token))


def project_activity(action, repo, token):
    slug = repo_slug(repo['url'])
    endpoint = '/repos/' + slug
    if action == 'release':
        rows = _api(endpoint + '/releases?per_page=8', token)
        if not isinstance(rows, list):
            raise ValueError('GitHub returned an unexpected release list.')
        stable = next((r for r in rows if isinstance(r, dict) and not r.get('draft') and not r.get('prerelease')), None)
        if stable is None:
            return 'No stable release appeared in the recent releases for ' + slug + '. ' + repo['url'] + '/releases'
        tag = str(stable.get('tag_name') or '')[:160]
        return f"{slug} · {tag} · {str(stable.get('published_at') or '')[:10]}\n{repo['url']}/releases/tag/{quote(tag, safe='')}"
    rows = _api(endpoint + '/' + action + '?state=open&per_page=30', token)
    if not isinstance(rows, list):
        raise ValueError('GitHub returned an unexpected project activity list.')
    label = 'pull requests' if action == 'pulls' else 'issues'
    items = [r for r in rows if isinstance(r, dict) and type(r.get('number')) is int
             and (action == 'pulls' or 'pull_request' not in r)]
    lines = [f"{slug} · open {label}"]
    for row in items[:8]:
        number = row['number']
        title = ' '.join(str(row.get('title') or '').split())[:180]
        lines.append(f"#{number} {title} — {repo['url']}/{'pull' if action == 'pulls' else 'issues'}/{number}")
    if not items:
        lines.append('No matching items in the latest results.')
    return '\n'.join(lines)


def signed_in_token(*, interactive=True):
    """Reuse the sign-in the user selects. Credentials stay out of argv and UI output."""
    options = dict(cwd=Path.home(), capture_output=True, text=True, timeout=100,
                   creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    env = dict(os.environ, GIT_TERMINAL_PROMPT='0', GH_PROMPT_DISABLED='1')
    if not interactive:
        env['GCM_INTERACTIVE'] = 'never'
        options['timeout'] = 12
    cli = shutil.which('gh')
    if cli:
        run = subprocess.run([cli, 'auth', 'token', '--hostname', 'github.com'], env=env, **options)
        if run.returncode == 0 and TOKEN.fullmatch(run.stdout.strip()):
            return run.stdout.strip()
    git = shutil.which('git')
    if git:
        run = subprocess.run([git, 'credential-manager', 'get'], env=env, input='protocol=https\nhost=github.com\n\n', **options)
        for line in run.stdout.splitlines() if run.returncode == 0 else ():
            field, _, value = line.partition('=')
            if field == 'password' and TOKEN.fullmatch(value):
                return value
    if interactive:
        raise ValueError('GitHub sign-in was unavailable. Use a fine-grained token or sign in with GitHub CLI.')
    return ''


def profile_repository(token):
    if not token:
        raise ValueError('Open Settings → Connections → GitHub connection to connect your profile.')
    account = _api('/user', token)
    login = account.get('login') if isinstance(account, dict) else None
    if not isinstance(login, str):
        raise ValueError('GitHub did not return the connected account name.')
    return repository('https://github.com/' + login + '/' + login, token)


def readme_target(repo, token):
    slug = repo_slug(repo['url'])
    branch = repo['branch']
    response = _api('/repos/' + slug + '/readme?' + urlencode({'ref': branch}), token)
    path, sha = response.get('path'), response.get('sha')
    if not isinstance(path, str) or not _README_FILE.fullmatch(path) or not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise ValueError('The repository needs an existing Markdown README in its root.')
    return {'url': repo['url'], 'branch': branch, 'path': path, 'sha': sha}


def publish_readme(target, project, token, cancel):
    if not token:
        raise ValueError('Connect a GitHub token with Contents write access in Settings → Connections.')
    slug = repo_slug(target['url'])
    branch, name, previous = target['branch'], target['path'], target['sha']
    if not _README_FILE.fullmatch(name) or not _SHA.fullmatch(previous) or not branch:
        raise ValueError('Open the repository again to recover its original README revision.')
    root = Path(project).resolve()
    path = root / name
    if path.is_symlink() or not path.is_file():
        raise ValueError('The local README file is missing.')
    with path.open('rb') as handle:
        proposed = handle.read(512 * 1024 + 1)
    if not proposed.strip() or len(proposed) > 512 * 1024:
        raise ValueError('Use a nonempty Markdown README smaller than 512 KiB.')
    proposed.decode('utf-8')
    digest = hashlib.sha1(f'blob {len(proposed)}\0'.encode('ascii') + proposed).hexdigest()
    endpoint = '/repos/' + slug + '/contents/' + quote(name, safe='')
    if cancel.is_set():
        raise InterruptedError()
    live = _api(endpoint + '?' + urlencode({'ref': branch}), token)
    if live.get('sha') == digest:
        return {'sha': digest, 'commit_url': '', 'unchanged': True}
    if live.get('sha') != previous:
        raise ValueError('The remote README changed since this task started. Open the latest revision and review the changes.')
    if cancel.is_set():
        raise InterruptedError()
    result = _api(endpoint, token, update={'message': 'Improve repository README', 'sha': previous, 'branch': branch,
                                          'content': base64.b64encode(proposed).decode('ascii')})
    commit = result.get('commit') or {}
    commit_sha = commit.get('sha', '')
    if (result.get('content') or {}).get('sha') != digest or not _SHA.fullmatch(commit_sha):
        raise ValueError('GitHub did not confirm the new file and commit. Check the repository before retrying.')
    return {'sha': digest, 'commit_url': f"https://github.com/{slug}/commit/{commit_sha}", 'unchanged': False}


def checkout(repo, state, token, cancel, *, readme=None):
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
    if readme:
        from uuid import uuid4
        destination = destination.with_name(destination.name + '-readme-' + uuid4().hex[:8])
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
        if readme:
            object_name = 'HEAD:' + readme['path']
            baseline = subprocess.run([git, '-C', str(project), 'rev-parse', '--verify', object_name], env=env,
                                      capture_output=True, text=True, timeout=8,
                                      creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            if baseline.returncode or baseline.stdout.strip() != readme['sha']:
                raise ValueError('The README changed while GitHub was opening the project. Retry from the latest revision.')
        if cancel.is_set():
            raise InterruptedError()
        # Rename into place only after a complete clone. Keep an existing project.
        if destination.exists() or destination.is_symlink():
            raise ValueError('A checkout already exists. Open it with New session in folder…')
        project.rename(destination)
    return destination
