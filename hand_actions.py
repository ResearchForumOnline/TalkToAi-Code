"""Local, bounded visual directions for AI Person. Left is the performer's left."""
import re
from typing import NamedTuple


class Hands(NamedTuple):
    left: int | None = None
    right: int | None = None

    def description(self):
        def name(side, n):
            return f'{side} hand · ' + ('fist' if n == 0 else f'{n} finger' + ('s' if n != 1 else ''))
        return '   /   '.join(name(side, n) for side, n in zip(('Left', 'Right'), self)
                              if n is not None) or 'Hands down'


_COUNT = dict(zip('zero one two three four five six seven eight nine ten'.split(), range(11)))
_COUNT.update({str(i):i for i in range(11)})
_VALUE = r'(?:10|[0-9]|zero|one|two|three|four|five|six|seven|eight|nine|ten)'
_FINGERS = re.compile(r'\b(?:hands?|arms?|fingers?|fists?)\b')
# A correction can replace a false start only if *every* word in it belongs
# to a hand direction. This keeps "explain X then show two fingers" intact.
_FRAGMENT = frozenset(('show me us your the a finger fingers hand hands left right both and '
                       'up please just no actually i mean put hold raise').split()) | _COUNT.keys()


def spoken_direction(text):
    """Remove a conversational address only at the beginning of a direction."""
    body=' '.join(text.casefold().replace('’',"'").split()).strip(' ,.!?')
    body=re.sub(r'^(?:(?:ok(?:ay)?|so|yeah|yes|yep|sure|well|hey|hi|hello|please|um|uh|alright|(?:agent )?zero)[ ,.!]+)+','',body)
    body=re.sub(r'^(?:now[, ]+)?(?:(?:can|could|would|will) you |i (?:want|need) you to |please )+','',body)
    body=re.sub(r"^(?:now[, ]+)?(?:i want to see|i'd like to see|let me see|let's see|can i see|could i see|i wanna see) ",
                'show me ',body)
    return re.sub(r'(?:[ ,.!]+(?:please|sir|zero|for me|right now|if you can))+$','',body)


def _total(n):
    return Hands(n-5 if n>5 else None,min(n,5))


def _counting(body):
    # Speech recognisers sometimes transcribe "ten" as "turn". Only use
    # that reading in an explicit "one to ... " finger demonstration.
    body=re.sub(r'^now[, ]+', '',body)
    demo=re.fullmatch(
        r'(?:show(?: me| us)?|hold up|raise|count(?: on)?) (?:your |the )?(?:fingers|hands)'
        r'(?:[ ,]+(?:like |from |count(?:ing)? (?:from )?)?(.+))?',body)
    if demo:
        if not demo[1]:
            return (Hands(5,5),)
        span=re.sub(r'(?:[ ,]+and (?:stuff|things) like that(?: (?:advanced? )?things)?)$','',demo[1])
        span=re.sub(r'^(one|1) to turn$',r'\1 to ten',span)
    else:
        span=re.sub(r'^(?:count(?: down)?|show(?: me)?|hold up|raise) (?:from )?', '',body)
        span=re.sub(r'(?: fingers?| (?:on|with|using) (?:(?:your|my) )?'
                    r'(?:fingers|hands?|right hand|left hand|both (?:of your )?hands))$', '',span)
    match=re.fullmatch(fr'({_VALUE})\s*(?:to|through|up to|[-–])\s*({_VALUE})',span)
    if match:
        a,b=(_COUNT[t] for t in match.groups())
    elif body.startswith('count down from ') and span in _COUNT:
        a,b=_COUNT[span],0
    elif body.startswith('count ') and re.fullmatch(fr'(?:up )?to {_VALUE}',span):
        a,b=1,_COUNT[span.split()[-1]]
        if b==0:
            return ()
    else:
        return ()
    left='left hand' in body
    if max(a,b)>5 and (left or 'right hand' in body):
        return ()
    step=1 if b>=a else -1
    return tuple(Hands(n) if left else _total(n) for n in range(a,b+step,step))


