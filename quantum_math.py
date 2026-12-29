"""Deterministic state-vector checks for small circuits on a classical CPU."""
import cmath
from fractions import Fraction
from functools import lru_cache
import math
import re

from quantum_pairs import BASES


_COMMAND = re.compile(r'(?i)^/quantum(?:\s+|$)')
_DIRECT = re.compile(
    r'(?:(?:hi|hey|hello)[ ,]+)?(?:(?:agent )?zero[ ,:]+)?'
    r'(?:simulate|verify|check) (?:a |the )?(?:(bell)|([2-8])[- ]qubit ghz) (?:state|circuit)[.!?]*',
    re.I,
)
_PI_ANGLE = re.compile(r'([+-]?)(?:(\d+)\*)?pi(?:/(\d+))?')
_PROBABILITY = re.compile(r'[+-]?(?:[0-9]{1,16}(?:/[0-9]{1,16}|\.[0-9]{0,16})?|\.[0-9]{1,16})')


# Some interpreters scale complex components separately, so a negative
# scalar times 0j can differ from complex(scalar) times 0j in its zero signs.
_KEEP_SCALARS = any(math.copysign(1., (x * 0j).imag) < 0 for x in (-1, -1.))


def _matrix(a, b, c, d):
    if _KEEP_SCALARS:
        return a, b, c, d
    # Otherwise convert once, before visiting up to 128 pairs.
    return complex(a), complex(b), complex(c), complex(d)


_SQRT_HALF = 1 / math.sqrt(2)
_MATRICES = {
    'h': _matrix(_SQRT_HALF, _SQRT_HALF, _SQRT_HALF, -_SQRT_HALF),
    'x': _matrix(0, 1, 1, 0),
    'y': _matrix(0, -1j, 1j, 0),
    'z': _matrix(1, 0, 0, -1),
    's': _matrix(1, 0, 0, 1j),
    't': _matrix(1, 0, 0, complex(_SQRT_HALF, _SQRT_HALF)),
}
_CONTROLLED = {'cx': ('x', 1), 'cz': ('z', 1), 'ccx': ('x', 2), 'cp': ('p', 1)}
_PARAMETERIZED = {'rx', 'ry', 'rz', 'p', 'cp'}
_GATES = 'H, X, Y, Z, S, T, CX, CZ, CCX, SWAP, RX, RY, RZ, P or CP'
_HELP = ('Try /quantum bell or /quantum ghz 3. To enter your own circuit, use 1–8 qubits and at most '
         f'64 gates ({_GATES}). Qubit 0 is the rightmost bit. For rotations and phase gates, '
         'put the angle in radians after the qubits, for example /quantum 1 | ry 0 pi/2. '
         'Check a predicted distribution with /quantum bell | expect 00=1/2 11=1/2.')


def _rotation(name, angle):
    if not math.isfinite(angle):
        raise ValueError('Use a finite angle in radians, such as pi/2 or 0.25.')
    if name == 'p':
        return _matrix(1, 0, 0, cmath.exp(1j * angle))
    if name == 'rz':
        phase = cmath.exp(0.5j * angle)
        return _matrix(phase.conjugate(), 0, 0, phase)
    cosine, sine = math.cos(angle / 2), math.sin(angle / 2)
    if name == 'rx':
        return _matrix(cosine, -1j * sine, -1j * sine, cosine)
    return _matrix(cosine, -sine, sine, cosine)


@lru_cache(maxsize=384)
def _pairs(qubits, target, controls, swap=False):
    """Compile one immutable schedule, shared across gates and measurements."""
    mask = target | controls
    count = (1 << qubits) >> mask.bit_count()
    # ZMath emits only the free bits, so no state can occur in two pairs.
    # A controlled gate leaves controls set. SWAP moves the sole set bit.
    high = target if swap else mask
    if count == 1:
        return ((controls, high),)
    return tuple((base | controls, base | high) for base in BASES[mask][:count])


