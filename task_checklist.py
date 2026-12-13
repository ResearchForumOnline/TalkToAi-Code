"""Local conversation checklists. Checking an item never runs the item."""
import re
from pathlib import Path

from agent_workflow import check_evidence, normalize_plan
from chat_intent import request_body, requests_tool_continuation


_NOUN = r'(?:to[\s-]?do(?:\s+list)?|check\s?list|list of (?:things (?:i |we )?(?:need )?)?to[\s-]?do)'
_ORDINALS = 'one two three four five six seven eight nine ten'.split()
_ACTION = r'(?:build|create|make|write|implement|update|fix|edit|design|draw|render|inspect|investigate|research|review|compare|test|verify|check|run|open|send|publish|deploy|save|export|download|install|add|remove|clean|document|plan|pack(?:age)?|collect|buy|book|call|email|pick|finish|prepare)'
_SENTENCE = re.compile(r'[.!?]\s+(?:(?:then|also|after that)[, ]+\s*)?(?='+_ACTION+r'\b)',re.I)
_SPLIT = re.compile(r'(?:[,;]\s*|\s+)(?:and\s+)?then\s+|;\s*|\n+|'
                    r',?\s+(?:and\s+)(?=' + _ACTION + r'\b)|,\s*(?=' + _ACTION + r'\b)', re.I)


def command(text):
    if not isinstance(text, str) or len(text) > 4000:
        return None
    body = request_body(text).strip().rstrip(' .!?')
    body = re.sub(r'[ ,]+(?:please|sir)$', '', body, flags=re.I).strip()
    body = re.sub(r'^(?:can you |could you |please )+', '', body, flags=re.I)
    prefix = r'(?:(?:a|an|the|my|our|current|task|new)\s+)*'
    add = re.fullmatch(r'add\s+(.+?)\s+to\s+'+prefix+_NOUN,body,re.I)
    if add:
        return 'add',add[1].strip()
    if re.fullmatch(r"(?:what(?:'s| is) next|next item)(?: on| in) "+prefix+_NOUN,body.replace('’',"'"),re.I):
        return 'next',''
    match = re.fullmatch(r'(?:make|create|write|give|build|draft)(?:\s+me)?\s+' + prefix + _NOUN
                         + r'(?:\s+for\s+(?:this|the current) (?:task|project))?'
                         + r'(?:(?:\s*[:\n]\s*|\s+(?:with|for)\s+)(.+))?', body, re.I | re.S)
    if match:
        return 'create', (match[1] or '').strip()
    if re.fullmatch(r'(?:(?:show|display|open|list|read)(?:\s+me)?\s+)?' + prefix + _NOUN
                    + r'(?:\s+(?:for\s+)?(?:this|the current) (?:task|project))?', body, re.I):
        return 'show', ''
    if re.match(r'(?:mark|set|check off|tick off|uncheck|untick|unmark)\s',body,re.I):
        body = re.sub(r'\b('+'|'.join(_ORDINALS)+r')\b',
                      lambda m:str(1+_ORDINALS.index(m[1].lower())),body,flags=re.I)
    match = re.fullmatch(r'(?:mark|set)\s+(?:(?:to[\s-]?do|item|number|step|task)\s+)*#?(\d{1,2})'
                         r'\s+(?:as\s+)?(done|complete[d]?|pending|incomplete|undone|to[\s-]?do)', body, re.I)
    if match:
        return ('done' if match[2].lower() in ('done','complete','completed') else 'undo'), int(match[1])
    match = re.fullmatch(r'(check off|tick off|uncheck|untick|unmark)\s+(?:(?:item|step|task|number)\s+)?#?(\d{1,2})', body, re.I)
    if match:
        return ('undo' if match[1].lower().startswith('un') else 'done'), int(match[2])
    return None


def call_command(task, text):
    """Short spoken references only mean checklist commands with a list in view."""
    result = command(text)
    if result or not saved(task):
        return result
    body = text.strip(' .?!').casefold().replace('’',"'")
    if re.fullmatch(r"(?:what(?:'s| is) next|next item)(?: on (?:the|my|our) list)?",body):
        return 'next',''
    if re.fullmatch(r'(?:read|show)(?: me)? (?:the|my|our) list',body):
        return 'show',''
    words = 'first second third fourth fifth sixth seventh eighth ninth tenth'.split()
    match = re.fullmatch(r'(mark|check off|tick off|uncheck|untick) (?:the )?('+'|'.join(words)
                         +r') (?:one|item|task|step)(?: (?:as )?(done|complete|pending|incomplete))?',body)
    if match and (match[1]!='mark' or match[3]):
        undo = match[1].startswith('un') or match[3] in ('pending','incomplete')
        return ('undo' if undo else 'done'), words.index(match[2])+1
    if body.startswith('add ') and body.endswith(' list'):
        return command(text.strip(' .?!')[:-4]+'to-do list')
    return None