# Treat a pair as two assignments. Resolve "one hand" and "the other"
# together, before the word "one" can be mistaken for a finger count.
_DIRECTION = r'(?:show(?: me| us)?|hold(?: up)?|put(?: up)?|raise|lift(?: up)?|stick(?: up)?|give me|make)'
_DIGIT = r'(?:[0-5]|zero|one|two|three|four|five)'
_BOTH_SIDES = re.compile(r'\bleft\b.*\bright\b|\bright\b.*\bleft\b')
_LOST = (r"(?:you (?:did not|didn't|didn t) (?:do|show|move) (?:anything|anything at all|it|them)|"
         r"you (?:showed|did) nothing|nothing (?:happened|moved|showed up)|"
         r"i (?:can't|cannot|couldn't|didn't|can not|could not|did not) see (?:it|that|them|anything|your hands|your fingers))"
         r"(?: (?:before|then|last time|again|there|at all))?")


def missed_gesture(text):
    """Only used immediately after a gesture in the same conversation."""
    return bool(re.fullmatch(r'(?:no[, ]+|but )?'+_LOST+r'(?:[, ]+(?:try again|do it again))?',
                             spoken_direction(text)))


_PIN = re.compile(r'(?:[, ]+(?:and )?(?:keep (?:it|that|them|your hands) up|hold (?:it|that|the pose|them) there|'
                  r'(?:keep (?:it|them) up )?until i (?:say stop|say hands down|tell you to stop)))$')


def keep_requested(text):
    body=spoken_direction(text)
    return bool(_PIN.search(body) or body in ('keep it up','keep them up','hold it there','hold that pose'))


def last_missed_pose(history):
    """A retry can recover a recent failed direction after an upgrade.

    Only inspect the caller's last direction, optionally followed by one
    complaint. Never extract actions from model answers or older topics.
    """
    attempts=0
    for turn in reversed(history[-4:]):
        if turn.get('role')!='user':
            continue
        if turn.get('superseded'):
            return None
        text=turn.get('content','')
        if not attempts and missed_gesture(text):
            attempts+=1
            continue
        steps=hand_sequence(text)
        return steps[0] if len(steps)==1 and steps[0]!=Hands() else None
    return None


def _hand_words(body):
    # Disfluencies from live transcription, only within a hand direction.
    body=re.sub(r'^now[, ]+','',body)
    body=re.sub(r'^(?:showing|show us|let me see) ', 'show ',body)
    # Ignore a complaint about a missed pose only before a fresh, explicit
    # finger instruction. A negation by itself must never trigger a gesture.
    body=re.sub(fr"^(?:no[, ]+)?you (?:never|didn't|did not) (?:put|show|hold) (?:up )?{_VALUE} fingers?(?: up)?"
                fr"[, .!]+(?:try (?:to )?)?(?={_DIRECTION} .+\bfingers?\b)", '',body)
    body=re.sub(fr'^({_DIRECTION}) like[, ]+(?={_VALUE} fingers?\b)',r'\1 ',body)
    body=re.sub(r'^(?:show(?: me)?|hold up) (?:your |the )?(?:fingers|hands)[ ,.!]+'
                r'(?=(?:'+_DIGIT+r'|left|right)\b)', 'show ',body)
    body=re.sub(r'\bif you can(?: do (?:it|that))?(?=[ ,.!]|$)', '',body)
    body=re.sub(r'[ ,.!]+(?:at the same time|together|simultaneously|at once)$','',body)
    body=re.sub(r'[ ,.!]+(?:because |but )?'+_LOST+r'$', '',body)
    body=re.sub(r'(?<=finger)[,.!]+ (?=(?:on )?(?:your )?(?:right|left) hand$)|'
                r'(?<=fingers)[,.!]+ (?=(?:on )?(?:your )?(?:right|left) hand$)', ' ',body)
    body=re.sub(r'(?<=\w)[-–](?=hand|finger|[a-z]+ hand)', ' ',body)
    return re.sub(r' +',' ',body).strip(' ,.!')


