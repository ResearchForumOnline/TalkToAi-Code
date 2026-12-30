"""Recognize direct Chat actions before choosing a response path."""

import re

from agent_focus import shopping_lookup_request
from project_workers import requests_project_workers
from remote_intent import requests_remote_work
from task_navigation import public_current_query, public_freshness_request, public_search_allowed


_HOW_ARE_YOU = r"(?:how are you(?: doing)?|how(?:'s| is) it going)"
_NEUTRAL_GREETING = re.compile(
    rf"(?:(?:hi|hey|hello|good (?:morning|afternoon|evening))(?:[ ,]+(?:there|(?:agent )?zero))?"
    rf"(?:[,.!? ]+{_HOW_ARE_YOU})?|(?:(?:agent )?zero[, ]+)?{_HOW_ARE_YOU})[.!?]*",
    re.I,
)


def neutral_greeting(text):
    """Reply to a standalone greeting without consulting saved conversation or a model."""
    normalized = ' '.join(text.replace('’', "'").split())
    if _NEUTRAL_GREETING.fullmatch(normalized):
        if re.search(_HOW_ARE_YOU, normalized, re.I):
            return 'Hey! I’m here and ready to chat. How’s your day going?'
        return 'Hey! What’s on your mind?'
    return None


_PREFIX = re.compile(
    r"^(?:(?:hi|hello|hey|sir|talktoai|agent zero|please)[ ,!:.]+|"
    r"(?:can|could|would|will) you\s+|i (?:want|need|would like) you to\s+|"
    r"i(?:'|’)d like you to\s+|(?:first|then|now|next)[ ,]+|"
    # "try search the web for ..." asks for the search. "try again" and "try it" are left alone.
    r"try(?:\s+(?:to|and))?\s+(?=(?:search|searching|look|looking|browse|browsing|google|find|check|open|run|use|"
    r"read|fix|install|download|build|make|create)\b))+",
    re.I,
)
_ADVICE = re.compile(
    r"^(?:how (?:do|can|should|would|could) (?:i|we)\b|"
    r"(?:show|give|find|tell|teach) (?:me )?(?:how\b|(?:some )?(?:ideas|examples|tips|advice)\b))",
    re.I,
)
_ACTION = re.compile(
    r"^(?:open|launch|start|control|take over|click|scroll|type|save|run|read|inspect|search|look up|"
    r"browse|find|check|use|edit|update|fix|install|download|list|show|summari[sz]e|"
    r"analyse|analyze|review|compare|audit|diagnose|change|move|copy|rename|"
    r"build|test|investigate|connect|export|put|fill|select|press|switch)\b",
    re.I,
)
_TARGET = re.compile(
    r"\b(?:my (?:computer|screen|email|mail|files)|active tab|app(?:lication)? window|window|desktop|"
    r"browser|Chrome|Brave|Edge|Firefox|Notepad|Excel|folder|project|repo(?:sitory)?|"
    r"codebase|documentation|directory|downloads|inbox|Gmail|Blender|Godot|Unity|terminal|"
    r"PowerShell|GitHub|README|PC Pilot|MCP|plugins?|online|the (?:web|internet)|web for|"
    r"file (?:named|called)|(?:my|this|the) (?:local )?(?:files?|app)|unit tests?|test suite)\b|"
    r"https?://|[A-Za-z]:[\\/]|\b[^\s/\\]+\.(?:py|zm|js|tsx?|html|md|json|pdf|docx|csv|blend|gd|cs)\b",
    re.I,
)
_ATTACHED_QUESTION = re.compile(
    r"^(?:summari[sz]e|read|explain|analy[sz]e|review|check)\b", re.I,
)
_ATTACHED_ACTION = re.compile(
    r"\b(?:open .*? (?:in|with)|(?:edit|rename|save|export|move|upload)\b.*?\b(?:as|to|in)|"
    r"(?:and|then) (?:look up|search|check online))\b", re.I,
)
_SCREEN_ACTION = re.compile(
    r"^(?:click\s+(?:on\s+)?\S|scroll\s+(?:down|up|left|right)\b|"
    r"press\s+(?:enter|tab|escape|ctrl\+\S+|alt\+\S+)\b)",
    re.I,
)
_WEB_LOOKUP = re.compile(
    r"^(?:look(?:ing)? up\s+\S|(?:search(?:ing)?|brows(?:e|ing))\s+(?:the\s+)?(?:web|internet)\b|"
    r"google\s+(?!(?:sheets?|docs?|drive|maps?|chrome|cloud|play|photos|calendar|meet|slides|earth|translate|pixel|workspace|accounts?|analytics|ads|gemini|home|assistant|search|forms?|keep|pay|wallet|tv|classroom|scholar|lens|one|colab|voice|chat|ai|studio)\b)\S|look(?:ing)?\s+(?:online|on the (?:web|internet))\b|"
    r"(?:find|check|search(?:ing)?)\b.{0,200}\b(?:online|github)\b)",
    re.I,
)
_FOLLOWUP = re.compile(
    r"^(?:go back|open (?:it|that|the next one)|(?:enter|type|select|save|close|"
    r"refresh|switch to|rename|run|edit|fix|apply|open)\s+\S)",
    re.I,
)
_CONTINUE = re.compile(r"^(?:try (?:again|harder)|carry on|keep (?:going|trying)|continue(?: the (?:task|work))?|"
                       r"resume(?: the (?:task|work))?)[.! ]*$|\b(?:please|come on(?: sir)?|sir)[ ,!.]+try (?:again|harder)[.! ]*$", re.I)
