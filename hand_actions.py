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
    body=re.sub(r'^(?:(?:ok(?:ay)?|so|well|hey|hi|hello|please|um|uh|alright|(?:agent )?zero)[ ,.!]+)+','',body)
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
        span=re.sub(r'(?: fingers?| (?:on|with|using) (?:your )?(?:fingers|hands?|right hand|left hand))$', '',span)
    match=re.fullmatch(fr'({_VALUE})\s*(?:to|through|up to|[-–])\s*({_VALUE})',span)
    if match:
        a,b=(_COUNT[t] for t in match.groups())
    elif body.startswith('count ') and re.fullmatch(fr'(?:up )?to {_VALUE}',span):
        a,b=1,_COUNT[span.split()[-1]]
    else:
        return ()
    left='left hand' in body
    if max(a,b)>5 and (left or 'right hand' in body):
        return ()
    step=1 if b>=a else -1
    return tuple(Hands(n) if left else _total(n) for n in range(a,b+step,step))


def _spoken_hand(body,previous):
    """Handle short follow-ups and restarts without scanning unrelated prose."""
    if previous:
        body=re.sub(r'^(?:now[, ]+)?(?:make (?:it|that)|change (?:it|that) to|try|how about) ', 'now ', body)
        if body in ('again','do it again','hold it there','keep it up','hold that pose'):
            body='same again'
        elif body in ('other hand','use the other hand','now use the other hand','switch sides'):
            body='switch hands'
    if not _FINGERS.search(body):
        return body
    body=re.sub(r'\b(?:exactly |just |only )+(?=(?:'+_VALUE+r') fingers?\b)','',body)
    body=re.sub(r'\b(?:too|to) fingers\b','two fingers',body)
    body=re.sub(r'\b(?:for|fore) fingers\b','four fingers',body)
    body=re.sub(r'\b(?:one |1 |an? |your )?(?:single |index )finger\b', 'one finger',body)
    body=re.sub(r'^(show(?: me)?|hold(?: up)?|raise|put(?: up)?) (?:your )?finger( up)?$',r'\1 one finger',body)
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
                            fr'(?:no|i mean|actually)[ ,]+({_VALUE})(?: fingers?)?(?: up)?',body)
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


def hand_sequence(text, previous=None):
    """Only consume complete directions. Never silently drop a compound question."""
    if len(text) > 320:
        return ()
    body = _spoken_hand(spoken_direction(text),previous)
    if _DOWN.fullmatch(body):
        return (Hands(),)
    if previous and body in ('switch hands','swap hands','other side','now switch hands'):
        return (Hands(previous.right,previous.left),)
    if previous and body in ('same again','do that gesture again','repeat that gesture'):
        return (previous,)
    if (_FINGERS.search(body) or (previous and body.startswith('count ')) or
            body.startswith(('count down from ','count from '))):
        counts=_counting(body)
        if counts:
            return counts
    total = re.fullmatch(r'(?:now )?(?:show(?: me)?|hold(?: up)?|put(?: up)?|raise) (?:your )?(6|7|8|9|10|six|seven|eight|nine|ten) fingers(?: up)?(?: on both hands)?', body)
    if total:
        return (_total(_COUNT[total[1]]),)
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