def _paired(body):
    """Read spoken totals and sides in either order. Every word must fit."""
    if not (_FINGERS.search(body) or _BOTH_SIDES.search(body)) or re.search(
            r'\b(?:then|next|after|before|instead|no|actually)\b',body):
        return None
    text=re.sub(r'^'+_DIRECTION+r' ', '',body)
    text=re.sub(r'\b(?:one|1|a single) hand\b', 'first',text)
    text=re.sub(r'\b(?:another|other one)\b','other',text)
    text=re.sub(r'\b(?:a |an )?fist\b','zero',text)
    text=re.sub(r'\b(?:and|on|in|with|of|using|up|out|your|the|hands?|fingers?)\b|[,;:.!?]', ' ',text)
    tokens=text.split()
    numbers=[_COUNT[t] for t in tokens if t in _COUNT and _COUNT[t]<=5]
    sides=[t for t in tokens if t in ('left','right','other','first')]
    if len(numbers)==1 and (tokens.count('both')+tokens.count('each')==1 and
            len(tokens)==2 and re.search(r'\bhands?\b',body)):
        return Hands(numbers[0],numbers[0])
    if len(numbers)!=2 or len(sides)>2 or len(sides)+2!=len(tokens):
        return None
    if not _FINGERS.search(body) and not re.search(r'\b(?:on|with|show|hold|put|raise)\b',body):
        return None
    if not sides and not re.search(r'\b(?:and|both)\b',body):
        return None
    # Side names sometimes arrive after both counts ("two and one, right
    # hand, left hand"). When a single side is given, bind it to its clause.
    if len(sides)==1:
        chunks=re.split(r'\band\b|[,;.]',body)
        if tokens[0]==sides[0] or (len(chunks)>1 and re.search(r'\b'+sides[0]+r'\b',chunks[0])):
            sides.append('other')
        else:
            sides.insert(0,'first')
    if not sides:
        sides=['first','other']
    if sides[0]==sides[1]:
        return None
    if sides[0] in ('left','right'):
        first=sides[0]
    elif sides[1] in ('left','right'):
        first='left' if sides[1]=='right' else 'right'
    else:
        first='right'
    a,b=numbers
    return Hands(a,b) if first=='left' else Hands(b,a)


def hand_clarification(text):
    """Keep unsupported, gesture-only requests out of the text model."""
    if len(text)>320:
        return ''
    body=_hand_words(spoken_direction(text))
    if not (_FINGERS.search(body) and re.match(r'^'+_DIRECTION+r'\b',body)):
        return ''
    if re.fullmatch(fr'{_DIRECTION} (?:{_VALUE}|free)(?: fingers?)? or (?:{_VALUE}|free)(?: fingers?)?',body):
        return 'Which count should I show? Give me one number from zero to ten.'
    # Let legitimate questions, mixed tasks and requests about the caller pass.
    allowed=set(('show me us put stick hold lift raise give make up out in the air with on using of '
                 'hand hands finger fingers fist fists each first both other another right left your '
                 'and then next single a an index middle ring little pinky only just exactly please now some more all together '
                 'at once same time different many both sides apart spread eleven twelve thirteen twenty').split())
    words=re.findall(r"[\w']+",body)
    if any(t not in allowed and t not in _COUNT and not t.isdigit() for t in words):
        return ''
    return ('I couldn’t match that pose. Try “Two fingers on one hand and three on the other”, '
            'or choose Hands → Set both hands. Each hand can show a fist or one to five fingers.')


def mixed_gesture(text):
    """A gesture followed by a separate question must keep its spoken answer."""
    return split_gesture(text)[0]


def split_gesture(text):
    """Keep both the renderer instruction and the independent spoken question."""
    if len(text)>600 or not _FINGERS.search(text.lower()):
        return (), text
    for split in re.finditer(r'(?:[.,!?;]\s*|\s+(?:and |then |and then ))'
                             r'(?=(?:tell|explain|say|read|describe|ask|what|how|why|who|when|where|can you|'
                             r'(?:\w+ ){0,5}(?:something|some (?:stuff|things)) (?:else )?you can do)\b)',
                             text,re.I):
        steps=hand_sequence(text[:split.start()])
        if steps and steps!=(Hands(),):
            return steps, text[split.end():].strip()
    return (), text


def invites_demo(text):
    """Only a caller inviting a performance lets Zero improvise a hand cue."""
    if len(text)>216:
        return False
    body=spoken_direction(text)
    return bool(re.fullmatch(
        r"(?:show(?: me| us)?|do|try) (?:something|some(?:thing)? (?:cool|fun|clever|neat|awesome|amazing)"
        r"(?: stuff| tricks?| moves?| things?| shit)?|a (?:trick|demo))"
        r"(?: with your (?:hands|fingers))?(?:[, ]+(?:and )?say (?:some stuff|something))?",body))


