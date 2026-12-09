"""Bounded exact claim selection, adapted from the ResearchForumOnline evidence-graph paper."""

from decimal import Decimal
from itertools import combinations
import json
import re


_COMMAND = re.compile(r"^/evidence(?:\s+|$)", re.I)
_ID = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,19}\Z")
_MAX_CLAIMS = 12
EXAMPLE = """ /evidence
{
  "budget": 3,
  "claims": [
    {"id": "A", "utility": 5, "cost": 2, "risk": 1, "source": "Direct observation"},
    {"id": "B", "utility": 4, "cost": 2, "risk": 1, "source": "Second account"},
    {"id": "C", "utility": 2, "cost": 1, "risk": 0, "source": "Independent record"}
  ],
  "requires": [["C", "A"]],
  "conflicts": [["A", "B"]],
  "supports": [["A", "C"]]
}""".lstrip()
_HELP = """**Evidence check**

Paste a JSON object after `/evidence`. Give it a review `budget` and up to 12 `claims`, each with an `id`, `utility`, `cost`, `risk`, and optional `source`. Use `requires` pairs in dependent → prerequisite order, `conflicts` for incompatible claims, and `supports` for corroborating pairs.

The local checker compares every feasible selection. You supply the claims, sources, and scores. The result ranks those inputs under your assumptions."""


def _number(value, name, *, whole=False):
    if type(value) is int or (not whole and isinstance(value, Decimal) and value.is_finite()
                              and value.as_tuple().exponent in (0, -1, -2)):
        if 0 <= value <= (1200 if name == 'budget' else 100):
            return value
    raise ValueError(f'Give {name} a non-negative {"whole number" if whole else "number with up to two decimal places"} in range.')


def _pairs(graph, key, ids):
    pairs = graph.get(key, [])
    if not isinstance(pairs, list) or len(pairs) > 132:
        raise ValueError(f'Give {key} as a list of claim ID pairs.')
    found = set()
    for pair in pairs:
        if (not isinstance(pair, list) or len(pair) != 2 or
                any(not isinstance(item, str) or item not in ids for item in pair) or pair[0] == pair[1]):
            raise ValueError(f'Every {key} pair must name two different claims.')
        found.add(tuple(pair if key == 'requires' else sorted(pair)))
    return found


def _rank(graph):
    if not isinstance(graph, dict) or set(graph) - {'budget', 'claims', 'requires', 'conflicts', 'supports',
                                                   'risk_weight', 'support_bonus'}:
        raise ValueError('Use budget, claims, and optional requires, conflicts, supports, risk_weight, support_bonus.')
    claims = graph.get('claims')
    budget = _number(graph.get('budget'), 'budget', whole=True)
    if not isinstance(claims, list) or not 1 <= len(claims) <= _MAX_CLAIMS:
        raise ValueError('Give 1 to 12 claims.')
    risk_weight = _number(graph.get('risk_weight', Decimal('0.65')), 'risk_weight')
    support_bonus = _number(graph.get('support_bonus', Decimal('1.25')), 'support_bonus')
    weights, costs, sources = {}, {}, {}
    for row in claims:
        key = row.get('id') if isinstance(row, dict) else None
        if not isinstance(key, str) or not _ID.fullmatch(key) or key in weights:
            raise ValueError('Every claim needs a unique ID of up to 20 letters, digits, underscores or hyphens.')
        if set(row) - {'id', 'utility', 'cost', 'risk', 'source'}:
            raise ValueError('Use id, utility, cost, risk, and optional source for each claim.')
        source = row.get('source', '')
        if not isinstance(source, str) or len(source) > 240:
            raise ValueError('Each source label must fit within 240 characters.')
        sources[key] = ' '.join(source.split())
        costs[key] = _number(row.get('cost'), 'cost', whole=True)
        weights[key] = _number(row.get('utility'), 'utility') - risk_weight * _number(row.get('risk'), 'risk')
    requires, conflicts, supports = (_pairs(graph, key, weights) for key in ('requires', 'conflicts', 'supports'))
    choices = []
    ids = sorted(weights)
    for count in range(len(ids) + 1):
        for keys in combinations(ids, count):
            selected = set(keys)
            cost = sum(costs[key] for key in keys)
            if (cost > budget or any(a in selected and b not in selected for a, b in requires)
                    or any(a in selected and b in selected for a, b in conflicts)):
                continue
            score = sum(weights[key] for key in keys) + support_bonus * sum(
                a in selected and b in selected for a, b in supports)
            choices.append((score, cost, keys))
    choices.sort(key=lambda row: (-row[0], row[1], row[2]))
    return choices, sources


def _formatted(value):
    return format(Decimal(value).normalize(), 'f')


def _labels(keys):
    return ', '.join('`' + key + '`' for key in keys) or 'empty set'


def evidence_reply(text):
    """Return an auditable result for an explicit command, or None for ordinary chat."""
    body = text.strip()
    match = _COMMAND.match(body)
    if not match:
        return None
    if len(body) == match.end():
        return _HELP
    try:
        if len(body) > 10000:
            raise ValueError('The evidence graph must fit within 10,000 characters.')
        graph = json.loads(body[match.end():], parse_float=Decimal)
        choices, sources = _rank(graph)
    except (ValueError, ArithmeticError, RecursionError) as exc:
        message = 'Enter a valid JSON evidence graph.' if isinstance(exc, (json.JSONDecodeError, ArithmeticError, RecursionError)) else str(exc)
        return '**Evidence check**\n\n' + message
    score, cost, best = choices[0]
    lines = [
        '**Evidence check · exact local solver**',
        f'Best selection: {_labels(best)}. Score {_formatted(score)}, review cost {cost}.',
        f'Compared {len(choices)} feasible selections out of {2 ** len(sources)}.',
    ]
    ties = sum(row[0] == score for row in choices)
    if ties > 1:
        lines.append(f'{ties} selections share the top score. Lower cost, then claim ID order, breaks ties.')
    if len(choices) > 1:
        alternate_score, _, alternate = choices[1]
        lines.append(f'Next selection: {_labels(alternate)}. Score gap {_formatted(score - alternate_score)}.')
    for key in best:
        if sources[key]:
            source = re.sub(r"([\\`*_[\]<>!])", r"\\\1", sources[key])
            lines.append(f'Source supplied for `{key}`: {source}')
    lines.append('Scores reflect the inputs and constraints you supplied.')
    return '\n\n'.join(lines)