def simulate(qubits, gates):
    """Apply named gates to the zero state and return complex amplitudes."""
    if not 1 <= qubits <= 8 or len(gates) > 64:
        raise ValueError('Use 1–8 qubits and at most 64 gates.')
    # Only skip untouched pairs. Tiny nonzero amplitudes and the signs of
    # computed zeros must survive later interference and display.
    empty = 0j
    state = [empty] * (1 << qubits)
    state[0] = 1 + 0j
    for name, operands in gates:
        gate, controls = _CONTROLLED.get(name, (name, 0))
        parameterized = name in _PARAMETERIZED
        if gate not in _MATRICES and not parameterized and name != 'swap':
            raise ValueError(f'Unknown gate {name}. Use {_GATES}.')
        target_count = 2 if name == 'swap' else controls + 1
        targets = operands[:-1] if parameterized else operands
        if (len(targets) != target_count or not 0 <= targets[-1] < qubits
                or target_count > 1 and (len(set(targets)) != target_count
                                         or any(not 0 <= i < qubits for i in targets[:-1]))):
            raise ValueError(f'{name.upper()} needs distinct qubit indices between 0 and {qubits - 1}.')
        target = 1 << targets[-1]
        mask = 1 << targets[0] if target_count > 1 else 0
        if target_count == 3:
            mask |= 1 << targets[1]
        pairs = _pairs(qubits, target, mask, name == 'swap')
        if name == 'swap':
            for low, high in pairs:
                state[low], state[high] = state[high], state[low]
            continue
        a, b, c, d = _rotation(gate, operands[-1]) if parameterized else _MATRICES[gate]
        if gate == 'h':
            for low, high in pairs:
                before, after = state[low], state[high]
                if before is empty and after is empty:
                    continue
                left = a * before  # The first column of H is constant.
                state[low], state[high] = left + b * after, left + d * after
        elif gate in ('rx', 'ry'):
            # Both coefficients of a row can be negative. Compute even
            # an empty pair so its signed zeros match the dense circuit.
            for low, high in pairs:
                before, after = state[low], state[high]
                state[low], state[high] = a * before + b * after, c * before + d * after
        else:
            for low, high in pairs:
                before, after = state[low], state[high]
                if before is empty and after is empty:
                    continue
                state[low], state[high] = a * before + b * after, c * before + d * after
    return state


def _angle(token):
    try:
        match = _PI_ANGLE.fullmatch(token.replace('π', 'pi'))
        if match:
            sign, numerator, denominator = match.groups()
            angle = math.pi * float(Fraction(int(numerator or 1), int(denominator or 1)))
            return -angle if sign == '-' else angle
        return float(token)
    except (ValueError, ZeroDivisionError, OverflowError) as exc:
        raise ValueError('Use a finite angle in radians, such as pi/2 or 0.25.') from exc


def _parse_gate(operation):
    name, *operands = operation.lower().split() if operation else ('',)
    angle = None
    if name in _PARAMETERIZED:
        if len(operands) < 2:
            raise ValueError(f'{name.upper()} needs qubit indices followed by a rotation angle in radians.')
        angle = _angle(operands.pop())
    if not operands or any(not re.fullmatch(r'[0-7]', token) for token in operands):
        raise ValueError('Write each gate with numeric qubit indices, for example h 0 or cx 0 1.')
    indices = tuple(map(int, operands))
    return name, indices if angle is None else (*indices, angle)


def _parse_expected(tokens, qubits):
    expected = {}
    for token in tokens:
        label, separator, value = token.partition('=')
        if not separator or not re.fullmatch(rf'[01]{{{qubits}}}', label):
            raise ValueError(f'Write each expected outcome as a {qubits}-bit label and probability, like '
                             f'{"0" * qubits}=1/2.')
        index = int(label, 2)
        if index in expected:
            raise ValueError(f'Expected outcome {label} appears more than once.')
        if not _PROBABILITY.fullmatch(value):
            raise ValueError('Expected probabilities must be decimals or fractions.')
        try:
            probability = Fraction(value)
        except (ValueError, ZeroDivisionError) as exc:
            raise ValueError('Expected probabilities must be decimals or fractions.') from exc
        if not 0 <= probability <= 1:
            raise ValueError('Each expected probability must be between 0 and 1.')
        expected[index] = float(probability)
    if not math.isclose(math.fsum(expected.values()), 1., rel_tol=0., abs_tol=1e-9):
        raise ValueError('The expected probabilities must add up to 1.')
    return expected