def offered_count(reply):
    """Recognise Zero's own spoken count on an invited demonstration.

    Only a fixed set of local poses is possible. Never run commands in
    generated prose, citations, or an unrelated question about counting.
    """
    match=re.search(r"\b(count(?:ing)? (?:down from |up to |to |from )"+_VALUE+
                    r"(?: (?:to|through) "+_VALUE+r")?) (?:on|with|using) (?:my|our) fingers\b",
                    reply[:340],re.I)
    if not match or re.search(r"\b(?:can't|cannot|not|don't|never|won't|wouldn't|couldn't)\b",
                              reply[:match.start()].casefold().replace('’',"'")):
        return ()
    return _counting(match[1].lower().replace('counting ','count ')+' on your fingers')


def _spoken_hand(body,previous):
    """Handle short follow-ups and restarts without scanning unrelated prose."""
    if previous:
        body=re.sub(r'^(?:now[, ]+)?(?:make (?:it|that)|change (?:it|that) to|try|how about) ', 'now ', body)
        if body in ('again','do it again','hold it there','keep it up','keep them up','hold that pose'):
            body='same again'
        elif body in ('other hand','use the other hand','now use the other hand','switch sides'):
            body='switch hands'
    if not _FINGERS.search(body):
        return body
    body=_hand_words(body)
    # Only an explicit hand request can be repeated without prior context.
    body=re.sub(fr'^({_DIRECTION} .+) again$',r'\1',body)
    body=re.sub(fr'^({_DIRECTION}) all (?:of )?(?:your |the )?(5|five|10|ten) (?:of your )?fingers\b',
                r'\1 \2 fingers',body)
    body=re.sub(fr'^({_DIRECTION} {_DIGIT} fingers?) each$',r'\1 on each hand',body)
    body=re.sub(r'^count (?:with|using) (?:your )?fingers ', 'count on your fingers ',body)
    body=re.sub(r'\b(?:exactly |just |only )+(?=(?:'+_VALUE+r') fingers?\b)','',body)
    body=re.sub(r'\b(?:too|to) fingers\b','two fingers',body)
    body=re.sub(r'\b(?:for|fore) fingers\b','four fingers',body)
    body=re.sub(r'\b(?:(?:one |1 |an? |your )?(?:single |index )|(?:an? |your ))finger\b', 'one finger',body)
    body=re.sub(r'^('+_DIRECTION+r') finger( up)?$',r'\1 one finger',body)
    body=re.sub(r'\b(?:in the air|for me|up there)$','up',body)
    body=re.sub(r'\b(?:stick|put|hold) (?:your )?(?:fingers|hands) up$', 'show hands',body)
    # Keep a deliberate sequence or opposite hands. A repeated final
    # imperative after a restart is a single gesture, not three queued poses.
    last=re.search(fr'(?:^|[ ,.!]+)(?:(?:no|actually|i mean)[ ,]+)?((?:(?:put|hold|raise|show(?: me)?) (?:up )?)'
                   fr'(?:your )?{_VALUE} fingers?(?: up)?(?: (?:with|on) (?:your )?(?:left|right) hand)?)$',body)
    if last and last.start():
        first=body[:last.start()].strip(' ,.!')
        tokens=re.findall(r"[\w']+",first)
        if (tokens and set(tokens)<=_FRAGMENT and not first.endswith(' and') and
                not {'left','right','both'}.intersection(tokens) and _FINGERS.search(first)):
            body=last[1]
    correction=re.fullmatch(fr'((?:show(?: me)?|hold(?: up)?|put|raise) ){_VALUE} fingers?[ ,]+'
                            fr'(?:(?:no|i mean|actually)[ ,]+)+({_VALUE})(?: fingers?)?(?: up)?',body)
    if correction:
        body=correction[1]+correction[2]+' fingers'
    return body


_VERB = re.compile(r'^(?:show(?: me| us)?|hold(?: up)?|lift(?: up)?|raise|put up|put|bring up|stick up|give me|make|count)\s+')
_DOWN = re.compile(r'(?:(?:lower|drop|put down) (?:your )?(?:hands?|arms?)|(?:put )?(?:your )?(?:arms?|hands?) down)')