_FINISH = re.compile(
    r"(?:(?:ok(?:ay)?|please|sir)[ ,.!]+)*(?:i(?:'ve| have)? )?(?:been waiting \d+ (?:min(?:ute)?s?|hours?)"
    r"(?:[ ,.!]+i think you (?:might be|are) stuck)?[ ,.!]+)?"
    r"(?:finish(?: (?:it|the (?:scene|task|job|design)))?|(?:continue|resume)(?: (?:the |this )?(?:task|work))?|"
    r"carry on|keep going|try (?:again|harder)|go on|give it another try)"
    r"(?:[ ,.!]+(?:sir|please|you stopped|you should (?:have|of) (?:continued|carried on)))*[ ,.!]*", re.I)
_SCENE_STATUS = re.compile(
    r"(?:did you (?:save|finish|create)|was (?:it|the (?:scene|file)) saved|where (?:is|did you save)|"
    r"how (?:do|can) i (?:open|view))\b", re.I)
_SCENE_LOCATION = re.compile(
    r"(?:(?:what(?:'s| is) )?(?:the )?(?:location|path|folder)(?: of| for)?|"
    r"where (?:(?:are|is|were|was) (?:(?:my|the|those|these|your) )?|"
    r"(?:did you|can i) (?:save|find) )|which (?:folder|directory) (?:contains|has) )"
    r"(?:\s*(?:my|the|those|these|your|saved|generated|blender|scene|project|output|3d|design|"
    r"files?|folders?|pictures?|previews?|scripts?|models?|it|them|they|located|sir|please))*[?!. ]*", re.I)
_REVISION = re.compile(r"\b(?:same again|(?:try|work) harder|more detail(?:ed)?|improve (?:it|the (?:scene|design))|"
                       r"redo (?:it|the (?:scene|design))|max(?:imum)? effort|take longer|don['’]?t rush)\b", re.I)
_SCENE_FOLLOWUP = re.compile(
    r"(?:(?:ok(?:ay)?|sir|please|now|but|and|again|you (?:stopped|stropped)|did you finish|"
    r"try(?: to)?|finish|complete|continue|resume|same again|(?:try|work) harder|take (?:longer|your time)|"
    r"max(?:imum)? effort|(?:more|high) details?|more detailed|don['’]?t rush|"
    r"(?:improve|redo) (?:it|the (?:scene|design))|(?:the |this |my )?(?:3d )?(?:scene|design)|it)"
    r"(?=$|[\s,.!?])[\s,.!?]*)+", re.I)


def scene_location_question(text):
    return bool(_SCENE_LOCATION.fullmatch(request_body(text)))


def scene_revision_request(text):
    body = request_body(text)
    return bool(_SCENE_FOLLOWUP.fullmatch(body) and _REVISION.search(body))


def requests_blender_edit(text):
    """Route a direct request to change a Blender file, including a named scene after a topic change."""
    body = request_body(text)
    return bool(re.match(r'(?:improve|refine|revise|enhance|extend|edit|update|add|place|insert)\b', body, re.I)
                and re.search(r'\bblender\b|\.blend\b|\b3d (?:scene|design|model)\b', body, re.I)
                and not _EXPLAIN_CREATION.search(body) and not requests_remote_work(body))


def _scene_followup(text):
    body = request_body(text)
    return bool(_FINISH.fullmatch(body) or (_SCENE_FOLLOWUP.fullmatch(body)
                and re.search(r"\b(?:finish|complete|continue|resume|again|harder|redo|improve)\b", body, re.I)))
