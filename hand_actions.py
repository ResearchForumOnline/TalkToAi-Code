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


_NUMBERS = dict(zip('zero one two three four five'.split(), range(6)))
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
        number = int(token) if token.isdigit() else _NUMBERS.get(token, 1)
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
    body = ' '.join(text.lower().split()).strip(' ,.!?')
    body = re.sub(r'^(?:(?:hey |hi )?zero[, ]+|please |(?:can|could|would|will) you )+', '', body)
    body = re.sub(r'[, ]+(?:please|sir|zero)$', '', body)
    if _DOWN.fullmatch(body):
        return (Hands(),)
    if previous and body in ('switch hands','swap hands','other side','now switch hands'):
        return (Hands(previous.right,previous.left),)
    if previous and body in ('same again','do that gesture again','repeat that gesture'):
        return (previous,)
    if re.fullmatch(r'count (?:from (?:1|one) )?to (?:10|ten) (?:on|with) (?:your )?(?:fingers|hands)', body):
        return tuple(Hands(i-5 if i>5 else None,min(i,5)) for i in range(1,11))
    total = re.fullmatch(r'(?:show(?: me)?|hold up|raise) (6|7|8|9|10|six|seven|eight|nine|ten) fingers(?: on both hands)?', body)
    if total:
        value = int(total[1]) if total[1].isdigit() else 6 + 'six seven eight nine ten'.split().index(total[1])
        return (Hands(value-5, 5),)
    if re.fullmatch(r'count (?:down )?from (?:5|five) to (?:1|one)(?: on your fingers)?', body):
        return tuple(Hands(None, i) for i in range(5,0,-1))
    if re.fullmatch(r'count (?:from (?:1|one) )?to (?:5|five) (?:on|with) (?:your )?(?:fingers|(?:(?:left|right) )?hand)', body):
        return tuple(Hands(i,None) if 'left' in body else Hands(None,i) for i in range(1,6))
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


def hand_pose(steps, seconds):
    """Return a label and interpolated joint parameters, or None once lowered."""
    if not steps or seconds >= len(steps)*BEAT + LIFT:
        return None
    t = max(0., seconds)
    index = int(t/BEAT)
    start = steps[index-1] if index else Hands()
    end = steps[index] if index < len(steps) else Hands()
    duration = LIFT if any((a is None)!=(b is None) for a,b in zip(start,end)) else MOVE
    f = min(1., (t-index*BEAT)/duration)
    f = f*f*(3-2*f)
    pose = {'seconds':t}
    for side,a,b in zip(('left','right'), start, end):
        pose[side] = (1-f)*(a is not None) + f*(b is not None)
        pose[side+'_count'] = (a if b is None else b) or 0
        if a is not None and b is not None:
            pose[side+'_count'] = (1-f)*a + f*b
    return ('Lowering hands' if end==Hands() else end.description()), pose
