"""Managed tabs with per-observation accessibility references.

The reference workflow draws on Hermes' documented browser snapshots. Page
selection and reading stay scoped to the user-authorized tab, as in BrowserQwen.
"""
import json
import hashlib
import tempfile
import os
import shutil
import socket
import subprocess
import time
import uuid
import base64
import re
from collections import Counter, deque
from pathlib import Path
from urllib.parse import urlsplit, quote_plus, parse_qs

from pc_policy import checkbox_change, stable_readback

SEARCH_ENGINES = {
    'duckduckgo': 'https://html.duckduckgo.com/html/?q=',
    'bing': 'https://www.bing.com/search?q=',
    'google': 'https://www.google.com/search?q=',
    'brave': 'https://search.brave.com/search?q=',
}
BROWSERS = ('edge', 'chrome', 'brave', 'firefox', 'chromium')
BROWSER_MODES = ('headless', 'visible', 'attach')
DEFAULT_CDP_PORT = 9222
CHROMIUM_PROGRAMS = {
    'edge': (('msedge', 'microsoft-edge', 'microsoft-edge-stable'), 'Microsoft/Edge/Application/msedge.exe', 'Microsoft Edge'),
    'chrome': (('chrome', 'google-chrome', 'google-chrome-stable'), 'Google/Chrome/Application/chrome.exe', 'Google Chrome'),
    'brave': (('brave-browser', 'brave-browser-stable', 'brave'), 'BraveSoftware/Brave-Browser/Application/brave.exe', 'Brave Browser'),
    'chromium': (('chromium', 'chromium-browser'), '', 'Chromium'),
}
_INPUT_ACTIONS = {'click', 'click_and_wait', 'fill', 'select', 'set_checked', 'press', 'upload_package'}
_ACTIONS = {'search','open','tabs','switch','new_tab','inspect','wait_for','back','forward','scroll','reload','screenshot'} | _INPUT_ACTIONS
_REF = re.compile(r'(?:f[0-9]+)?e[0-9]+\Z')
_ACCESSIBLE_NODE = re.compile(r'^(?P<indent>\s*)- (?P<role>[a-z][a-z0-9-]*)(?: (?P<name>"(?:[^"\\]|\\.)*"))?(?P<rest>.*)$')
_NODE_PROPERTY = re.compile(r'^\s*\[([^\]\r\n]+)\]')
_MAX_TREE = 9500
_MAX_TEXT = 4500
_MAX_SNAPSHOT = 1000000
_MODEL_ROLES = frozenset(('button', 'checkbox', 'radio', 'textbox', 'searchbox', 'combobox',
                         'listbox', 'slider', 'switch', 'menuitem', 'tab', 'spinbutton', 'option'))
_MASKED = 'input, textarea, select, [contenteditable], [role=textbox], [role=searchbox]'
_PROTECTED = r"""el => !!el && (el.matches('input[type=password]') ||
  /(?:^|\s)(?:current-password|new-password|one-time-code)(?:\s|$)/i.test(el.autocomplete || ''))"""
_ACTIVE = """() => {
  let el=document.activeElement;
  while (el?.shadowRoot?.activeElement) el=el.shadowRoot.activeElement;
  return el;
}"""
_CHECK_STATE = """el => {
  if (!el.isConnected) return null;
  if (el.matches('input[type=checkbox]')) return el.indeterminate ? null : el.checked;
  const state=el.getAttribute('aria-checked');
  return el.matches('[role=checkbox], [role=switch]') && ['true','false'].includes(state)
    ? state === 'true' : null;
}"""
_FORM_SUBMIT = """(element, key) => {
  if (!element) return null;
  const el = element.closest('button,input');
  if (!el?.form) return null;
  const submit = el.type === 'submit' || el.type === 'image' ||
      (key === 'Enter' && el.matches('input:not([type=button]):not([type=checkbox]):not([type=radio])'));
  return submit ? Array.from(el.ownerDocument.forms).indexOf(el.form) : null;
}"""
_SCROLL = """(target, direction) => {
  const page = target === document;
  const el = page ? document.scrollingElement : target;
  if (!el || !el.isConnected) return null;
  const horizontal = ['left','right'].includes(direction);
  const side = horizontal ? 'Left' : 'Top', dim = horizontal ? 'Width' : 'Height';
  const size = el['client'+dim], maximum = el['scroll'+dim] - size;
  if (!page && (maximum <= 0 || size <= 0 ||
      !['auto','scroll','overlay'].includes(getComputedStyle(el)[horizontal?'overflowX':'overflowY'])))
    return null;
  const before = el['scroll'+side], step = Math.max(1, Math.round(size*.8));
  const next = direction === 'top' ? 0 : direction === 'bottom' ? maximum :
      before + (['up','left'].includes(direction) ? -step : step);
  el.scrollTo({[horizontal?'left':'top']:next,behavior:'instant'});
  const offset=el['scroll'+side], extent=Math.max(0,el['scroll'+dim]-el['client'+dim]);
  const rtl = horizontal && getComputedStyle(el).direction === 'rtl';
  return {scrolled:before!==offset,offset:Math.round(offset),previous_offset:Math.round(before),
          at_start:Math.abs(offset)<1,at_end:(rtl?-offset:offset)>=extent-1,
          scroll_scope:page?'page':'control',axis:horizontal?'horizontal':'vertical'};
}"""
_TEXT_WALKER = r"""(body, query) => {
  const excluded = 'script,style,template,noscript,input,textarea,select,[contenteditable],[role=textbox],[role=searchbox],[hidden],[aria-hidden=true]';
  const walker = document.createTreeWalker(body, NodeFilter.SHOW_TEXT);
  const onScreen = [], elsewhere = [];
  let scanned = 0, size = 0, remaining = 5000;
  while (scanned++ < 12000 && size < 5000 && walker.nextNode()) {
    const line = walker.currentNode.textContent.replace(/\s+/g, ' ').trim().slice(0, 400);
    if (!line || (query && !line.toLowerCase().includes(query))) continue;
    const parent = walker.currentNode.parentElement;
    if (!parent || parent.closest(excluded)) continue;
    if (parent.checkVisibility && !parent.checkVisibility({ opacityProperty: true, visibilityProperty: true })) continue;
    if (getComputedStyle(parent).visibility !== 'visible') continue;
    const range = document.createRange();
    range.selectNodeContents(walker.currentNode);
    const rect = range.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) continue;
    if (rect.bottom>0 && rect.top<innerHeight && rect.right>0 && rect.left<innerWidth) {
      onScreen.push(line);
      size += line.length + 1;
    } else if (remaining > 0) {
      elsewhere.push(line);
      remaining -= line.length + 1;
    }
  }
  return onScreen.concat(elsewhere).join('\n');
}"""


def _accessible_node(line):
    # Playwright quotes YAML keys containing ": " or "#", including the role and reference.
    quoted = re.match(r"^(\s*- )'((?:[^']|'')*)'(.*)$", line)
    if quoted:
        line = quoted[1] + quoted[2].replace("''", "'") + quoted[3]
    return _ACCESSIBLE_NODE.fullmatch(line)