_DRAW = re.compile(r"^(?:draw|paint|illustrate)\s+(.+)$", re.I)
_MEDIA = re.compile(
    r"^(?:make|create|generate|render|produce|design)\s+"
    r"(?:me\s+)?(?:(?:a|an|the)\s+)?(?:(?:short|small|simple|realistic|digital|animated|vertical|"
    r"horizontal|portrait|landscape|square|cartoon|photorealistic|cinematic|detailed|high[- ](?:quality|detail|resolution)|"
    r"\d{3,4}(?:p|px)|ai|\d{1,2}[- ](?:second|minute)s?)\s+){0,4}"
    r"(image|picture|photo|illustration|logo|poster|icon|video(?!\s+game\b)(?: clip)?|clip|animation)\b"
    r"(?:\s*(?:of|about|showing|with|for)\b)?[\s:,-]*(.*)$",
    re.I,
)
_TEXT_FORMAT = re.compile(r"\b(?:in|as)\s+(?:an?\s+)?(?:svg|ascii|mermaid)\b", re.I)
_WRITING_DRAW = re.compile(r"^(?:up\s+|(?:me\s+)?(?:(?:a|my|your)\s+)?(?:conclusion|plan|ascii)\b)", re.I)
_CREATE = re.compile(r"^(?:build|make|create|generate|design|write|code)\s+", re.I)
_SCENE = re.compile(r"\b3d[ -]+(?:[a-z]+[ -]+){0,3}(?:artwork|design|model|scene|sculpture)\b|"
                    r"\bblender[ -]+(?:artwork|design|model|scene|sculpture)\b|"
                    r"\b(?:in|using|with) blender\b|\b[\w.-]+\.blend\b", re.I)
_BLENDER_TARGET = re.compile(
    r"^use blender to\b|\b(?:in|using|with|via) (?:the )?blender\b|\bblender[ -]+(?:3d|design|scene|model|sculpture|portrait|artwork)\b|"
    r"\b3d[ -]+(?:self[ -]?portrait|(?:agent zero )?(?:portrait|avatar))\b|"
    r"\b(?:in|as) (?:an? )?3d\b|\b3d[ -]+(?:[a-z]+[ -]+){0,3}(?:model|design|scene|sculpture|bust)\b|"
    r"\.blend\b", re.I)
_VISUAL_ACTION = re.compile(r'^(?:use blender to )?(?:draw|paint|illustrate|render|make|create|generate|design|build|model|sculpt)\s+', re.I)
_BLENDER_SWITCH = re.compile(
    r"(?:use blender|(?:do|make|build|draw|try|create)(?: (?:it|that|this))? (?:in|with|using) blender)"
    r"(?: instead)?(?:[, ]+please)?[.!? ]*", re.I)


def _scene_target(body):
    """An explicit design tool or editable format wins over a picture verb."""
    return bool(_BLENDER_TARGET.search(body) and not re.search(
        r"\b(?:without|except|avoid|not(?: in)?|(?:don['’]t|do not) use) (?:using )?blender\b", body, re.I))


_PROJECT_ARTIFACT = re.compile(
    r"\b(?:html|javascript|web ?page|website|web app|browser game|playable game|"
    r"video game|interactive (?:art|demo|game|animation|visuali[sz]ation)|(?:python|shell) script|"
    r"generative art|software project|code project|a program|a script|zmath(?: code)? (?:program|script|file|project))\b|"
    r"\b[\w.-]+\.(?:html?|py|zm|js|tsx?|css|gd)\b", re.I)
_CREATIVE_CHOICE = re.compile(
    r"^(?:build|make|create|code)\s+(?:me\s+)?(?:something|soemthing)\s+"
    r"(?:impressive|of your (?:own )?cho(?:ice|osing)|to impress me|cool|interactive)\b", re.I)
_PUBLIC_SEARCH = re.compile(
    r'^(?:look(?:ing)? up\s+|(?:search(?:ing)?|brows(?:e|ing))\s+(?:the )?(?:web|internet|online)\s+(?:(?:for|about)\s+)?|'
    r'(?:search|check) online for\s+|search(?:ing)? for\s+|fact[- ]check\s+|google\s+(?!(?:sheets?|docs?|drive|maps?|chrome|cloud|play|photos|calendar|meet|slides|earth|translate|pixel|workspace|accounts?|analytics|ads|gemini|home|assistant|search|forms?|keep|pay|wallet|tv|classroom|scholar|lens|one|colab|voice|chat|ai|studio)\b)(?:for\s+)?|'
    r'look(?:ing)?\s+(?:online|on the (?:web|internet))\s+(?:for|at)\s+|'
    r'(?:find|cite) (?:some |official |primary )?sources (?:for|on|about)\s+)(.+?)\s*[?!.]?$', re.I)
_PUBLIC_QUESTION = re.compile(r"^(?:what(?:['’]s|\s+(?:is|are|was|were|changed|happened|will))|"
                              r"who|when|which|where|how (?:much|many)|is|are|has|have|did)\b", re.I)
_PUBLIC_CLAIM = re.compile(
    r"^(?:is it true(?: that)?|did|was|were|has|have|verify(?: whether| that)?|check (?:whether|if)|"
    r"(?:i (?:heard|read)|people say|did you (?:hear|see))(?: that)?)\s+(?P<claim>.+)$", re.I)
_PUBLIC_SUBJECT = re.compile(r"\b(?:ceo|founder|executive|president|minister|governor|mayor|company|business|"
                             r"government|court|agency|regulator|university|research team)\b", re.I)
