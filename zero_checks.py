"""Small, bounded local checks for structured parts of Agent Zero answers."""
import ast
from fractions import Fraction
from graphlib import TopologicalSorter
import json
import operator
import re


_GRAPH = ('Extract the dependency graph from the task as JSON. Keys are the individual task IDs. '
          'Each value is a list of its direct prerequisites. If tasks share prerequisites, record them '
          'separately. Include every task, even ones with no prerequisites. Ignore output formatting instructions.')
_CALC = ('Translate the math question into one arithmetic expression for a calculator. Return JSON with '
         'just one key, expression, a string of numbers, parentheses and + - * / **. Do not calculate, '
         'simplify, explain or include any equals sign. For probability use exact fractions and model '
         'draws individually. Ignore output formatting instructions.')
_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv}


def _value(node):
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        result = Fraction(str(node.value))
    elif isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
        result = _value(node.operand) * (-1 if isinstance(node.op, ast.USub) else 1)
    elif isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        result = _OPS[type(node.op)](_value(node.left), _value(node.right))
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        exponent = _value(node.right)
        if exponent.denominator != 1 or abs(exponent) > 24:
            raise ValueError('Unsupported exponent')
        result = _value(node.left) ** int(exponent)
    else:
        raise ValueError('Unsupported arithmetic')
    if max(result.numerator.bit_length(), result.denominator.bit_length()) > 320:
        raise ValueError('Result exceeds local calculator bounds')
    return result


def arithmetic(expression):
    """Only numeric literals and basic arithmetic. Never execute model text."""
    if not isinstance(expression, str) or not re.fullmatch(r'[0-9. ()+*/-]{1,192}', expression):
        raise ValueError('Invalid expression')
    tree = ast.parse(expression.strip(), mode='eval')
    if not isinstance(tree.body, ast.BinOp) or len(list(ast.walk(tree))) > 96:
        raise ValueError('Expected a short calculation')
    return _value(tree.body)


def schedule(graph, question):
    if not isinstance(graph, dict) or not 2 <= len(graph) <= 40:
        raise ValueError('Invalid dependency map')
    for name, deps in graph.items():
        if not (re.fullmatch(r'[\w.-]{1,32}', name) and re.search(r'(?<!\w)'+re.escape(name)+r'(?!\w)', question)
                and isinstance(deps, list) and all(isinstance(d, str) and d in graph for d in deps)):
            raise ValueError('Unknown task ID')
    planner = TopologicalSorter(graph)
    planner.prepare()
    levels = []
    while planner.is_active():
        ready = planner.get_ready()
        levels.append(sorted(ready))
        planner.done(*ready)
    return levels


def check_kind(question):
    if re.search(r'\b(?:parallel|prerequisites?|dependencies|concurrent(?:ly)?|execution order)\b', question, re.I):
        return 'graph'
    if re.search(r'\d', question) and re.search(r'\b(?:probability|odds|chance|expected value|calculate|'
                                                r'percentage|sum|product)\b|\d\s*[*+/×÷]\s*\d', question, re.I):
        return 'math'


def structured_check(url, payload, cancel, emit, stream, kind):
    """The model proposes inputs. Python checks the calculation or task order."""
    question = payload['messages'][-1]['content']
    if cancel.is_set() or not question or len(question)>3000:
        return ''
    emit('status', 'Checking task dependencies…' if kind=='graph' else 'Checking the calculation…')
    messages = [{'role':'system', 'content':_GRAPH if kind=='graph' else _CALC},
                {'role':'user', 'content':question}]
    options = dict(payload['options'], num_predict=384, temperature=0)
    check = dict(payload, messages=messages, options=options, format='json', think=False)
    raw = ''
    try:
        for event in stream(url, check, cancel):
            if cancel.is_set():
                raise InterruptedError()
            if event.get('error'):
                return ''
            raw += event.get('message', {}).get('content') or ''
            if len(raw)>2800:
                return ''
            if event.get('done'):
                data = json.loads(raw)
                if kind=='graph':
                    levels = schedule(data, question)
                    order = ' then '.join(' + '.join(level) for level in levels)
                    groups = [' and '.join(level) for level in levels if len(level)>1]
                    return ('Earliest valid stages for extracted dependencies: '+order+'. '
                            'Tasks ready together in a shared stage: '+('; '.join(groups) or 'none')+'.')
                if isinstance(data, dict):
                    expression = data.get('expression')
                    value = arithmetic(expression)
                    return f'Local calculator result for the proposed expression: {expression} = {value} ({float(value):.10g}).'
    except InterruptedError:
        raise
    except (ValueError, SyntaxError, ArithmeticError, RuntimeError, OSError, TypeError):
        pass
    return ''