def _one(part, previous, followup):
    part = re.sub(r'^(?:now |please )+', '', part.strip())
    action = _VERB.match(part)
    if action:
        part = part[action.end():]
    if _DOWN.fullmatch(part):
        return Hands()
    part = re.sub(r'\b(?:your|the|on|with|of|up|out|in)\b', '', part)
    part = ' '.join(part.split())
    matches = list(re.finditer(r'\b(left|right|both|other)\b', part))
    if len(matches) > 1:
        return None
    side = matches[0][1] if matches else ''
    parts = [p for p in part.split() if p != side]
    limbs = [p for p in parts if p in ('arm','arms','hand','hands')]
    if len(limbs) > 1:
        return None
    if limbs:
        parts.remove(limbs[0])
    digits = ' '.join(parts)
    if not action and not followup and not (side and limbs) and not re.fullmatch(
            r'(?:a|[0-5]|one|two|three|four|five) fingers?', digits):
        return None
    if not side and limbs and limbs[0].endswith('s'):
        side = 'both'
    if not digits and (limbs or side):
        number = 5
    elif digits in ('a fist','fist','fists'):
        number = 0
    else:
        match = re.fullmatch(r'(a|[0-5]|zero|one|two|three|four|five)( fingers?)?', digits)
        if not match or (not match[2] and not side and not limbs and not followup):
            return None
        token = match[1]
        number = _COUNT.get(token, 1)
    if side == 'other':
        if not previous or (previous.left is None) == (previous.right is None):
            return None
        side = 'left' if previous.left is None else 'right'
        if not digits:
            number = next(n for n in previous if n is not None)
    if not side:
        side = 'left' if previous and previous.left is not None and previous.right is None else 'right'
    return Hands(number if side != 'right' else None, number if side != 'left' else None)


def sequence_reference(text, steps, presented):
    """Resolve a follow-up while a sequence is playing, even after a stall."""
    if presented is not None:
        return presented
    # During the initial lift, an immediate correction such as "now four"
    # after "left arm then right arm" amends the last side named. A swap
    # or a repeat refers to the first pose coming into view instead.
    if len(steps)==2 and len(text)<=320:
        # Read the time word before _hand_words strips it in full requests.
        body=spoken_direction(text)
        if (re.fullmatch(fr'(?:now|then)[, ]+(?:(?:show me|show us|hold up) )?{_DIGIT}(?: fingers?)?',body)
                or re.fullmatch(fr'(?:now|then) {_DIGIT}(?: fingers?)?',_spoken_hand(body,steps[-1]))):
            return steps[-1]
    return steps[0]


_HAND_ADDRESS = re.compile(
    r'^\s*(?:(?:hi|hey|hello|ok(?:ay)?|please)[\s,.!]+)?'
    r'(?:(?:agent )?zero|a[. ]?i\.? person)\b[\s,:.!–—-]+', re.I)
_OPEN_FINGERS = re.compile(
    r'(?:show(?: me| us)?|hold(?: up)?|put(?: up)?|raise|spread(?: out)?) '
    r'(?:all (?:of )?)?(?:your |the )?fingers(?: up)?'
    r'(?: (?:on|with|of) (?:your )?(?:(?:both|each) (?:of your )?hands?|(left|right|one) hand))?')