_PUBLIC_DECLARATION = re.compile(
    r'^(?:the )?[\w&.-]+(?: [\w&.-]+){0,3} (?:(?:ceo|chief executive|founder|president|minister|governor|mayor) '
    r'(?:was|were|has|is|got|reportedly|caught|resigned|left|returned)|'
    r'(?:was|were|got|has been|reportedly) (?:appointed|fired|rehired|dismissed|accused|charged))\b', re.I,
)
_PUBLIC_EVENT = re.compile(r"\b(?:fir(?:e[ds]?|ing)|rehir(?:e[ds]?|ing)|resign\w*|dismiss\w*|charg(?:ed|es)|"
                           r"appoint\w*|alleg(?:ed|ation|ations)|accus\w*|reported|confirm\w*|indict\w*|"
                           r"stepped down|caught|investigat\w*|acqui(?:re\w*|sition)|merger)\b", re.I)
_PARTNER_CENTER = re.compile(r'\b(?:microsoft partner cent(?:er|re)|(?:ms|microsoft) partners?|partner cent(?:er|re)|'
                             r'partner\.microsoft\.com|(?:ms|microsoft) store)\b', re.I)
_PARTNER_ACTION = re.compile(r'^(?:open|go to|navigate to|connect to|log ?in to|sign ?in to|log into|sign into|'
                             r'upload|submit|update|publish|check|view|inspect)\b', re.I)
_PERSONAL_CONTEXT = re.compile(
    r"\b(?:my|our|mine|your|me|we|i|you|here|above|attached|uploaded|file|document|spreadsheet|"
    r"workspace|project|repository|codebase|logs?|email|address|phone|passport|medical record|account|"
    r"access key|auth|authorization|bearer|secret|credential|confidential|localhost|internal|intranet)\b|"
    r"(?:[/\\](?:Users|home|etc|tmp)|[\r\n`\\@]|://|\b[A-Za-z0-9_-]{32,}\b)", re.I)
_COMPOUND_SEARCH = re.compile(r"[;]|\b(?:and|then)\s+(?:open|run|save|edit|write|upload|build|create|install|download|send)\b", re.I)
_VIDEO_GAME = re.compile(r'^(?:make|create|generate|produce|design)\s+(?:me\s+)?(?:a\s+|an\s+)?(?:small |simple |short )?video game\b', re.I)
_MAKE_GAME = re.compile(r'^(?:make|create|build|code|design)\s+(?:me\s+)?(?:an?\s+)?'
                        r'(?:(?:small|tiny|simple|playable|2d|3d|fun|little|browser|arcade|video)\s+)*'
                        r'game\b(?!\s+(?:night|plan|story|idea|outline|show|theory)\b)', re.I)


def chat_web_query(text, *, attached=False, document_history=False):
    """Choose a short public lookup from this typed question, without chat history or file data."""
    body = request_body(text)
    if attached or not public_search_allowed(body) or len(body) > 240 or _COMPOUND_SEARCH.search(body):
        return None
    explicit = _PUBLIC_SEARCH.fullmatch(body)
    claim = _PUBLIC_CLAIM.fullmatch(body)
    topic = (explicit[1] if explicit else claim['claim'] if claim else body).strip().rstrip('?! .')
    if not topic or _PERSONAL_CONTEXT.search(topic) or wants_shopping_lookup(body):
        return None
    if explicit:
        return public_current_query(topic) or topic
    if not document_history and _PUBLIC_SUBJECT.search(topic) and _PUBLIC_EVENT.search(topic):
        if claim or body.endswith('?') or _PUBLIC_DECLARATION.match(body):
            # Search public reporting before deciding whether the premise holds.
            return topic
    if document_history or not _PUBLIC_QUESTION.match(body):
        return None
    if public_freshness_request(body) or re.search(r'\b(?:weather forecast|forecast in|weather in|breaking news)\b', body, re.I):
        return public_current_query(body) or topic
    return None
_EXPLAIN_CREATION = re.compile(
    r"\b(?:ideas?|examples? of|prompts?|instructions?|tutorials?|suggestions?|a plan|"
    r"(?:a |an |the )?(?:poem|email|essay|letter|story|article|report|list|outline)|"
    r"without (?:creating|saving|writing|editing)|(?:don['’]t|do not|never)\s+(?:write|create|save|change|edit)|"
    r"(?:only|just) (?:explain|show|describe)|(?:in (?:the )?chat|as (?:text|markdown) only))\b", re.I)


def request_body(text):
    return _PREFIX.sub('', text.strip(), count=1).strip()


def requests_project_creation(text):
    """Recognize requests for an actual local deliverable, including an open-ended creative task."""
    body = request_body(text)
    if _VISUAL_ACTION.match(body) and _scene_target(body):
        return not (_EXPLAIN_CREATION.search(body) or _TEXT_FORMAT.search(body) or requests_remote_work(body))
    if (not _CREATE.match(body) or _EXPLAIN_CREATION.search(body)
            or (_MEDIA.match(body) and not _VIDEO_GAME.match(body)) or requests_remote_work(body)
            or re.match(r"^(?:create|build|make)\s+(?:me\s+)?(?:an?\s+)?(?:account|agent|specialist)\b", body, re.I)):
        return False
    return bool(_CREATIVE_CHOICE.match(body) or _MAKE_GAME.match(body) or _PROJECT_ARTIFACT.search(body)
                or _SCENE.search(body))