def _tree_nodes(raw, visible_lines):
    """Read the tree once, including controls beyond the display budget."""
    for line in raw[:_MAX_SNAPSHOT].splitlines():
        item = _accessible_node(line)
        if not item:
            continue
        properties = []
        rest = item['rest']
        raw_reference = ''
        box = None
        while prop := _NODE_PROPERTY.match(rest):
            text = prop[1]
            rest = rest[prop.end():]
            if text.startswith('ref=') and _REF.fullmatch(text[4:]):
                raw_reference = text[4:]
            elif re.fullmatch(r'box=-?\d+,-?\d+,\d+,\d+', text):
                box = tuple(map(int, text[4:].split(',')))
            elif re.fullmatch(r'[a-z]+(?:=(?:true|false|mixed|[0-9]+))?', text):
                properties.append(prop[0].strip())
        if not raw_reference:
            continue
        quoted = item['name']
        try:
            name = json.loads(quoted) if quoted else ''
        except ValueError:
            name = ''
        name_is_text = False
        if not name and rest.lstrip().startswith(':'):
            # A generic clickable span may have no accessible name. Use its
            # scalar only if independently present as rendered, non-editable text.
            candidate = rest.lstrip()[1:].strip()
            if candidate.startswith('"'):
                try: candidate = json.loads(candidate)
                except ValueError: candidate = ''
            if isinstance(candidate, str) and candidate in visible_lines:
                name = candidate
                name_is_text = True
        yield raw_reference, item['role'], name, name_is_text, item['indent'], properties, box


def _tree_for_model(raw, generation, visible_lines, viewport, query=''):
    """Fit intact refs, giving the current viewport priority on long pages."""
    from zchip_math import control_coverage
    rows, counts, roles = [], Counter(), Counter()
    width, height = viewport
    panes = []
    for node in _tree_nodes(raw, visible_lines):
        raw_reference, role, name, name_is_text, indent, properties, box = node
        if name:
            counts[name] += 1
        if role in _MODEL_ROLES or role in ('heading','link','region','dialog','status','form','iframe'):
            roles[role] += 1
        while panes and panes[-1][0] >= len(indent):
            panes.pop()
        left, top, right, bottom = panes[-1][1] if panes else (0, 0, width, height)
        in_view = False
        if box:
            x, y, w, h = box
            clip = max(left, x), max(top, y), min(right, x+w), min(bottom, y+h)
            in_view = clip[0] < clip[2] and clip[1] < clip[3]
            if role in ('region','listbox','grid','tree','dialog','list','table'):
                panes.append((len(indent),clip))
        if query and query not in role and query not in name.lower():
            continue
        ref = f'{generation}:{raw_reference}'
        record = f"{indent}- {role}"
        if name:
            record += ' ' + json.dumps(name[:250], ensure_ascii=False)
        record += ' ' + ' '.join([f'[ref={ref}]', *properties])
        # Geometric overlap, not a prediction about occlusion or click success.
        # Only clipped, actionable nodes need the scalar ZMath calculation.
        coverage = 100 if in_view else 0
        if in_view and (role in _MODEL_ROLES or role in ('link','region')):
            visible = (clip[2]-clip[0])*(clip[3]-clip[1])
            if visible != w*h:
                coverage = control_coverage(visible, w*h)
        if in_view and coverage >= 0:
            record += ' [in-view]' if coverage == 100 else f' [partial={coverage}%]'
        priority = (not in_view, role not in _MODEL_ROLES, -coverage, not name)
        rows.append((priority, record, ref, (raw_reference, role, name, name_is_text)))
    if sum(len(row[1])+1 for row in rows) > _MAX_TREE:
        rows.sort(key=lambda row: row[0])
    lines, references = [], {}
    remaining = _MAX_TREE
    for _, record, ref, identity in rows:
        if len(record) + 1 <= remaining:
            lines.append(record)
            references[ref] = identity
            remaining -= len(record) + 1
    return '\n'.join(lines), references, counts, len(rows)-len(references), dict(roles.most_common(10))