def hand_sequence(text, previous=None):
    """Only consume complete directions. Never silently drop a compound question."""
    if len(text) > 320:
        return ()
    text,addressed=_HAND_ADDRESS.subn('',text)
    # In this position "zero" is a count. The shared speech normaliser
    # otherwise strips it as a trailing address to Agent Zero.
    text=re.sub(r'\b(hold\s+up|show\s+(?:me|us))\s+zero\b',r'\1 0',text,flags=re.I)
    body=spoken_direction(re.sub(r'^\s*sir[ ,.!]+','',text,flags=re.I))
    body=_spoken_hand(_PIN.sub('',body),previous)
    # A bare "show me two" could be asking for examples. Only resolve it
    # after a pose or when the caller explicitly addresses the performer.
    short=re.fullmatch(fr'(?:now[, ]+)?(hold up|show me|show us) ({_VALUE})',body)
    if short and (short[1]=='hold up' or addressed or (previous and previous!=Hands())):
        body='show '+short[2]+' fingers'
    opened=_OPEN_FINGERS.fullmatch(body)
    if opened:
        body='show '+{'left':'left hand','right':'right hand','one':'hand'}.get(opened[1],'hands')
    elif re.fullmatch(r'open (?:both |your |both your |both of your )?hands',body):
        return (Hands(5,5),)
    if re.fullmatch(r'(?:show(?: me)?|give(?: me)?|make|do|flash) (?:a |the )?(?:peace|victory|v) sign',body):
        return (Hands(None,2),)
    if _DOWN.fullmatch(body):
        return (Hands(),)
    if previous and body in ('switch hands','swap hands','other side','now switch hands','now swap hands'):
        return (Hands(previous.right,previous.left),)
    if previous and body in ('same again','do that gesture again','repeat that gesture'):
        return (previous,)
    if previous and None not in previous and body in (
            'right hand, left hand','right hand left hand','left hand, right hand','left hand right hand'):
        return (previous if body.startswith('right') else Hands(previous.right,previous.left),)
    if (_FINGERS.search(body) or (previous and body.startswith('count ')) or
            body.startswith(('count down from ','count from ')) or
            re.fullmatch(fr'(?:now[, ]+)?count (?:up )?to {_VALUE}',body)):
        counts=_counting(body)
        if counts:
            return counts
    total = re.fullmatch(r'(?:now )?(?:show(?: me)?|hold(?: up)?|put(?: up)?|raise) (?:your )?(6|7|8|9|10|six|seven|eight|nine|ten) fingers(?: up)?(?: on both hands)?', body)
    if total:
        return (_total(_COUNT[total[1]]),)
    pair=_paired(body)
    if pair is not None:
        return (pair,)
    body=re.sub(r'\b(?:on|in|with|using) (?:one|1|a single) hand\b','on hand',body)
    if not re.search(r'\b(?:arms?|hands?|fingers?|fists?)\b', body):
        if not previous or not body.startswith(('now ', 'then ', 'the other ', 'other ')):
            return ()
    body = re.sub(r'^(?:then |now,? )', 'now ', body)
    body = re.sub(r'\b(?:first|next)\b(?=,? (?:and )?then )', '', body)
    body = re.sub(r'\s+,', ',', body)
    body = re.sub(r'\b(?:left(?: arm| hand)? and (?:your )?right|right(?: arm| hand)? and (?:your )?left) (arms?|hands?)\b', r'both \1', body)
    steps = []
    for phrase in re.split(r'(?:[,.;]?\s+(?:and )?then\s+|[,.;]\s*)', body):
        parts = phrase.split(' and ')
        together = None
        for part in parts:
            if len(steps) >= 8:
                return ()
            step = _one(part, previous, bool(steps) or bool(previous and part.startswith(('now ', 'the other ', 'other '))))
            if step is None:
                return ()
            if together and any(a is not None and b is not None for a,b in zip(together,step)):
                together = None
            if together and step != Hands() and together != Hands():
                step = Hands(*(a if b is None else b for a,b in zip(together,step)))
                steps.pop()
            steps.append(step)
            previous = together = step
    return tuple(steps)


BEAT = 2.05
MOVE = .46
LIFT = .68
HOLD = 4.15


def gesture_length(steps):
    return (HOLD if len(steps)==1 else len(steps)*BEAT) + LIFT


def hand_pose(steps, seconds):
    """Return a label and interpolated joint parameters, or None once lowered."""
    if not steps or seconds >= gesture_length(steps):
        return None
    t = max(0., seconds)
    beat = HOLD if len(steps)==1 else BEAT
    index = int(t/beat)
    start = steps[index-1] if index else Hands()
    end = steps[index] if index < len(steps) else Hands()
    duration = LIFT if any((a is None)!=(b is None) for a,b in zip(start,end)) else MOVE
    f = min(1., (t-index*beat)/duration)
    f = f*f*(3-2*f)
    pose = {'seconds':t}
    for side,a,b in zip(('left','right'), start, end):
        pose[side] = (1-f)*(a is not None) + f*(b is not None)
        pose[side+'_count'] = (a if b is None else b) or 0
        if a is not None and b is not None:
            pose[side+'_count'] = a + f*(b-a)
    label = 'Lowering hands' if end==Hands() else end.description()
    if None not in end and sum(end)>5:
        label = f'{sum(end)} fingers · Left {end.left} · Right {end.right}'
    return label, pose