def requests_new_blender_scene(text):
    """Use the scene builder for direct local authoring with Blender or no named format."""
    body = request_body(text)
    return bool(not _PROMPT_ONLY.search(body) and requests_project_creation(body) and (_SCENE.search(body) or _scene_target(body))
                and not media_clarification(text)
                and not re.search(r"\b(?:using|with) (?:three\.js|unity|godot|maya|unreal)\b|"
                                  r"\b(?:export|import|from|upload|script|game|website|animation|video)\b|(?<!^)\brender\b|"
                                  r"\b(?:obj|stl|glb|gltf|fbx|usdz|usd|three\.js)\b|"
                                  r"\.[a-z0-9]{1,8}\b", body, re.I))


def requests_tool_continuation(text):
    body = request_body(text)
    return bool(_CONTINUE.search(body) or _FINISH.fullmatch(body))


def scene_creation_brief(text, history=()):
    """Resolve a follow-up from user turns or a saved delivery for a file lookup."""
    if _BLENDER_SWITCH.fullmatch(request_body(text)):
        # Only a direct reply to an actual image job may reuse its subject.
        # Never copy assistant text, an earlier topic, or a path into a brief.
        prior = next((m for m in reversed(history) if m.get('role') == 'user'), {})
        request = prior.get('media_request')
        if isinstance(request, dict) and request.get('kind') == 'image':
            prompt = request.get('prompt')
            if (isinstance(prompt, str) and 1 <= len(prompt) <= 240
                    and re.fullmatch(r"[\w .,!?'-]+", prompt) and not _EXPLAIN_CREATION.search(prompt)):
                candidate = 'Make a Blender design of ' + re.sub(
                    r'^(?:(?:draw|make|generate|create|paint|render) )?(?:an? )?(?:picture|image|photo|portrait) of ',
                    '', prompt, flags=re.I).strip(' .?!')
                if requests_new_blender_scene(candidate):
                    return candidate
        return ''
    if requests_new_blender_scene(text):
        return text
    location = scene_location_question(text)
    if not (_scene_followup(text) or location):
        return ''
    for message in reversed(history):
        if location and message.get('role') == 'assistant':
            receipt = message.get('scene_delivery')
            if isinstance(receipt, dict) and isinstance(receipt.get('brief'), str) and receipt['brief']:
                return receipt['brief']
        if message.get('role') != 'user' or message.get('_automation_nudge') or message.get('source') == 'app':
            continue
        earlier = message.get('typed_content', message.get('content'))
        if not isinstance(earlier, str):
            return ''
        if requests_new_blender_scene(earlier):
            return earlier
        if _scene_followup(earlier) or scene_location_question(earlier) or re.fullmatch(
                r'[\s,.!]*(?:(?:ok(?:ay)?|thank you|thanks|nice|great|amazing|work|sir)[\s,.!]*)+', earlier, re.I):
            continue
        # A question about the file just created can sit between a task and its resume.
        # A new instruction, including a compound question with a new action, is a boundary.
        if (_SCENE_STATUS.search(earlier) and re.search(r'\b(?:scene|file|blend)\b', earlier, re.I)
                and not re.search(r'\b(?:and|then|instead|stop|cancel|delete|replace)\b', earlier, re.I)):
            continue
        break
    return ''


def scene_max_effort(text, brief, history):
    """Carry an explicit effort request through an interrupted revision of this scene only."""
    if any(re.search(r'\bmax(?:imum)? effort\b', s, re.I) for s in (text, brief)):
        return True
    for message in reversed(history):
        if message.get('scene_delivery'):
            break
        if message.get('role') != 'user' or message.get('_automation_nudge'):
            continue
        earlier = message.get('typed_content', message.get('content', ''))
        if not isinstance(earlier, str) or not (_scene_followup(earlier) or scene_location_question(earlier)):
            break
        if re.search(r'\bmax(?:imum)? effort\b', earlier, re.I):
            return True
    return False


def wants_partner_center(text):
    body = request_body(text)
    return bool(_PARTNER_ACTION.match(body) and _PARTNER_CENTER.search(body)
                and not re.search(r'\b(?:offline|no browser|do not (?:browse|upload|submit)|without (?:a |the )?browser)\b', body, re.I))


def partner_package(text):
    if not wants_partner_center(text) or not re.search(r'\b(?:upload|submit|publish|update)\b', text, re.I):
        return ''
    extension = r'\.(?:msix|appx)(?:bundle|upload)?'
    pattern = r'"([^"\r\n]{1,300}' + extension + r')"|(?<![\w.\\/:-])([\w./\\-]{1,240}' + extension + r')(?=[\s.,!?)]|$)'
    matches = re.findall(pattern, text, re.I)
    packages = set(quoted or plain for quoted, plain in matches)
    return packages.pop() if len(packages) == 1 else ''