def compact_browser_observation(raw, limit):
    """Keep result checks and whole actionable refs when the model has a small context."""
    if len(raw) <= limit:
        return raw
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return raw[:limit]
    if not isinstance(data, dict):
        return raw[:limit]

    def encode(obj):
        return json.dumps(obj, ensure_ascii=False, separators=(',', ':'))

    result = {'partial': True}
    for key in ('input_delivered', 'observed', 'text_verified', 'selection_verified', 'changed',
                'requested', 'scrolled', 'at_start', 'at_end', 'offset', 'scroll_scope',
                'unchanged_captures', 'page_closed', 'next', 'expected', 'observation_error',
                'filter', 'title', 'url', 'search_engine','roles','stable','omitted','tree_incomplete'):
        if key in data and len(encode({**result, key:data[key]})) <= limit-150:
            result[key] = data[key]
    page = data.get('page')
    if isinstance(page, str) and page and len(encode(result))+110 <= limit:
        result['target_hint'] = 'Use a listed ref. Inspect with a name or role filter for more.'
        result['page'] = ''
    space = limit-len(encode(result))
    for key in ('tabs', 'links'):
        rows = data.get(key)
        if not isinstance(rows,list) or not rows:
            continue
        if key=='tabs' and isinstance(page,str) and page:
            rows = [row for row in rows if isinstance(row, dict) and row.get('current')]
        room = space if not page else min(space//(2 if data.get('search_engine') else 5), 2500)
        room -= len(key)+6
        subset = []
        for row in rows:
            size = len(encode(row))+1
            if size <= room:
                subset.append(row)
                room -= size
        if subset:
            result[key] = subset
            space = limit-len(encode(result))
    if 'page' in result:
        tree, _, visible = page.partition('\n\nVisible page text\n')
        def priority(line):
            node = _accessible_node(line)
            role = node['role'] if node else ''
            return ('[in-view]' not in line, '[partial=' not in line,
                    role not in _MODEL_ROLES, not node or not node['name'])
        # A ref must not be split in two or separated from its label. Keep a
        # small amount of independent rendered text for non-interactive results.
        ordered = sorted(tree.splitlines(), key=priority)
        rows = []
        reserve = space//4 if visible else 0
        marker = '\nVisible page text'
        for line in ordered + ([marker]+visible.splitlines() if visible else []):
            if line==marker:
                reserve = 0
            size = len(encode(line))  # two JSON quotes cost the same as one escaped newline
            if line and size <= space-reserve:
                rows.append(line)
                space -= size
        result['page'] = '\n'.join(rows)
    return encode(result)


def find_browser_program(name):
    names, windows, mac = CHROMIUM_PROGRAMS[name]
    for name in names:
        executable = shutil.which(name)
        if executable:
            return executable
    candidates = [Path('/Applications') / f'{mac}.app/Contents/MacOS/{mac}']
    for env in ('LOCALAPPDATA', 'ProgramW6432', 'ProgramFiles', 'ProgramFiles(x86)'):
        if windows and os.environ.get(env):
            candidates.append(Path(os.environ[env]) / windows)
    return next((str(path) for path in candidates if path.is_file()), None)


def browser_port(value):
    port_text = str(value).strip()
    if not re.fullmatch(r'[0-9]{1,5}', port_text) or not 1 <= int(port_text) <= 65535:
        raise ValueError('Enter the local browser debugging port (1–65535).')
    return int(port_text)


def launch_connectable_browser(browser, port, state):
    """User-initiated setup of a persistent profile distinct from the default browser."""
    port=browser_port(port)
    if browser=='auto':
        browser=next((name for name in CHROMIUM_PROGRAMS if find_browser_program(name)), 'edge')
    if browser not in CHROMIUM_PROGRAMS:
        raise ValueError('Choose Edge, Chrome, Brave or Chromium to open a connectable browser.')
    executable=find_browser_program(browser)
    if not executable:
        raise ValueError(f'{CHROMIUM_PROGRAMS[browser][2]} was not found. Choose an installed browser.')
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
        try:
            listener.bind(('127.0.0.1',port))
        except OSError:
            raise ValueError(f'Local port {port} is already in use. Connect to the browser already listening there, or choose a different port before opening a browser.') from None
    profile=Path(state).resolve() / 'browser-profiles' / browser
    profile.mkdir(parents=True,exist_ok=True)
    subprocess.Popen([executable, f'--user-data-dir={profile}', '--remote-debugging-address=127.0.0.1',
                      f'--remote-debugging-port={port}', '--no-first-run', '--no-default-browser-check',
                      'about:blank'],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return CHROMIUM_PROGRAMS[browser][2]


def web_url(target):
    parsed = urlsplit(target)
    return parsed.scheme in ('http', 'https') and bool(parsed.hostname) and parsed.username is None and parsed.password is None


_FACT_FIELD = r'(?:(?:the|its|exact|main|visible|accessible|page|document|source|final) )*(?:title|headings?|h1|url|address)'
_FACT_FIELDS = _FACT_FIELD + r'(?: *(?:, *(?:and )?|and |& )' + _FACT_FIELD + r')*'
_FACT_REQUEST = re.compile(
    r'(?:(?:please|can you|could you) )*(?:(?:use (?:the|your) browser to )?'
    r'(?:open|visit|check|inspect) SITE (?:and |then )?(?:tell me|give me|report|show me|list|get|find) '
    + _FACT_FIELDS + r'|(?:what (?:is|are)|show me|tell me|list|get|find|report) ' + _FACT_FIELDS
    + r' (?:of|on|for|at) SITE)[.!?]*', re.I)


def page_facts_url(request):
    """Match a standalone request to read document metadata from one named URL."""
    if not isinstance(request, str) or len(request) > 3500:
        return None
    text = ' '.join(request.split())
    urls = list(re.finditer(r'https?://[^\s<>"\x60]+', text, re.I))
    if len(urls) != 1:
        return None
    site = urls[0]
    before, url, after = text[:site.start()], site.group(), text[site.end():]
    if before.endswith('<') and after.startswith('>'):
        before, after = before[:-1], after[1:]
    elif not after and url.endswith(('.', '?')):
        url = url[:-1]
    if not _FACT_REQUEST.fullmatch(before + 'SITE' + after):
        return None
    try:
        return url if web_url(url) else None
    except ValueError:
        return None


def _heading_outline(raw, visible_lines):
    headings = []
    bounded = raw[:160000]
    for line in bounded.splitlines():
        if not (node := _accessible_node(line)) or node['role'] != 'heading':
            continue
        if len(headings) == 12:
            return {'headings': headings, 'headings_truncated': True}
        try:
            name = json.loads(node['name']) if node['name'] else ''
        except ValueError:
            name = ''
        if not name:
            scalar = node['rest'].partition(':')[2].strip()
            name = scalar if scalar in visible_lines else ''
        level = re.search(r'\[level=([1-9][0-9]?)\]', node['rest'])
        headings.append({'level': int(level[1]) if level else None, 'text': name[:320]})
    return {'headings': headings, 'headings_truncated': len(bounded) != len(raw)}


def format_page_facts(observation):
    """Quote untrusted website text inside one literal Markdown block."""
    lines = ['Title: ' + (observation.get('title') or '(untitled)')[:500]]
    for item in observation.get('headings', []):
        label = f"H{item['level']}" if item.get('level') else 'Heading'
        lines.append(label + ': ' + (item['text'] or '(unnamed heading)'))
    if observation.get('headings_truncated'):
        lines.append('Only part of the document outline was inspected.')
    elif 'headings' not in observation:
        lines.append('The document outline was unavailable.')
    elif not observation['headings']:
        lines.append('The page exposed no accessible headings.')
    lines.append('Source: ' + observation['url'])
    content = '\n'.join(lines)
    fence = '`' * max(3, 1 + max((len(m[0]) for m in re.finditer(r'`+', content)), default=0))
    return fence + 'text\n' + content + '\n' + fence


def search_order(preferred):
    order = ('duckduckgo', 'bing', 'google', 'brave')
    if preferred == 'auto':
        return order
    if preferred not in SEARCH_ENGINES:
        raise ValueError('Choose Auto, DuckDuckGo, Bing, Google or Brave for web search.')
    return (preferred,) + tuple(engine for engine in order if engine != preferred)


class _MultiplePopups(ValueError):
    """A click was delivered but no unique destination could be selected."""


class BrowserTools:
    def __init__(self, project, cancel, browser_name='auto', search_engine='auto', mode='headless', cdp_port=DEFAULT_CDP_PORT, strict_browser=False):
        self.project=Path(project);self.cancel=cancel
        self.package_staging = None
        self.profile_root = None
        self.partner_signin = None
        self.browser_name=browser_name;self.search_engine=search_engine
        if mode not in BROWSER_MODES:
            raise ValueError('Choose Headless, Visible or Connect for browser control.')
        self.mode=mode
        self.strict_browser=strict_browser
        self.cdp_port=browser_port(cdp_port) if mode=='attach' else DEFAULT_CDP_PORT
        self.runtime=None;self.browser=None;self.page=None;self.context=None
        self.observed_page=None;self.observed_url='';self.observed_refs={}
        self.observed_counts=Counter()
        self.tree_incomplete=False
        self.pending_activations={}
        self.resolved_ref=None
        self.page_generations={};self.page_errors={}
        self.active_browser='';self.active_search='';self.search_attempts=[]
        self.tab_ids={}
        self.tab_count=0
        self.last_capture = None
        self.unchanged_captures = 0

    def _pages(self):
        return [page for page in self.context.pages if not page.is_closed()
                and (page.url=='about:blank' or web_url(page.url))]

    def start(self):
        if self.context and self.browser.is_connected():return
        if self.context:self.close()
        if self.browser_name not in ('auto',)+BROWSERS:
            raise ValueError('Choose Auto, Edge, Chrome, Brave, Firefox or Chromium for the browser.')
        from playwright.sync_api import sync_playwright
        self.runtime=sync_playwright().start()
        try:
            if self.mode=='attach':
                self._attach()
            else:
                self._launch()
            self.context.on('page',self._configure_page)
            for page in self.context.pages:self._configure_page(page)
        except Exception:
            self.close();raise

    def _attach(self):
        endpoint=f'http://127.0.0.1:{self.cdp_port}'
        try:
            self.browser=self.runtime.chromium.connect_over_cdp(endpoint, timeout=5000, no_defaults=True)
        except Exception as exc:
            raise RuntimeError(f'Could not connect to a Chromium browser at {endpoint}. Start Chrome, Brave or Edge with debugging enabled for a separate browser profile, or choose Visible browser in Settings.') from exc
        if not self.browser.contexts:
            raise RuntimeError('The connected browser does not have an accessible profile.')
        self.context=self.browser.contexts[0]
        self.active_browser='Connected Chromium browser'

    def _launch(self):
        failures=[]
        headless = self.mode=='headless'
        order=BROWSERS if self.browser_name=='auto' else (self.browser_name,)
        if self.browser_name!='auto' and not self.strict_browser:
            order+=tuple(name for name in BROWSERS if name!=self.browser_name)
        for name in order:
            if self.cancel.is_set():raise InterruptedError('Task stopped.')
            try:
                engine = self.runtime.firefox if name == 'firefox' else self.runtime.chromium
                options = {'headless': headless, 'timeout': 10000}
                if name=='brave':
                    executable=find_browser_program('brave')
                    if not executable:raise RuntimeError('Brave executable was not found.')
                    options['executable_path'] = executable
                elif name in ('edge', 'chrome'):
                    options['channel'] = {'edge':'msedge', 'chrome':'chrome'}[name]
                if self.profile_root is not None:
                    folder = self.profile_root / name
                    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
                    self.context = engine.launch_persistent_context(str(folder), viewport={'width':1280,'height':800}, **options)
                    self.browser = self.context.browser
                else:
                    self.browser = engine.launch(**options)
                self.active_browser=name
                break
            except Exception as exc:
                failures.append(name+': '+str(exc).splitlines()[0][:180])
        if self.browser is None:
            hint='Check the requested browser is installed.' if self.strict_browser else 'Install Edge, Chrome, Brave or a Playwright browser.'
            raise RuntimeError('The browser could not start. '+hint+' '+ '; '.join(failures))
        if self.context is None:
            self.context=self.browser.new_context(viewport={'width':1280,'height':800})

    def _tabs(self, current_only=False):
        pages=[self.page] if current_only and self.page else ([] if current_only else self._pages())
        self.tab_ids={page:tab_id for page,tab_id in self.tab_ids.items() if not page.is_closed()}
        tabs=[]
        for page in pages:
            if page not in self.tab_ids:
                self.tab_count+=1
                self.tab_ids[page]=f'tab-{self.tab_count}'
            tabs.append({'id':self.tab_ids[page],'url':page.url,'current':page is self.page})
        return tabs

    def local_preview(self, *, full_size=False):
        """A transient view of the last observed tab for the desktop UI."""
        if self.cancel.is_set() or self.page is None or self.observed_page is not self.page:
            return None
        if self.page.is_closed() or self.page.url != self.observed_url:
            return None
        try:
            import io
            from PIL import Image
            masks = [frame.locator(_MASKED) for frame in self.page.frames]
            data = self.page.screenshot(type='jpeg', quality=85 if full_size else 48, mask=masks, timeout=2200 if full_size else 1200,
                                        scale='css', full_page=False)
            if self.cancel.is_set() or self.page.url != self.observed_url or self.page is not self.observed_page:
                return None
            if full_size:
                return data
            with Image.open(io.BytesIO(data)) as frame:
                frame.thumbnail((480, 270))
                out = io.BytesIO()
                frame.convert('RGB').save(out, format='JPEG', quality=72)
                return out.getvalue()
        except Exception:
            # A page can navigate or close during capture. Its tool result stands.
            return None

    def _require_observation(self):
        if self.observed_page is not self.page or self.observed_url!=self.page.url:
            raise ValueError('Inspect the current browser page before interacting with it.')
        if self.cancel.is_set():raise InterruptedError('Task stopped before browser input.')

    def _read_visible_text(self, page, query=''):
        visible = []
        used = 0
        for frame in page.frames[:8]:
            if self.cancel.is_set(): raise InterruptedError('Task stopped.')
            if frame.url not in ('about:blank', 'about:srcdoc') and not web_url(frame.url):
                continue
            try:
                if frame is not page.main_frame:
                    parent = frame.frame_element()
                    try:
                        if not parent.is_visible():
                            continue
                    finally:
                        parent.dispose()
                content = frame.locator('body').evaluate(_TEXT_WALKER, query, timeout=850)
            except Exception as exc:
                if not type(exc).__module__.startswith('playwright.'):raise
                continue
            visible.append(content)
            used += len(content)
            if used >= _MAX_TEXT:
                break
        return '\n'.join(visible)[:_MAX_TEXT]

    def _observe(self, query=''):
        page = self.page
        self.observed_page = None
        query = str(query or '').strip().lower()[:160]
        for _ in range(2):
            if self.cancel.is_set():raise InterruptedError('Task stopped.')
            if self.partner_signin is not None and urlsplit(page.url).hostname in (
                    'login.microsoftonline.com', 'login.live.com', 'account.live.com'):
                self.partner_signin('Complete Microsoft sign-in in the browser. TalkToAi will resume on the Partner Center page.')
                deadline = time.monotonic() + 300
                while urlsplit(page.url).hostname != 'partner.microsoft.com':
                    if self.cancel.is_set():
                        raise InterruptedError('Stopped while waiting for Microsoft sign-in.')
                    if page.is_closed() or time.monotonic() >= deadline:
                        raise TimeoutError('Microsoft sign-in has not returned to Partner Center. Reopen the Store task to continue.')
                    page.wait_for_timeout(250)
            url = page.url
            if url!='about:blank' and not web_url(url):
                break
            epoch = self.page_generations.get(page, 0)
            raw = page.aria_snapshot(mode='ai', boxes=True, timeout=4000)
            viewport = page.evaluate('() => [innerWidth, innerHeight]')
            visible = self._read_visible_text(page, query)
            links = self._links()
            title = page.title()
            if page.is_closed():
                break
            if url==page.url and self.page_generations.get(page, 0)==epoch:
                visible_lines = set(visible.splitlines())
                snapshot, references, counts, omitted, roles = _tree_for_model(
                    raw, 's'+uuid.uuid4().hex[:8], visible_lines, viewport, query)
                self.observed_counts = counts
                self.tree_incomplete = len(raw) > _MAX_SNAPSHOT
                return self._record_observation(page,url,title,snapshot,references,visible,links,
                                                _heading_outline(raw, visible_lines), query, omitted, roles)
        raise ValueError('Page contents changed while they were being inspected. Inspect the current page again.')

    def _record_observation(self,page,url,title,snapshot,references,visible,links,outline,query,omitted,roles):
        self.observed_page=page;self.observed_url=url;self.observed_refs=references
        self.observed_labels={' '.join(s.split()).casefold() for s in visible.splitlines()}
        self.observed_labels.update(' '.join(entry[2].split()).casefold() for entry in references.values())
        if visible:
            snapshot += '\n\nVisible page text\n' + visible
        errors=list(self.page_errors.get(page, ()))
        return json.dumps({
            'browser':self.active_browser,'mode':self.mode,'url':url,'title':title,
            'page':snapshot,'target_hint':'Use a [ref=...] ID or unique exact control name. Inspect with a name or role filter to find more.',
            **({'filter':query} if query else {}), **({'omitted':omitted} if omitted else {}),
            **({'tree_incomplete':True} if self.tree_incomplete else {}),
            'roles':roles,
            'tabs':self._tabs(current_only=self.mode=='attach'),
            'search_engine':self.active_search,'search_attempts':self.search_attempts,
            'links':links,'errors':errors,**outline,
        })

    def execute(self, action, target='', value=''):
        try:
            return self._execute(action,target,value)
        except ImportError as exc:
            if exc.name and exc.name.split('.')[0]=='playwright':
                raise RuntimeError('Playwright could not load. Use the current TalkToAi Code build or reinstall its runtime dependencies.') from exc
            raise
        except Exception as exc:
            if type(exc).__module__.startswith('playwright.'):
                raise RuntimeError('Browser action failed: '+str(exc).splitlines()[0]) from exc
            raise

    def _execute(self, action, target, value):
        if self.cancel.is_set():raise InterruptedError('Task stopped.')
        if action != 'screenshot':
            self.last_capture = None
            self.unchanged_captures = 0
        if action not in _ACTIONS:
            raise ValueError('Use search, open, tabs, switch, new_tab, inspect, click, click_and_wait, fill, select, set_checked, press, upload_package, wait_for, back, forward, scroll, reload or screenshot.')
        if (action=='open' or (action=='new_tab' and target)) and not web_url(target):
            raise ValueError('Enter an http(s) page URL without credentials.')
        preferred=str(value or self.search_engine).strip().lower() if action=='search' else ''
        if action=='search' and not str(target).strip():raise ValueError('Enter a web search query.')
        self.search_attempts=[] if action=='search' else self.search_attempts
        if action=='search' and preferred=='serper':
            from search_provider import search
            try:
                links=search(str(target).strip()[:1000])
                self.active_search='serper'
                return json.dumps({'browser':'Serper API','search_engine':'serper','search_attempts':[],
                    'links':links,'url':'https://google.serper.dev/search','title':'Serper results',
                    'page':'\n'.join(item['title']+' — '+item['snippet'] for item in links)[:15000],'errors':[]})
            except Exception as exc:
                self.search_attempts.append('serper: '+str(exc).splitlines()[0][:200])
                preferred='auto'
        self.start()
        receipt=None
        if action=='tabs':
            return json.dumps({'browser':self.active_browser,'mode':self.mode,'tabs':self._tabs()})
        if action=='switch':
            selected=next((page for page in self._pages() if self.tab_ids.get(page)==target),None)
            if selected is None:raise ValueError('List the browser tabs and choose a returned tab ID.')
            self.page=selected
            self.observed_page=None
            if self.mode!='headless':self.page.bring_to_front()
        elif action=='new_tab':
            self.page=self.context.new_page()
            self.observed_page=None
            if target:self.page.goto(target,wait_until='domcontentloaded',timeout=25000)
        elif self.page is None or self.page.is_closed():
            if self.mode=='attach':
                if action not in ('open','search'):
                    raise ValueError('List the connected browser tabs and select a tab before inspecting or interacting. Open creates a new tab when none is selected.')
                self.page=self.context.new_page()
            else:
                pages=self._pages()
                self.page=pages[0] if pages else self.context.new_page()
            self.observed_page=None
        if self.page.url!='about:blank' and not web_url(self.page.url):
            raise ValueError('Select an HTTP or HTTPS tab before using browser tools.')
        if action in ('search','open','back','forward','reload'):
            self.observed_page=None
        if action=='search':
            query=str(target).strip()[:1000]
            if not query:raise ValueError('Enter a web search query.')
            self.active_search=''
            for engine in search_order(preferred):
                if self.cancel.is_set():raise InterruptedError('Task stopped.')
                try:
                    self.page.goto(SEARCH_ENGINES[engine]+quote_plus(query),wait_until='domcontentloaded',timeout=15000)
                    links=self._links()
                    external=[link for link in links if not any(host in (urlsplit(link['url']).hostname or '') for host in ('duckduckgo.com','bing.com','google.com','brave.com'))]
                    if external:
                        self.active_search=engine
                        break
                    self.search_attempts.append(engine+': no usable source links')
                except Exception as exc:
                    self.search_attempts.append(engine+': '+str(exc).splitlines()[0][:200])
            if not self.active_search:
                raise RuntimeError('Web search returned no usable source links. '+ '; '.join(self.search_attempts))
        elif action=='open':
            self.page.goto(target,wait_until='domcontentloaded',timeout=25000)
        elif action=='click_and_wait':
            return self._click_and_wait(target,value)
        elif action in _INPUT_ACTIONS:receipt=self._input(action,target,value)
        elif action=='wait_for':return self._wait_for(target, value)
        elif action=='back':self.page.go_back(wait_until='domcontentloaded',timeout=15000)
        elif action=='forward':self.page.go_forward(wait_until='domcontentloaded',timeout=15000)
        elif action=='scroll':
            receipt = self._scroll(target,value)
        elif action=='reload':self.page.reload(wait_until='domcontentloaded',timeout=15000)
        elif action=='screenshot':
            from playwright.sync_api import Error as PlaywrightError
            page = self.page
            url, epoch = page.url, self.page_generations.get(page, 0)
            title = page.title()
            screenshot = page.screenshot(mask=[frame.locator(_MASKED) for frame in page.frames],
                                         mask_color='#243145', timeout=5000)
            try:
                outline = _heading_outline(page.aria_snapshot(mode='ai', timeout=4000),
                                           set(self._read_visible_text(page).splitlines()))
            except PlaywrightError:
                outline = {}
            if self.cancel.is_set():
                raise InterruptedError('Task stopped.')
            if page.is_closed() or page.url != url or self.page_generations.get(page, 0) != epoch:
                raise ValueError('The page navigated during capture. Inspect the current page again.')
            fingerprint = (page, url, title, hashlib.sha256(screenshot).digest(), outline)
            folder=self.project/'.talktoai-code/screenshots';folder.mkdir(parents=True,exist_ok=True)
            if self.last_capture and self.last_capture[0] == fingerprint and self.last_capture[1].is_file():
                path = self.last_capture[1]
                self.unchanged_captures += 1
            else:
                path=folder/('browser-'+uuid.uuid4().hex+'.png')
                path.write_bytes(screenshot)
                self.last_capture = (fingerprint, path)
                self.unchanged_captures = 0
            return json.dumps({'artifact':str(path),'type':'image','url':url,'browser':self.active_browser,
                               'title':title,'unchanged_captures':self.unchanged_captures,**outline})
        if self.cancel.is_set():raise InterruptedError('Task stopped.')
        try:
            result = self._after_action((target or value) if action=='inspect' else '')
        except InterruptedError:
            raise
        except Exception as exc:
            if not receipt or not receipt.get('input_delivered') or not (
                    isinstance(exc, (ValueError, RuntimeError, TimeoutError))
                    or type(exc).__module__.startswith('playwright.')):
                raise
            self.observed_page = None
            return json.dumps({**receipt, 'observation_error':'The page changed or closed after input.',
                               'next':'Inspect the intended tab. Do not repeat the delivered input.'})
        pending = self.pending_activations.get(self.page)
        if action=='inspect' or (action in ('fill','select','set_checked') and receipt and
                                 receipt.get('input_delivered') and receipt.get('observed')):
            self.pending_activations.pop(self.page,None)
        elif action=='click' and pending:
            # Unrelated changes on a live page, e.g. a timer or toast, cannot
            # establish that a submission completed. Require a deliberate check.
            receipt['next']='Click delivered. Check the result before any further action. Do not repeat the click.'
        if receipt is not None:
            return json.dumps({**json.loads(result), **receipt})
        return result

    def _after_action(self, query):
        if self.page.is_closed():
            self.observed_page=None
            if self.mode=='attach':
                self.page=None
                return json.dumps({'browser':self.active_browser,'mode':self.mode,'page_closed':True,'tabs':self._tabs()})
            pages=self._pages()
            self.page=pages[0] if pages else self.context.new_page()
        if self.page.url!='about:blank' and not web_url(self.page.url):
            self.observed_page=None
            raise ValueError('The browser navigated to a non-web page. List the tabs and select an HTTP or HTTPS page.')
        self.page.wait_for_load_state('domcontentloaded',timeout=8000)
        return self._observe(query)

    def _scroll(self, target, value):
        self._require_observation()
        direction = str(value or target).strip().lower()
        if direction not in ('up','down','top','bottom','left','right'):
            raise ValueError('Use up, down, top, bottom, left or right for scrolling.')
        element = self._target(target) if target and value else None
        try:
            self._require_observation()
            self.observed_page = None
            if element:
                result = element.evaluate(_SCROLL, direction)
            else:
                result = self.page.evaluate('direction=>('+_SCROLL+')(document,direction)',direction)
            if result is None:
                raise ValueError('No scrollable area found on this target. Inspect and choose a scrolling region or the page.')
            if not result['scrolled']:
                result['next'] = 'No movement. Change direction or inspect another region instead of repeating this scroll.'
            return result
        finally:
            if element:
                element.dispose()

    def _upload_partner_package(self, page, element):
        from playwright.sync_api import Error as PlaywrightError

        original = getattr(self, 'approved_partner_package', None)
        if original is None:
            raise PermissionError('Name one Store package in the current request before asking to upload it.')
        path = (self.project / original).resolve(strict=True)
        if not path.is_relative_to(self.project.resolve()) or not path.is_file():
            raise ValueError('Use a Store package inside the selected project.')
        if not re.fullmatch(r'\.(?:msix|appx)(?:bundle|upload)?', path.suffix, re.I):
            raise ValueError('Use an MSIX or APPX Store package.')
        if (urlsplit(page.url).netloc.lower() != 'partner.microsoft.com' or urlsplit(page.url).scheme != 'https'
                or not element.evaluate("el => el.ownerDocument.location.origin === 'https://partner.microsoft.com'")):
            raise PermissionError('Use the observed Packages page in Microsoft Partner Center.')
        expected = getattr(self, 'approved_partner_digest', '')
        if expected:
            from store_update import digest_file
            if self.package_staging is None:
                self.package_staging = tempfile.TemporaryDirectory(prefix='talktoai-store-', ignore_cleanup_errors=True)
            staged = Path(tempfile.mkdtemp(dir=self.package_staging.name)) / path.name
            with path.open('rb') as stream, staged.open('xb') as target:
                if digest_file(stream, self.cancel, copy_to=target) != expected:
                    raise ValueError('The Store package changed after review. Check its new version and SHA-256 before uploading.')
            path = staged
        self._require_observation()
        if element.evaluate("el => el.matches('input[type=file]')"):
            self._require_observation()
            element.set_input_files(str(path), timeout=3500)
        else:
            try:
                with page.expect_file_chooser(timeout=3500) as pending:
                    element.click(timeout=2500)
                chooser = pending.value
            except PlaywrightError:
                raise ValueError('The selected control did not open a file chooser. Inspect the current Packages page.') from None
            if not chooser.element.evaluate("el => el.ownerDocument.location.origin === 'https://partner.microsoft.com'"):
                raise PermissionError('The file chooser belongs to a different site.')
            self._require_observation()
            chooser.set_files(str(path), timeout=3500)

    def _click_and_wait(self,target,value):
        """Issue one click only. A failed observation must not repeat a submission."""
        expected=' '.join(str(value or '').split())
        if not 0<len(expected)<=250:
            raise ValueError('Provide the exact expected visible result before clicking.')
        self._require_observation()
        if expected.casefold() in self.observed_labels:
            raise ValueError('The expected result was already visible. No click sent. Inspect or choose a distinct result.')
        report={'input_delivered':True,'observed':False,'expected':expected}
        try:
            self._input('click',target,'',expected)
        except _MultiplePopups as exc:
            report['next']=str(exc)+' Do not click again.'
            return json.dumps(report)
        try:
            report.update(json.loads(self._wait_for(expected,5,stable=True)))
        except InterruptedError:
            raise
        except Exception as exc:
            if not isinstance(exc,(ValueError,RuntimeError,TimeoutError)) and not type(exc).__module__.startswith('playwright.'):
                raise
            self.observed_page=None
            report['observation_error']='The page closed or changed while checking the result.'
        if not report['observed']:
            report['next']='Click already sent. Inspect the tab or use wait_for. Do not click again.'
        return json.dumps(report)

    def _visible_result(self, expected):
        """Probe the live page, independently of the display/filter budget."""
        frames = self.page.frames
        if len(frames)>24:
            return None
        needle = re.compile(r'^\s*'+r'\s+'.join(map(re.escape, expected.split()))+r'\s*$', re.I)
        for frame in frames:
            if self.cancel.is_set():
                raise InterruptedError('Task stopped.')
            if frame.url not in ('about:blank', 'about:srcdoc') and not web_url(frame.url):
                return None
            if frame is not self.page.main_frame:
                parent = frame.frame_element()
                try:
                    if not parent.is_visible():
                        continue
                finally:
                    parent.dispose()
            if frame.get_by_text(needle).evaluate_all("""nodes => nodes.some(el => {
              if (el.closest('input,textarea,select,[contenteditable],[role=textbox],[role=searchbox],[hidden],[aria-hidden=true]'))
                return false;
              return el.getClientRects().length > 0 && getComputedStyle(el).visibility==='visible' &&
                (!el.checkVisibility || el.checkVisibility({opacityProperty:true,visibilityProperty:true}));
            })"""):
                return True
        return False

    def _before_click(self, expected):
        raw = self.page.aria_snapshot(mode='ai', timeout=4000)
        if len(raw)>_MAX_SNAPSHOT:
            raise ValueError('The page is too large to check the baseline. No click sent. Inspect the intended control.')
        names = (node[2] for node in _tree_nodes(raw, set()))
        present = (any(' '.join(name.split()).casefold() == expected.casefold() for name in names)
                   or self._visible_result(expected))
        if present is None:
            raise ValueError('Could not inspect every frame before clicking. No click sent.')
        if present:
            raise ValueError('The expected result was already visible. No click sent. Choose a distinct result.')

    def _wait_for(self, target, value, *, stable=False):
        expected = ' '.join(str(target).split())
        try:
            seconds = float(value or 5)
        except (TypeError, ValueError):
            raise ValueError('Use a timeout from 0 to 10 seconds.') from None
        if not expected or len(expected) > 250 or not 0 <= seconds <= 10:
            raise ValueError('Use exact visible text up to 250 characters and a timeout from 0 to 10 seconds.')
        page = self.page
        deadline = time.monotonic() + seconds
        previous = None
        while True:
            if self.cancel.is_set():
                raise InterruptedError('Task stopped.')
            if page.is_closed():
                raise ValueError('The selected page closed during the wait. List tabs before resuming.')
            result = json.loads(self._observe())
            # Check bounded rendered text and independently exposed accessible names.
            matched = (expected.casefold() in self.observed_labels or
                       self._visible_result(expected) is True)
            self._require_observation()
            generation = self.page_generations.get(page,0)
            confirmed = matched and (not stable or previous == generation)
            if confirmed or time.monotonic() >= deadline:
                result.update(observed=confirmed, expected=expected)
                if stable:
                    result['stable'] = confirmed
                return json.dumps(result)
            previous = generation if matched else None
            page.wait_for_timeout(200)

    def _configure_page(self,page):
        if page in self.page_generations:return
        self.page_generations[page]=0
        self.page_errors[page]=deque(maxlen=4)
        page.set_default_timeout(8000)
        # Keep diagnostics scoped to this tab without serializing exception
        # payloads, which can contain form values or private page data.
        page.on('pageerror',lambda _error:self.page_errors.get(page, deque()).append('Page script reported an error.'))
        def changed(_frame):
            if page in self.page_generations:
                self.page_generations[page]+=1
            if self.observed_page is page:
                self.observed_page=None
        page.on('framenavigated',changed)
        page.on('frameattached',changed)
        page.on('framedetached',changed)
        def closed():
            changed(None)
            self.page_generations.pop(page,None);self.page_errors.pop(page,None)
            self.pending_activations.pop(page,None)
        page.on('close',lambda _page:closed())

    def _target(self, target):
        target=str(target).strip()
        if target.startswith('[ref=') and target.endswith(']'):
            target=target[5:-1]
        record = self.observed_refs.get(target)
        if not record:
            matches=[entry for entry in self.observed_refs.values() if target and entry[2]==target]
            count=self.observed_counts.get(target,0)
            if count>1:
                raise ValueError(f'Observed name matches {count} visible controls. Use the intended control’s ref ID.')
            if not matches:
                raise ValueError('Use a ref ID or exact control name from the latest browser inspection. Inspect with a name or role filter to find more.')
            record=matches[0]
            # A second control may have appeared since inspection, including
            # outside the small model-facing snapshot. Never guess by name.
            raw = self.page.aria_snapshot(mode='ai', timeout=4000)
            if self.tree_incomplete or len(raw)>_MAX_SNAPSHOT:
                raise ValueError('The page is too large to check unique names. Inspect and use the intended ref ID.')
            fresh = [node[0] for node in _tree_nodes(raw, {target}) if node[2]==target]
            if len(fresh)>1:
                raise ValueError('The observed name is now ambiguous. Inspect and use the intended ref ID.')
            if fresh != [record[0]]:
                raise ValueError('The observed browser control changed or was replaced. Inspect again before acting.')
        raw_ref, role, name, name_is_text = record
        # Playwright 1.63 exposes this selector engine. Newer versions expose
        # the same frame-scoped reference through the public get_by_ref API.
        get_by_ref=getattr(self.page,'get_by_ref',None)
        locator=get_by_ref(raw_ref) if get_by_ref else self.page.locator('aria-ref='+raw_ref)
        if name:
            match=(self.page.get_by_text(name,exact=True) if name_is_text else
                   self.page.get_by_role(role,name=name,exact=True))
            locator=locator.and_(match)
        locator=locator.filter(visible=True)
        if locator.count()!=1:
            raise ValueError('The observed browser control moved, changed or was replaced. Inspect again before acting.')
        self.resolved_ref = raw_ref
        return locator.element_handle(timeout=2500)

    def _activation_key(self, action, target, value, element):
        """Recognise a repeat even when a new snapshot supplied a new public ref."""
        key = str(value or target).split('+')[-1] if action == 'press' else ''
        if key == 'NumpadEnter':
            key = 'Enter'
        if key == ' ':
            key = 'Space'
        if action != 'click' and not (action == 'press' and key in ('Enter','Space')):
            return None
        if element:
            form = element.evaluate(_FORM_SUBMIT, key)
        else:
            # Focus can remain inside an iframe or shadow root. A global Enter
            # after a pending click is ambiguous even if focus moved since then.
            if self.page in self.pending_activations:
                return self.pending_activations[self.page]
            form = None
            for frame in self.page.frames:
                form = frame.evaluate('key=>('+_FORM_SUBMIT+')(('+_ACTIVE+')(),key)', key)
                if form is not None:
                    break
        if form is not None:
            return ('form',self.page.url,form)
        if element:
            # A framework can replace the same button with a new DOM node.
            # Keep its observed role and label as well as the exact raw ref.
            label = next(((role, name) for ref,role,name,_ in self.observed_refs.values()
                          if ref == self.resolved_ref and name), None)
            return ('control',self.page.url,self.resolved_ref,label)
        return None

    @staticmethod
    def _same_activation(previous, current):
        if previous == current:
            return True
        if not previous or previous[0] != 'control' or previous[:2] != current[:2]:
            return False
        return previous[2] == current[2] or (previous[3] is not None and previous[3] == current[3])

    def _stable_readback(self, page, compare):
        """A form can revert after its input event. Probe the same element only."""
        from playwright.sync_api import Error as PlaywrightError
        def probe():
            if self.cancel.is_set():
                raise InterruptedError('Task stopped.')
            return None if page.is_closed() else compare()
        try:
            return stable_readback(probe, lambda: page.wait_for_timeout(150))
        except PlaywrightError:
            return None

    def _input(self,action,target,value,expected=''):
        from playwright.sync_api import Error as PlaywrightError
        self._require_observation()
        page=self.page
        element = self._target(target) if action != 'press' or value else None
        opened=[]
        receipt=None
        try:
            expects_popup = action == 'click' and element.evaluate("""el => {
                const link = el.closest('a[href],area[href]');
                return !!link && (link.getAttribute('target') ||
                    link.ownerDocument.querySelector('base[target]')?.target || '').toLowerCase() === '_blank';
            }""")
            protected = False
            if element and action in ('fill','press'):
                protected = element.evaluate(_PROTECTED)
            elif action=='press':
                protected = any(frame.evaluate('()=>('+_PROTECTED+')(('+_ACTIVE+')())') for frame in page.frames)
            if protected:
                raise ValueError('The password field or verification-code field requires user input.')
            if expected:
                self._before_click(expected)
            if action=='select':
                unique = element.evaluate("""(el,label)=>el.matches('select') &&
                    Array.from(el.options).filter(option=>option.label===label).length===1""",value)
                if not unique:
                    raise ValueError('Select needs a native list with one exact matching option label. Inspect its choices first.')
            activation = self._activation_key(action, target, value, element)
            if activation and self._same_activation(self.pending_activations.get(page),activation):
                raise ValueError('A previous activation may still be pending. No second input sent. Use wait_for or inspect the result before continuing.')
            self._require_observation()
            if action != 'upload_package':
                self.observed_page = None
            def on_popup(popup):
                opened.append(popup)
            provisional = 0
            arrivals = 0
            def on_request(request):
                nonlocal provisional
                if request.is_navigation_request() and request.redirected_from is None:
                    try:
                        request.frame
                    except PlaywrightError:
                        # A new window's first request can precede its Playwright frame.
                        provisional += 1
            def on_page(_page):
                nonlocal arrivals
                arrivals += 1
            page.on('popup',on_popup)
            self.context.on('request', on_request)
            self.context.on('page', on_page)
            try:
                if self.cancel.is_set():
                    raise InterruptedError('Task stopped before browser input.')
                if activation:
                    self.pending_activations[page] = activation
                if action=='press':
                    if element:
                        element.press(value, timeout=2500)
                    else:
                        page.keyboard.press(target)
                elif action=='fill':element.fill(value,timeout=2500)
                elif action=='select':element.select_option(label=value, timeout=2500)
                elif action=='set_checked':
                    choice=str(value).strip().lower()
                    before=element.evaluate(_CHECK_STATE)
                    if choice not in ('on','off') or before is None:
                        raise ValueError('Use on or off with a checkbox or switch in a known state.')
                    if not element.is_enabled() or not element.is_visible():
                        raise ValueError('The checkbox is disabled or hidden. Inspect the page again.')
                    desired=choice=='on'
                    native = element.evaluate("el=>el.matches('input[type=checkbox]')")
                    # An ARIA switch click reverses the current state. Recheck
                    # after the visibility probes, including for no-op requests.
                    delivered = checkbox_change(before, element.evaluate(_CHECK_STATE), desired)
                    if delivered:
                        if self.cancel.is_set():
                            raise InterruptedError('Task stopped before browser input.')
                        try:
                            if native:
                                element.set_checked(desired,timeout=2500)
                            else:
                                element.click(timeout=2500)
                        except PlaywrightError as exc:
                            # Some forms undo a change in their event handler.
                            # Observe the result below without clicking a second time.
                            if 'did not change its state' not in str(exc):
                                raise
                elif action=='upload_package':self._upload_partner_package(page, element)
                else:
                    opener = page.opener()
                    try:
                        element.click(timeout=2500)
                    except PlaywrightError:
                        # A popup can close itself before Playwright reports the click.
                        # Observe its surviving opener without repeating any input.
                        if not page.is_closed() or opener not in self._pages():
                            raise
                        self.page = opener
                if not page.is_closed() and not self.cancel.is_set():
                    page.wait_for_timeout(60)
                if action in ('fill','select'):
                    # Verify the original control, not a replacement with a
                    # similar name. Only return a comparison, never its value.
                    def matches_value():
                        return element.evaluate("""(el, args) => {
                            if (!el.isConnected || el.type === 'password') return null;
                            if (args.select) return el.selectedOptions?.length === 1 &&
                                el.selectedOptions[0].label === args.value;
                            const actual = el.isContentEditable ? el.innerText : el.value;
                            return typeof actual === 'string' ? actual.replace(/\\r\\n/g, '\\n') === args.value : null;
                        }""", {'select':action=='select','value':str(value).replace('\r\n','\n')})
                    verified=self._stable_readback(page,matches_value)
                    receipt={'input_delivered':True,'observed':verified is True,
                             'text_verified' if action=='fill' else 'selection_verified':verified}
                    if verified is not True:
                        receipt['next']='Inspect the field before continuing. The requested value was not confirmed.'
                if action=='set_checked':
                    def matches_state():
                        state=element.evaluate(_CHECK_STATE)
                        return None if state is None else state is desired
                    verified=self._stable_readback(page,matches_state)
                    receipt={'input_delivered':delivered,'observed':verified is True,
                             'requested':choice,'changed':delivered and verified is True}
                    if verified is not True:
                        receipt['next']='State not confirmed. Inspect the control before continuing.'
                if action in ('click','press'):
                    receipt={'input_delivered':True}
                # First responses can arrive in different orders. Wait for outstanding
                # new pages, then select exclusively from this tab's own popup events.
                deadline = time.monotonic() + 8
                while (arrivals < provisional or (expects_popup and not opened)):
                    if self.cancel.is_set() or page.is_closed() or time.monotonic() >= deadline:
                        break
                    page.wait_for_timeout(80)
            finally:
                self.context.remove_listener('request', on_request)
                self.context.remove_listener('page', on_page)
                page.remove_listener('popup',on_popup)
        finally:
            self.observed_page = None
            if element:
                try:element.dispose()
                except Exception as exc:
                    if not type(exc).__module__.startswith('playwright.'):raise
        live_popups=[popup for popup in opened if not popup.is_closed()
                     and (popup.url=='about:blank' or web_url(popup.url))]
        if len(live_popups)>1:
            raise _MultiplePopups('The action opened multiple browser pages. List the tabs and select the intended page.')
        if live_popups:
            self.page=live_popups[0]
        return receipt

    def search_snippets(self):
        """Read titles and snippets from the search result cards in this isolated session."""
        selectors = {
            'duckduckgo': ('.result', '.result__a', '.result__snippet'),
            'bing': ('li.b_algo', 'h2 a', '.b_caption p, .b_lineclamp2, p'),
            'google': ('div.MjjYud', 'h3', 'div.VwiC3b'),
            'brave': ('div.snippet', '.heading-serpresult, .search-snippet-title, .title', '.snippet-description, .generic-snippet'),
        }
        if self.mode != 'headless' or self.page is None or self.active_search not in selectors:
            return {}
        cards, title, snippet = selectors[self.active_search]
        rows = self.page.locator(cards).evaluate_all("""(cards, sel) => cards.slice(0, 12).map(card => {
          const text = selector => (card.querySelector(selector)?.innerText || '').trim().replace(/\\s+/g, ' ');
          return [text(sel[0]).slice(0, 200), text(sel[1]).slice(0, 450)];
        })""", [title, snippet])
        return {title: snippet for title, snippet in rows if title and snippet}

    def _links(self):
        links=self.page.locator('a[href]').evaluate_all("nodes => nodes.filter(a => (a.textContent || '').trim() && /^https?:/.test(a.href)).slice(0,100).map(a => ({title:(a.textContent || '').trim().slice(0,200),url:a.href}))")
        for link in links:
            parsed=urlsplit(link['url'])
            if parsed.hostname in ('duckduckgo.com','www.duckduckgo.com') and parsed.path.startswith('/l/'):
                original=parse_qs(parsed.query).get('uddg',[''])[0]
                if urlsplit(original).scheme in ('http','https'):
                    link['url']=original
            elif parsed.hostname in ('google.com','www.google.com') and parsed.path=='/url':
                original=parse_qs(parsed.query).get('q',[''])[0]
                if urlsplit(original).scheme in ('http','https'):
                    link['url']=original
            elif parsed.hostname in ('bing.com','www.bing.com') and parsed.path.startswith('/ck/a'):
                encoded=parse_qs(parsed.query).get('u',[''])[0]
                if encoded.startswith('a1'):
                    try:
                        original=base64.urlsafe_b64decode(encoded[2:]+'='*(-len(encoded[2:])%4)).decode('utf-8')
                        if urlsplit(original).scheme in ('http','https'):
                            link['url']=original
                    except (ValueError,UnicodeError):
                        pass
        return links

    def close(self):
        if self.profile_root is not None and self.context is not None and self.mode != 'attach':
            try:self.context.close()
            except Exception:pass
        if self.browser and self.mode!='attach':
            try:self.browser.close()
            except Exception:pass
        if self.runtime:
            try:self.runtime.stop()
            except Exception:pass
        self.runtime=None;self.browser=None;self.page=None;self.context=None;self.observed_page=None
        self.observed_refs.clear();self.page_generations.clear();self.page_errors.clear()
        self.pending_activations.clear()
        self.tab_ids.clear()
        if self.package_staging is not None:
            self.package_staging.cleanup()
            self.package_staging = None
        self.last_capture = None
        self.unchanged_captures = 0
