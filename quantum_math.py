"""Exact state-vector checks for small circuits on a classical CPU."""
import math
import re


_COMMAND = re.compile(r'(?i)^/quantum(?:\s+|$)')
_SQRT_HALF = 1 / math.sqrt(2)
_MATRICES = {
    'h': (_SQRT_HALF, _SQRT_HALF, _SQRT_HALF, -_SQRT_HALF),
    'x': (0, 1, 1, 0),
    'y': (0, -1j, 1j, 0),
    'z': (1, 0, 0, -1),
    's': (1, 0, 0, 1j),
    't': (1, 0, 0, complex(_SQRT_HALF, _SQRT_HALF)),
}
_CONTROLLED = {'cx': 'x', 'cz': 'z'}
_HELP = ('Use /quantum 2 | h 0 | cx 0 1 to check a Bell circuit. '
         'Use 1–8 qubits, at most 64 gates, and H, X, Y, Z, S, T, CX or CZ. '
         'Qubit 0 is the rightmost bit in each result.')


def simulate(qubits, gates):
    """Apply named gates to the zero state and return complex amplitudes."""
    if not 1 <= qubits <= 8 or len(gates) > 64:
        raise ValueError('Use 1–8 qubits and at most 64 gates.')
    state = [0j] * (1 << qubits)
    state[0] = 1 + 0j
    for name, targets in gates:
        controlled = name in _CONTROLLED
        if name not in _MATRICES and not controlled:
            raise ValueError(f'Unknown gate {name}. Use H, X, Y, Z, S, T, CX or CZ.')
        if (len(targets) != (2 if controlled else 1) or len(set(targets)) != len(targets)
                or any(not 0 <= index < qubits for index in targets)):
            raise ValueError(f'{name.upper()} needs distinct qubit indices between 0 and {qubits - 1}.')
        target = 1 << targets[-1]
        control = 1 << targets[0] if controlled else 0
        a, b, c, d = _MATRICES[_CONTROLLED.get(name, name)]
        for low in range(len(state)):
            if not low & target and (not control or low & control):
                high = low | target
                before, after = state[low], state[high]
                state[low], state[high] = a * before + b * after, c * before + d * after
    return state


def quantum_reply(text):
    """Handle the explicit command locally. Natural-language requests use the model."""
    text = text.strip()
    match = _COMMAND.match(text)
    if not match:
        return None
    try:
        if len(text) > 1800:
            raise ValueError('The circuit command is too long.')
        size, *operations = (part.strip() for part in text[match.end():].split('|'))
        if not size:
            return _HELP
        if not re.fullmatch(r'[1-8]', size):
            raise ValueError('Start with the number of qubits, from 1 to 8.')
        gates = []
        for operation in operations:
            tokens = operation.lower().split()
            if len(tokens) < 2 or any(not re.fullmatch(r'[0-7]', token) for token in tokens[1:]):
                raise ValueError('Write each gate with numeric qubit indices, for example h 0 or cx 0 1.')
            gates.append((tokens[0], tuple(map(int, tokens[1:]))))
        qubits = int(size)
        state = simulate(qubits, gates)
    except ValueError as exc:
        return f'{exc}\n\n{_HELP}'
    probabilities = [abs(amplitude) ** 2 for amplitude in state]
    order = sorted((i for i, probability in enumerate(probabilities) if probability > 1e-12),
                   key=lambda i: (-probabilities[i], i))
    lines = ['Local state-vector check. Measurement probabilities (qubit 0 is rightmost):']
    for index in order[:16]:
        amplitude = state[index]
        lines.append(f'|{index:0{qubits}b}⟩: {probabilities[index]:.5%}, amplitude {amplitude:.6g}')
    if len(order) > 16:
        lines.append(f'{len(order) - 16} more outcomes, totalling {math.fsum(probabilities[i] for i in order[16:]):.5%}.')
    lines.append(f'Total probability: {math.fsum(probabilities):.6%}.')
    return '\n'.join(lines)