def wants_browser_lookup(text):
    body = request_body(text)
    return bool(not _ADVICE.match(body) and (_WEB_LOOKUP.match(body) or shopping_lookup_request(body)))


def wants_shopping_lookup(text):
    body = request_body(text)
    return not _ADVICE.match(body) and shopping_lookup_request(body)


def wants_screen_action(text):
    return bool(_SCREEN_ACTION.match(request_body(text)))


_MEDIA_RETRY = re.compile(r"^(?:(?:please|try|redo|retry|regenerate|make|do|it|again|the|last|same|one|a|an|longer|shorter|but|for|at|image|video|clip)\b[ ,.!?]*)+$", re.I)
VIDEO_ASPECT = re.compile(
    r'(?<![\w:])(?P<ratio>16\s*:\s*9|9\s*:\s*16|1\s*:\s*1)(?![\w:])|'
    r'\b(?:(?P<modifier>vertical|portrait|horizontal|landscape|square)\s+(?:video|clip|format|framing|orientation)|'
    r'(?:in|to|as)\s+(?P<mode>vertical|portrait|horizontal|landscape|square)(?!\s+of\b))\b',
    re.I,
)
_VIDEO_ASPECTS = {'vertical':'9:16', 'portrait':'9:16', 'horizontal':'16:9', 'landscape':'16:9', 'square':'1:1'}
_VIDEO_ASPECT_FOLLOWUP = re.compile(
    r'^(?:make (?:it|the (?:video|clip)|the same (?:video|clip))|redo (?:it|the (?:video|clip))|'
    r'render (?:it|the same (?:video|clip))|same (?:video|clip)),?\s+'
    r'(?:(?:but|in|as)\s+)*(?:portrait|vertical|landscape|horizontal|square|16\s*:\s*9|9\s*:\s*16|1\s*:\s*1)'
    r'(?:\s+(?:format|framing|orientation))?[.!?]*$', re.I,
)


def video_aspect(text):
    matches = list(VIDEO_ASPECT.finditer(text))
    if matches:
        last = matches[-1]
        if last['ratio']:
            return ''.join(last['ratio'].split())
        return _VIDEO_ASPECTS[(last['modifier'] or last['mode']).lower()]
    return None


MEDIA_SECONDS = re.compile(
    r'(?<![\w.])(\d{1,4}(?:\.\d{1,3})?)\s*[- ]?\s*(?:(?P<minutes>minutes?|mins?)|seconds?|secs?|s)\b', re.I)


_NO_COMFY = re.compile(
    r"\b(?:but )?(?:(?:do not|don['’]t|never) (?:use|start|launch|open|run)|"
    r"without(?: using| starting| launching)?|no|avoid(?: using)?) "
    r"(?:(?:an? |the )?(?:image )?model|(?:the )?comfy[ -]?ui(?: (?:model|backend|server))?)\b", re.I)
_OTHER_EXCLUSION = re.compile(
    r"\b(?:(?:do not|don['’]t|never) (?:use|start|launch|open|run)|"
    r"(?:avoid|without|not) (?:using|starting|launching|opening|running)) (?!blender\b)\S|"
    r"\b(?:no|without|avoid|skip) (?:[\w.-]+ ){0,3}(?:[\w-]*ui|you i|u i|"
    r"engine|renderer|workflow|server|generator|model|diffusion)\b", re.I)
_NO_DRAW = re.compile(
    r"\b(?:(?:don['’]t|(?:do )?not|never) (?:actually )?(?:draw|paint|illustrate|render|"
    r"(?:create|make|generate) (?:(?:any|an?|the) )?(?:images?|pictures?|portraits?|videos?|artwork))"
    r"|(?:stop|without|no) (?:drawing|painting|rendering))\b", re.I)
_HOLD_RENDER = re.compile(
    r"\b(?:don['’]t|do not|never)\s+(?:actually\s+)?(?:generate|make|create|produce|render)"
    r"(?:\s+(?:it|that|anything|one|this|the (?:clip|animation|video|image|picture)))?"
    r"(?=\s*(?:[,.!?;]|$|yet\b|for now\b|until\b|before\b))", re.I)
_PROMPT_ONLY = re.compile(
    r"\b(?:(?:(?:only|just) (?:want|need|give me|write|show me)|(?:want|need) (?:only|just)|"
    r"just|only) (?:the |an? )?(?:(?:image|video|text) )?prompt|prompt only)\b", re.I)
_PERSONAL_PORTRAIT = re.compile(
    r"\b(?:(?:of|depicting|showing|and|with) (?:me|myself|the user)|my (?:face|portrait|likeness))\b|"
    r"^(?:(?:paint|illustrate|draw) )?(?:me|myself)(?=$|[,?!.]| (?:and|with|as|in|wearing|standing|sitting|please)\b)", re.I)
