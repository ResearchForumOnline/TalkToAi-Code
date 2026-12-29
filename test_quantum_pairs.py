"""Check the sparse circuit evaluator against a full state-vector traversal."""
import cmath
from itertools import combinations
import math
import random
import struct
import unittest

from quantum_math import _pairs, quantum_reply, simulate
from quantum_pairs import BASES


def _dense(qubits, gates):
    """Independent gate values and the original order of complex operations."""
    root = 1 / math.sqrt(2)
    matrices = {
        'h': (root, root, root, -root),
        'x': (0, 1, 1, 0),
        'y': (0, -1j, 1j, 0),
        'z': (1, 0, 0, -1),
        's': (1, 0, 0, 1j),
        't': (1, 0, 0, complex(root, root)),
    }
    state = [0j] * (1 << qubits)
    state[0] = 1 + 0j
    for name, operands in gates:
        gate = {'cx': 'x', 'cz': 'z', 'ccx': 'x', 'cp': 'p'}.get(name, name)
        if gate in ('rx', 'ry', 'rz', 'p'):
            *operands, angle = operands
            if gate == 'p':
                matrix = (1, 0, 0, cmath.exp(1j * angle))
            elif gate == 'rz':
                phase = cmath.exp(0.5j * angle)
                matrix = (phase.conjugate(), 0, 0, phase)
            else:
                co, si = math.cos(angle / 2), math.sin(angle / 2)
                matrix = (co, -si, si, co) if gate == 'ry' else (co, -1j * si, -1j * si, co)
        elif gate != 'swap':
            matrix = matrices[gate]
        target = 1 << operands[-1]
        controls = sum(1 << q for q in operands[:-1])
        for low in range(len(state)):
            if low & target or low & controls != controls:
                continue
            if gate == 'swap':
                high = low ^ (target | controls)
                state[low], state[high] = state[high], state[low]
            else:
                high = low | target
                x, y = state[low], state[high]
                a, b, c, d = matrix
                state[low], state[high] = a * x + b * y, c * x + d * y
    return state


class QuantumPairsTests(unittest.TestCase):
    def test_every_width_target_and_control_set(self):
        self.assertEqual(set(BASES), {i for i in range(256) if 1 <= i.bit_count() <= 3})
        for n in range(1, 9):
            for target in range(n):
                bit = 1 << target
                for size in range(3):
                    for controls in combinations([q for q in range(n) if q != target], size):
                        mask = sum(1 << q for q in controls)
                        lows = [i for i in range(1 << n) if not i & bit and i & mask == mask]
                        self.assertEqual(_pairs(n, bit, mask), tuple((i, i | bit) for i in lows))
                        if size == 1:
                            swaps = tuple((i, i ^ (bit | mask)) for i in lows)
                            self.assertEqual(_pairs(n, bit, mask, True), swaps)

    def compare(self, width, circuit):
        actual = simulate(width, circuit)
        expected = _dense(width, circuit)
        self.assertEqual(len(actual), 1 << width)
        for i, (got, want) in enumerate(zip(actual, expected)):
            # Signed zeros affect the printed complex amplitude too.
            self.assertEqual(struct.pack('dd', got.real, got.imag),
                             struct.pack('dd', want.real, want.imag), (width, i, got, want))
        self.assertAlmostEqual(math.fsum(abs(z) ** 2 for z in actual), 1, places=12)

    def test_all_gates_at_full_length(self):
        rng = random.Random(997)
        for width in range(1, 9):
            names = ['h', 'x', 'y', 'z', 's', 't', 'p', 'rx', 'ry', 'rz']
            if width > 1:
                names.extend(('cx', 'cz', 'cp', 'swap'))
            if width > 2:
                names.append('ccx')
            for trial in range(10):
                gates = []
                for step in range(64):
                    name = names[step % len(names)] if trial == 0 else rng.choice(names)
                    size = 3 if name == 'ccx' else 2 if name in ('cx', 'cz', 'cp', 'swap') else 1
                    args = tuple(rng.sample(range(width), size))
                    if name in ('rx', 'ry', 'rz', 'p', 'cp'):
                        args += (rng.choice((0., -0., math.pi, -math.pi / 2, rng.uniform(-15, 15))),)
                    gates.append((name, args))
                self.compare(width, gates)

    def test_sparse_branches_interference_and_tiny_amplitudes(self):
        self.compare(1, [('h', (0,)), ('y', (0,)), ('y', (0,))])
        self.compare(8, [('h', (0,))] + [('cx', (0, i)) for i in range(1, 8)])
        self.compare(8, [('x', (0,)), ('swap', (0, 7)), ('ry', (2, 1e-150)), ('ccx', (7, 2, 3))])
        for angle in (0., -0., 3 * math.pi / 2, -6.4, 1e100):
            self.compare(4, [('ry', (1, angle)), ('rx', (0, -angle)), ('h', (3,)), ('cp', (1, 2, angle))])
        self.assertIn('Expected probabilities match',
                      quantum_reply('/quantum 2 | h 0 | cx 0 1 | expect 00=1/2 11=1/2'))

    def test_bounds_remain_explicit(self):
        for n in (0, 9):
            with self.assertRaisesRegex(ValueError, '1–8 qubits'):
                simulate(n, [])
        with self.assertRaisesRegex(ValueError, 'at most 64 gates'):
            simulate(8, [('h', (7,))] * 65)
        for name, operands in [('x', ()), ('cp', (0, 0, .25)), ('ccx', (0, 2, 2)),
                               ('swap', (-1, 0)), ('cx', (8, 0)), ('h', (8,)), ('ry', (0,))]:
            with self.assertRaisesRegex(ValueError, 'distinct qubit indices'):
                simulate(8, [(name, operands)])
        for value in (math.nan, math.inf, -math.inf):
            with self.assertRaisesRegex(ValueError, 'finite angle'):
                simulate(1, [('rz', (0, value))])
        with self.assertRaisesRegex(ValueError, 'Unknown gate'):
            simulate(1, [('unknown', (0,))])


if __name__ == '__main__':
    unittest.main()