def _items(text, explicit=False):
    text = _SENTENCE.sub('; ',text)
    raw = re.split(r'[,\n;]+|\s+and\s+(?=' + _ACTION + r'\b)', text, flags=re.I) if explicit else _SPLIT.split(text)
    items = []
    for item in raw:
        title = re.sub(r'^(?:(?:[-*•]|\d{1,2}[.)])\s*|(?:and|then)\s+)', '', item.strip(), flags=re.I)
        if title and title.casefold() not in {entry.casefold() for entry in items}:
            items.append(title)
    return items


def _project(task):
    return str(Path(task['project']).resolve())


def _bucket(task):
    return task.get('checklists', {}).get(_project(task), {})


def saved(task):
    bucket = _bucket(task)
    return bucket.get('manual') or bucket.get('work')


def restore_call(project, rows=None):
    """Restore a list as data only, scoped to this conversation."""
    task = {'project':str(project), 'messages':[]}
    if not isinstance(rows,list) or not 1 <= len(rows) <= 10:
        return task
    steps = []
    for row in rows:
        if (not isinstance(row,dict) or not isinstance(row.get('step'),str)
                or not 1 <= len(row['step'].strip()) <= 180):
            return task
        item = _step(row['step'].strip())
        if row.get('status')=='completed':
            item.update(status='completed',basis='user')
        steps.append(item)
    _save(task,'manual',{'objective':'My to-do list','steps':steps})
    return task


def call_plan(task, brief):
    """Recognise a multi-part work request, leaving existing caller lists alone."""
    if saved(task):
        return
    body = request_body(brief)
    if not re.match(_ACTION+r'\b',body,re.I):
        return
    try:
        entries=_steps(body)
    except ValueError:
        return
    if len(entries)>1 and all(re.match(_ACTION+r'\b',s['step'],re.I) for s in entries):
        return _save(task,'manual',{'objective':'My to-do list','steps':entries})


def call_answer(task,request,history):
    task['messages']=history
    try:
        plan=apply(task,request)
    except ValueError as exc:
        return str(exc)
    rows=plan['steps']
    if request[0]=='next':
        return 'Next up, '+rows[0]['step'] if rows else plan['objective']
    complete=sum(s['status']=='completed' for s in rows)
    return (f'{complete} of {len(rows)} checked off. ' +
            ' '.join(f"{n}. {s['step']}"+(' (done)' if s['status']=='completed' else '')+'.'
                     for n,s in enumerate(rows,1)))


def _save(task, slot, plan):
    task.setdefault('checklists', {}).setdefault(_project(task), {})[slot] = plan
    return plan


def _objective(task):
    messages = task.get('messages', [])
    start = task.get('checklist_history_start', 0)
    for index in range(len(messages)-1, start-1, -1):
        message = messages[index]
        if message.get('role') != 'user' or message.get('source') == 'app' or message.get('_automation_nudge'):
            continue
        content = message.get('typed_content', message.get('content'))
        if not isinstance(content, str):
            continue
        text = content.strip()
        body = request_body(text)
        if (not text or command(text) or requests_tool_continuation(text)
                or re.fullmatch(r'(?:ok(?:ay)?|thanks?|thank you|sir|hello|hi|nice|great|yes|please|good|work|amazing|of course|you)[\s,!.]*(?:(?:sir|work|thanks?|you)[\s,!.]*)*', body, re.I)):
            continue
        if (re.match(_ACTION + r'\b', body, re.I) or len(_items(body)) > 1
                or re.match(r'(?:i (?:need|want)|help me|organize|organise|organizing|organising)\b', body, re.I)):
            return index, body
        # A substantive change of topic ends the search for a previous objective.
        return index, ''
    return -1, ''


def _step(text, watch=''):
    return {'step': text, 'status': 'pending', 'watch': watch}


def _steps(text, explicit=False):
    if explicit:
        text = re.sub(r'\s+(?:and\s+)?then\s+(?='+_ACTION+r'\b)', '; ', text, flags=re.I)
    titles = _items(text, explicit)
    if len(titles) > 10 or any(len(title) > 180 for title in titles):
        raise ValueError('Use up to ten items, each under 181 characters. Split longer tasks into a second checklist.')
    return [_step(title) for title in titles]


def begin(task, brief, *, scene=False):
    """Start a fresh observation window for this request. User-created lists stay saved."""
    try:
        steps = _steps(request_body(brief))
    except ValueError:
        steps = []
    if scene:
        steps = [_step('Save the requested 3D scene', 'scene'), _step('Verify the saved scene geometry', 'geometry')] + steps[1:9]
    elif len(steps) < 2:
        return None
    for item in steps:
        target = re.fullmatch(r'(?:run|execute)\s+(?:(?:the|project|automated)\s+)*(tests?|checks?)[.! ]*',
                              item['step'], re.I)
        if target:
            item['watch'] = 'tests' if target[1].lower().startswith('test') else 'checks'
    index, _ = _objective(task)
    return _save(task, 'work', {'objective': brief[:400], 'anchor': index, 'steps': steps})