_PLAIN_PORTRAIT = re.compile(
    r'(?:(?:draw|paint|illustrate|make|create|generate|render|produce|design|show) )?(?:me )?(?:(?:an?|the) )?'
    r'(?:self[- ]?portrait(?: of (?:your ?self|you|agent[ -]?zero))?|agent[ -]?zero portrait|'
    r'(?:(?:image|picture|portrait|illustration|drawing|avatar) (?:of|showing) )?'
    r'(?:agent[ -]?zero|your ?self|your (?:own )?(?:avatar|character)|you))'
    r'(?:[, ]+(?:locally|without (?:using )?blender))?'
    r'(?:[, ]+(?P<offline>offline|with the built-in renderer))?'
    r'(?:[, ]+(?:please|sir)){0,2}[.!?]*', re.I)


def self_portrait_mode(prompt):
    """Only an unqualified Agent Zero portrait can use the fixed local scene."""
    body, offline = _NO_COMFY.subn('', ' '.join(prompt.split()))
    match = _PLAIN_PORTRAIT.fullmatch(body.strip(' ,;.!?'))
    if not match:
        return ''
    return 'offline' if offline or match['offline'] else 'auto'


def spoken_portrait_brief(text):
    """Only resolve a spoken exclusion when the result is a standard offline portrait."""
    candidate = re.sub(
        r"\b((?:(?:do not|don['’]t|never) use|without using) )(?:comfy|come for) you i(?=[.!? ]*$)",
        r"\1ComfyUI", text, flags=re.I)
    if candidate != text:
        task = media_request(candidate)
        if task and task[0] == 'image' and self_portrait_mode(task[1]) == 'offline':
            return candidate
    return text


def _media_body(text):
    body = request_body(' '.join(text.split()))
    # Capture renderer exclusions before discarding conversational lead-ins.
    excluded = _NO_COMFY.search(body)
    if excluded and not excluded.start():
        body = request_body(body[excluded.end():].lstrip(' ,;:.!?-'))
    # A short conversational lead-in can precede a direct request in a call.
    body = re.sub(r'^(?:hmm|okay|ok|interesting)[, .]+', '', body, flags=re.I)
    direct = re.search(r'\b(?:can|could|would) you (?:make|create|generate|render|draw)\b|\btry (?:to )?(?:make|do|generate)\b', body, re.I)
    if direct and not _ADVICE.match(body):
        body = re.sub(r'^try (?:to )?(?:make|do|generate)\b', 'make', request_body(body[direct.start():]), flags=re.I)
    body = re.split(r'\b(?:the last (?:\d+ )?(?:videos?|clips?|images?)|the previous (?:video|clip|image))\s+you\b',
                    body, maxsplit=1, flags=re.I)[0].strip()
    if excluded and not _NO_COMFY.search(body):
        body = body.rstrip(' ?!.') + ' without ComfyUI'
    return body


def media_clarification(text, *, prompt_kind=None):
    """Resolve explicit limits locally, including on a replayed renderer prompt."""
    source = ' '.join(text.split())
    if not prompt_kind:
        source = request_body(source)
    # Never discard an unfamiliar renderer exclusion while extracting the
    # direct request. Ordinary descriptors such as "without windows" stay intact.
    unknown = _OTHER_EXCLUSION.search(_NO_COMFY.sub('', source))
    if not prompt_kind and _PROMPT_ONLY.search(source):
        # Pass the original wording through to text-only chat. A direct
        # generation or replay still has to pass the stricter check below.
        return ''
    hold = _HOLD_RENDER.search(source) or _PROMPT_ONLY.search(source)
    if not (unknown or hold or _NO_DRAW.search(source) or _PERSONAL_PORTRAIT.search(source) or _NO_COMFY.search(source)):
        return ''
    if not prompt_kind and (_ADVICE.match(source) or _TEXT_FORMAT.search(source) or _VIDEO_GAME.match(source)):
        return ''
    # Renderer prompts may begin with the subject "Agent Zero". It isn't a salutation here.
    body = source if prompt_kind else _media_body(source)
    visual = (prompt_kind or _DRAW.match(body) or _MEDIA.match(body) or
              (_VISUAL_ACTION.match(body) and re.search(r'\b(?:portrait|drawing|avatar|picture|image)\b', body, re.I)))
    if negation := _NO_DRAW.match(source):
        if not prompt_kind and _WRITING_DRAW.search(source[negation.end():].strip()):
            return ''
    if visual and hold:
        return 'I left rendering off. You can ask me to write or refine the prompt in chat.'
    if negation or (visual and _NO_DRAW.search(source)):
        return 'I haven’t started a render. I can describe the scene in words instead.'
    if unknown and (visual or re.search(r'[.!?,;] (?:please )?(?:draw|illustrate|paint)\b', source, re.I)):
        return ('I didn’t start a render because I couldn’t verify that exclusion. '
                'Which renderer should I use? For the standard Agent Zero portrait, say “Draw yourself offline”.')
    if not visual:
        return ''
    if _PERSONAL_PORTRAIT.search(body):
        return ('What should the person look like? Describe the details in a prompt such as “Draw a person with …”, '
                'or use a reference photo in a suitable local workflow. I haven’t generated an image.')
    if (_NO_COMFY.search(body) and (prompt_kind == 'video' or not self_portrait_mode(body))
            and (prompt_kind or not _scene_target(body))):
        return ('I left ComfyUI off. The built-in renderer can make the standard Agent Zero portrait. '
                'Try “Draw yourself offline” to use it.')
    return ''


