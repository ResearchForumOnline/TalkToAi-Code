"""Parse explicit setup requests before a model, web search, or tool run."""
import re

from chat_intent import request_body

_GH_SECRET = re.compile(r'(?<![a-z0-9])(?:github_pat_|gh[pousr]_)[a-zA-Z0-9_]{12,}', re.I)
_AI_SECRET = re.compile(r'(?<![a-z0-9])sk-(?:(?:proj|svcacct|admin)-)?[A-Za-z0-9_-]{18,}')
_NAMED_SECRET = re.compile(
    r'\b(github|gh|ionq|openai|open ai)[ _-]*(?:personal[ _-]*access[ _-]*)?(?:api[ _-]*)?'
    r'(?:key|token|pat)\s*(?:[=:]|is\b)?\s*["' + "'" + r']?[\w./+=-]{12,}', re.I)
_SETUP = r'(?:connect|configure|link|set ?up|add|enable|sign ?in|log ?in|switch to|use)'
_ASTRA = r'(?:(?:open ?ai|gpt)[ -]*)?(?:gpt[ -]*)?6[.]3(?:[ -]*astra)?|(?:open ?ai )?astra(?:[ -]*6[.]3)?'


def pasted_secret(text):
    if _GH_SECRET.search(text):
        return 'github'
    if _AI_SECRET.search(text):
        return 'openai'
    match = _NAMED_SECRET.search(text)
    if match:
        return {'gh':'github','open ai':'openai'}.get(match[1].lower(),match[1].lower())
    return ''


def private_draft(text):
    return '' if pasted_secret(text) else text


def request(text, *, call=False):
    """Return a local surface and optional action. Never analyse a pasted token here."""
    if not text or len(text)>500:
        return
    body=request_body(text).strip().casefold().rstrip(' .?!')
    body=re.sub(r'^(?:hi |hello |hey |(?:agent )?zero[, ]+|sir[, ]+|please |can you |could you |would you |help me )+', '',body)
    body=re.sub(r'[, ]+(?:(?:for me|please|sir)[, ]*)+$','',body)
    body=' '.join(body.split())
    if re.fullmatch(r'(?:show|open|manage|find|check) (?:my |the )?(?:connections|connectors|integrations)(?: menu| settings)?',body):
        return 'github',''
    if re.fullmatch(r'(?:open|go to|visit) (?:my )?github(?:[.]com)?(?: settings)? (?:and |to )?(?:get|make|generate|create|obtain)(?: me)? (?:a |my |the )?(?:github )?(?:api |personal access )?(?:key|token)(?: and (?:set ?up|set it up|connect)(?: for me)?)?',body):
        return 'github','token'
    if re.fullmatch(r'connect (?:to )?(?:my )?github(?: account)? and set (?:it|this) up',body):
        return 'github','' if call else 'signin'
    if re.fullmatch(r'(?:choose|pick|browse|find|search|open) (?:from )?(?:(?:a|my|the) )?github (?:repos?|repositories|repository|projects?|repo picker)',body):
        return 'github','browse'
    if re.fullmatch(r'(?:how (?:do i|can i|to) |help (?:me )?(?:to )?)?(?:get|create|add|use|enter|generate|connect|set up|paste|find|make|obtain|show|open)(?: me)? (?:my |a |an |the )?(?:fine.grained )?github (?:personal access |api )?(?:token|key|pat)(?: and (?:set it up|connect))?',body):
        return 'github','token'
    if re.fullmatch(r'(?:how (?:do i|can i|to) |please help me )?'+_SETUP+r'(?: me)?(?: to| with)?(?: my| an?| the)? github(?: account| connection| integration)?(?: (?:with|using) (?:a |my )?(?:token|key|pat))?',body):
        if body.endswith(('token','key','pat')):
            return 'github','token'
        if call or body.startswith(('how ','please help','add ','enable ','use ')):
            return 'github',''
        return 'github','signin'
    if re.fullmatch(r'(?:am i connected to github|check (?:my )?github (?:sign.in|connection|account access)|github (?:settings|connection status))', body):
        return 'github','check'
    if re.fullmatch(r'(?:how (?:do i|can i|to) )?(?:'+_SETUP+r'|open|check|test|get)(?: me)?(?: to| with)?(?: my| an?| the)? (?:open ?ai(?: api)?(?: key)?|'+_ASTRA+r')(?: (?:api|model|access|settings|api key|in chat))?',body):
        return 'openai',''
    body=body.replace('ion q','ionq')
    if re.fullmatch(r'check (?:my )?ionq (?:api(?: key)?|connection|access)',body):
        return 'ionq','status' if body.endswith('api') else ''
    if re.fullmatch(r'(?:how (?:do i|can i|to) )?(?:'+_SETUP+r'|open|get|manage|test)(?: to)?(?: my| an?| the)? ionq(?: quantum cloud| dashboard| settings| api| key| api key)?(?: (?:for|in|to) quantum zero)?',body):
        return 'ionq',''
    if re.fullmatch(r'(?:show|list|check|refresh|open|get)(?: me)?(?: my| the)?(?: recent| latest)? ionq jobs?(?: history)?',body):
        return 'ionq','jobs'
    if re.fullmatch(r'(?:[a-z]+ )?(?:live )?ionq (?:backend |hardware |system )?(?:status|telemetry)|(?:is )?ionq (?:online|available|working|up)',body) and not body.startswith(('explain ','describe ')):
        if body.split()[0] in ('check','get','show','is','ionq','live','refresh'):
            return 'ionq','status'
    match=re.fullmatch(r'(?:(?:compare|show|check|find|list|which|what is|what’s|what\'s) )?(?:the )?(?:fastest |shortest )?ionq (?:hardware|queue|queues|backends?|qpus?|wait times?)(?: (?:is fastest|has the shortest queue))?(?: (?:for |with |with at least )?(\d{1,6})[ -]?qubits?)?',body)
    if match:
        return 'ionq','compare:'+str(int(match[1] or 1))
    if re.fullmatch(r'(?:open|show|set ?up|connect|use) (?:my |the )?(?:api vault|api settings|model apis|other providers)',body):
        return 'other',''