def _from_current(task, goal):
    index, objective = _objective(task)
    work = _bucket(task).get('work')
    goal_position = task.get('checklist_goal_position', -1)
    if goal and (goal_position > index or index < 0 or goal['objective'].casefold() == objective.casefold()):
        return {'objective': goal['objective'], 'steps': [
            {'step': entry['text'], 'status': {'met':'completed','blocked':'blocked'}.get(entry['status'],'pending'),
             'basis': 'reported'} for entry in goal['criteria']]}
    if work and (work.get('anchor') == index or not objective):
        return work
    # A model plan belongs to the request that produced it. Keep its attribution.
    if task.get('checklist_plan_context') == [_project(task), index]:
        plan = normalize_plan(task['plan']['steps'], task['plan'].get('explanation',''))
        return {'objective': objective, 'steps': [dict(item, basis='reported') for item in plan['steps']]}
    if objective:
        return {'objective': objective, 'steps': _steps(objective)}
    return None


def note_model_plan(task):
    task['checklist_plan_context'] = [_project(task), _objective(task)[0]]


def selected(task, goal=None):
    return _bucket(task).get('manual') or _from_current(task, goal)


def apply(task, request, goal=None):
    operation, argument = request
    if operation=='add':
        plan = selected(task, goal)
        entries = [dict(item) for item in plan['steps']] if plan else []
        names = {item['step'].casefold() for item in entries}
        entries.extend(step for step in _steps(argument,True) if step['step'].casefold() not in names)
        if not entries or len(entries)>10:
            raise ValueError('Keep each list to one to ten items.')
        return _save(task,'manual',{'objective':'My to-do list','steps':entries})
    if operation == 'create' and argument:
        entries = _steps(argument, explicit=True)
        if not entries:
            raise ValueError('Give me the items you want on the list.')
        return _save(task, 'manual', {'objective': 'My to-do list', 'steps': entries})
    plan = (_from_current(task, goal) or selected(task, goal)) if operation == 'create' else selected(task, goal)
    if not plan or not plan['steps']:
        raise ValueError('What would you like to get done? For example, “Make a to-do list: sketch the scene, add lighting, export the model”.')
    if operation=='next':
        pending = next((step for step in plan['steps'] if step['status']!='completed'),None)
        return {'objective':'Next item' if pending else 'Everything on this list is checked off.',
                'steps':[pending] if pending else []}
    if operation in ('done','undo'):
        if not 1 <= argument <= len(plan['steps']):
            raise ValueError(f'Choose an item from 1 to {len(plan["steps"])}.')
        item = plan['steps'][argument - 1]
        item.update(status='completed' if operation == 'done' else 'pending', basis='user')
        item.pop('evidence', None)
    if plan is not _bucket(task).get('work') and plan is not _bucket(task).get('manual'):
        _save(task, 'manual' if operation in ('done','undo') else 'work', dict(plan, anchor=_objective(task)[0]))
    return plan


def observe(plan, verification, artifacts, checked=False):
    """Earn scene checks only when this run registered the precise file named by the verifier."""
    if not plan:
        return
    status = verification.get('status')
    primary = verification.get('primary_output') or {}
    digest, name = primary.get('sha256'), primary.get('name')
    scene = bool(name and digest and (name, digest) in artifacts)
    for item in plan['steps']:
        watch = item.get('watch')
        if not watch or item.get('basis') == 'user':
            continue
        if status == 'passed' and ((watch in ('scene','geometry') and scene)
                                  or (watch == 'checks' and checked and not primary)):
            item.update(status='completed', basis='observed', evidence=name or verification.get('summary','')[:160])
        elif watch in ('checks','tests') and (checked or status == 'stale') and status in ('stale','failed','unverified'):
            item.update(status='blocked' if status == 'failed' else 'pending', basis='observed',
                        evidence=verification.get('summary','')[:160])


def observe_test_output(plan, output):
    """A syntax check alone cannot satisfy a request to run tests."""
    count = re.search(r'(?m)^(?:Ran ([1-9]\d*) tests?\b|.*?\b([1-9]\d*) passed(?:,| in\b)|# pass ([1-9]\d*)\s*$)', output)
    if count and check_evidence(output)['status'] == 'passed':
        number = next(value for value in count.groups() if value)
        for item in plan['steps']:
            if item.get('watch') == 'tests' and item.get('basis') != 'user':
                item.update(status='completed', basis='observed', evidence=f'{number} test(s) reported by the project check.')


def line(item):
    label = {'pending':'To do', 'completed':'Done', 'in_progress':'Working', 'blocked':'Blocked'}[item['status']]
    basis = {'reported':'agent-reported', 'observed':'app check', 'user':'marked by you'}.get(item.get('basis'))
    return f'{label} ({basis}) · {item["step"]}' if basis else f'{label} · {item["step"]}'


def readout(plan):
    # Literal text prevents filenames or user-written items from becoming external hyperlinks.
    rows = [plan['objective']] if plan.get('objective') else []
    rows.extend(f'{n}. {line(item)}' + (f' — {item["evidence"]}' if item.get('evidence') else '')
                for n, item in enumerate(plan['steps'], 1))
    body = '\n'.join(rows)
    fence = chr(96) * max(3, 1 + max((len(m[0]) for m in re.finditer(chr(96) + '+', body)), default=0))
    return '**To-do list**\n\n' + fence + 'text\n' + body + '\n' + fence