def _basis_check(state, probabilities, qubit):
    pairs = _pairs(len(state).bit_length() - 1, 1 << qubit, 0)
    p0 = math.fsum(probabilities[low] for low, _ in pairs)
    p1 = math.fsum(probabilities[high] for _, high in pairs)
    coherence = sum(state[low] * state[high].conjugate()
                    for low, high in pairs if state[low] and state[high])
    purity = p0 ** 2 + p1 ** 2 + 2 * abs(coherence) ** 2
    return p1, p0 - p1, purity


def quantum_reply(text):
    """Run explicit circuits and direct requests for supported reference circuits locally."""
    text = text.strip()
    match = _COMMAND.match(text)
    direct = _DIRECT.fullmatch(text)
    if not match and not direct:
        return None
    try:
        if len(text) > 1800:
            raise ValueError('The circuit command is too long.')
        specification = text[match.end():].lower() if match else ('bell' if direct[1] else f'ghz {direct[2]}')
        circuit, *operations = (part.strip() for part in specification.split('|'))
        if not circuit:
            return _HELP
        title = ''
        if circuit == 'bell':
            qubits, title = 2, 'Bell Φ+ reference circuit'
        elif preset := re.fullmatch(r'ghz\s+([2-8])', circuit):
            qubits = int(preset[1])
            title = f'{qubits}-qubit GHZ reference circuit'
        elif re.fullmatch(r'[1-8]', circuit):
            qubits = int(circuit)
        else:
            raise ValueError('Start with a qubit count from 1 to 8, bell, or ghz followed by 2 to 8.')
        expected = None
        if operations and operations[-1].split()[:1] == ['expect']:
            expected = _parse_expected(operations.pop().split()[1:], qubits)
        gates = []
        if title:
            gates.append(('h', (0,)))
            gates.extend(('cx', (0, index)) for index in range(1, qubits))
        gates.extend(_parse_gate(operation) for operation in operations)
        state = simulate(qubits, gates)
    except ValueError as exc:
        return f'{exc}\n\n{_HELP}'
    probabilities = [abs(amplitude) ** 2 for amplitude in state]
    order = sorted((i for i, probability in enumerate(probabilities) if probability > 1e-12),
                   key=lambda i: (-probabilities[i], i))
    lines = [title] if title else []
    lines.append('Local state-vector check. Measurement probabilities (qubit 0 is rightmost).')
    for index in order[:16]:
        amplitude = state[index]
        lines.append(f'|{index:0{qubits}b}⟩: {probabilities[index]:.5%}, amplitude {amplitude:.6g}')
    if len(order) > 16:
        lines.append(f'{len(order) - 16} more outcomes, totalling {math.fsum(probabilities[i] for i in order[16:]):.5%}.')
    lines.append(f'Total probability: {math.fsum(probabilities):.6%}.')
    lines.append('Per-qubit measurements and reduced-state purity (1 for a pure qubit, 0.5 for maximally mixed).')
    for qubit in range(qubits):
        p1, z, purity = _basis_check(state, probabilities, qubit)
        lines.append(f'q{qubit} · P(1) {p1:.4%} · ⟨Z⟩ {z:.6f} · purity {purity:.6f}')
    if expected is not None:
        worst = max(range(len(state)), key=lambda index: abs(probabilities[index] - expected.get(index, 0.)))
        predicted = expected.get(worst, 0.)
        if abs(probabilities[worst] - predicted) <= 1e-8:
            lines.append('Expected probabilities match within 1e-8.')
        else:
            lines.append(f'Expected probabilities differ most at |{worst:0{qubits}b}⟩ '
                         f'(expected {predicted:.6%}, computed {probabilities[worst]:.6%}).')
    return '\n'.join(lines)