def media_request(text, *, previous=None):
    body = _media_body(text)
    if _PROMPT_ONLY.search(' '.join(text.split())) or media_clarification(text):
        return None
    if _TEXT_FORMAT.search(body) or _VIDEO_GAME.match(body) or _scene_target(body):
        return None
    if previous and previous[0] == 'video' and _VIDEO_ASPECT_FOLLOWUP.fullmatch(body):
        # The last aspect request wins. Retain the subject, duration and style.
        word = re.search(r'\b(vertical|portrait|horizontal|landscape|square)\b', body, re.I)
        ratio = video_aspect(body) or (_VIDEO_ASPECTS[word[1].lower()] if word else None)
        if ratio:
            return 'video', previous[1] + ' in ' + ratio + ' aspect ratio'
    match = _MEDIA.match(body)
    if match:
        noun, description = match.groups()
        kind = 'video' if noun.lower() in ('video', 'video clip', 'clip', 'animation') else 'image'
        if description and not (previous and previous[0] == kind and
                                not MEDIA_SECONDS.sub('', description).strip(' ,.!?')):
            # Preserve useful style qualifiers such as "poster" or "vertical video".
            return kind, body
        if not previous or previous[0] != kind:
            return None
    drawing = _DRAW.match(body)
    if drawing and not _WRITING_DRAW.search(drawing[1]):
        return 'image', drawing[1].strip()
    if (re.match(r'^(?:make|create|generate|render|produce|design|show me) .*(?:portrait|avatar|drawing|picture|image|illustration)\b', body, re.I)
            and self_portrait_mode(body)):
        return 'image', body
    if previous and (_MEDIA_RETRY.fullmatch(MEDIA_SECONDS.sub('', body).strip()) or
                     (match and not match[2].strip(' ,.!?'))):
        kind, earlier = previous
        if kind == 'video' and (seconds := MEDIA_SECONDS.search(body)):
            earlier = re.sub(r'\bfor\s*$', '', MEDIA_SECONDS.sub('', earlier).strip(' ,.!?'), flags=re.I).strip()
            earlier += ' for ' + seconds[1] + (' minutes' if seconds['minutes'] else ' seconds')
        if (kind == 'video' and not re.search(r'\bimage\b', body, re.I)) or (
                kind == 'image' and not re.search(r'\b(?:video|clip|seconds?)\b', body, re.I)):
            return kind, earlier
    return None


def recent_media_request(history):
    for item in reversed(history[-30:]):
        if item.get('role') != 'user':
            continue
        saved = item.get('media_request')
        if isinstance(saved, dict) and saved.get('kind') in ('image', 'video') and isinstance(saved.get('prompt'), str):
            if media_clarification(saved['prompt'], prompt_kind=saved['kind']):
                return None
            return saved['kind'], saved['prompt']
        text = item.get('typed_content') or item.get('content') or ''
        if (_PROMPT_ONLY.search(' '.join(text.split())) or media_clarification(text)
                or _BLENDER_SWITCH.fullmatch(request_body(text)) or requests_new_blender_scene(text)):
            return None
        if request := media_request(text):
            return request
    return None


def chat_requests_tools(text, *, attached=False, followup=False, focus=None):
    """Choose tools for clear actions while preserving advice and attachment chat."""
    body = request_body(text)
    if _ADVICE.match(body) or _PROMPT_ONLY.search(' '.join(text.split())):
        return False
    if _VISUAL_ACTION.match(body) and _scene_target(body) and _EXPLAIN_CREATION.search(body):
        return False
    if _PUBLIC_SEARCH.fullmatch(body) and not public_search_allowed(body) and not _COMPOUND_SEARCH.search(body):
        return False
    if requests_remote_work(body) or requests_project_workers(body, focus=focus):
        return True
    if attached and _ATTACHED_QUESTION.match(body) and not _ATTACHED_ACTION.search(body):
        return False
    return bool(requests_project_creation(body) or requests_blender_edit(body) or wants_browser_lookup(body) or wants_partner_center(text) or _SCREEN_ACTION.match(body)
                or (_ACTION.match(body) and _TARGET.search(body))
                or (followup and (_FOLLOWUP.match(body) or requests_tool_continuation(body))))
