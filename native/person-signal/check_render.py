"""Exercise the compiled speech and hand renderers with generated, device-free inputs."""
from concurrent.futures import ThreadPoolExecutor
import argparse
import ctypes as ct
import hashlib
from pathlib import Path


FLOAT = ct.c_float
PIXEL = ct.c_uint32
PTR = ct.c_void_p
INT = ct.c_int


def check_mouth(lib):
    draw = lib.zero_face_surface
    draw.argtypes = [PTR, PTR, INT, INT, PTR, ct.c_size_t, PTR, ct.c_size_t, PTR, PTR, FLOAT]
    draw.restype = INT
    tile = 224*224
    atlas = (PIXEL*(tile*16))()
    stride = 1 + 5*17*9
    rig = (FLOAT*(stride*16))()
    # Uniform materials let us predict the exact mixed colour after the
    # cheek light correction (clamped to ±42), independently of projection.
    for layer in range(16):
        ct.memset(ct.addressof(atlas) + layer*4*tile, 52 if layer % 2 else 220, 4*tile)
        rig[layer*stride] = layer
        for j in range(17*9):
            first = layer*stride + 1 + 5*j
            x, y = (j//9-8)*10, (j%9-4)*12+48
            rig[first:first+5] = (x, y, 2, 112+x, 56+y)
    camera = (FLOAT*9)(528, 350, 1, 0, 0, 0, 1, 0, 0)

    def render(weights, jaw, small=False, expect_rejection=False):
        w, h = (960, 540) if small else (1056, 792)
        src = (PIXEL*(w*h))()
        ct.memset(src, 128, ct.sizeof(src))
        dst = type(src).from_buffer_copy(src)
        result = draw(dst, src, w, h, atlas, ct.sizeof(atlas), rig, len(rig), camera,
                      (FLOAT*16)(*weights), jaw)
        if expect_rejection:
            assert result == 0 and bytes(src) == bytes(dst)
            return
        assert result == 1
        x, y = (484, 246) if small else (528, 398)
        assert dst[y*w+x+90] == src[y*w+x+90]
        return dst[y*w+x] & 255

    # A row gradient lets us test the actual jaw warp independently of
    # the lip texture. At +132 mm the central hinge moves exactly 20 pixels.
    # With both axes reversed, the displacement must reverse as well.
    width, height = 1056, 792
    gradient = (PIXEL*(width*height))()
    for y in range(height):
        ct.memset(ct.addressof(gradient) + y*width*4, y & 255, width*4)
    for sign in (-1, 1):
        moved = type(gradient).from_buffer_copy(gradient)
        view = (FLOAT*9)(528, 350, sign, 0, 0, 0, sign, 0, 0)
        assert draw(moved, gradient, width, height, atlas, ct.sizeof(atlas), rig, len(rig),
                    view, (FLOAT*16)(1), 20) == 1
        index = (350 + sign*132)*width + 528
        assert moved[index] & 0xffffff == gradient[index - sign*20*width] & 0xffffff
        assert moved[index] >> 24 == gradient[index] >> 24
        for delta in (-151, 151):
            assert moved[index + delta] == gradient[index + delta]

    for small in (False, True):
        assert render([1], -1, small) == 178
        assert render([0, 1], -1, small) == 94
        assert render([0.25, 0.75], 12, small) == 115
        # Noncontiguous IDs must address the original rig row and material.
        assert render([0.25] + [0]*14 + [0.75], 12, small) == 115
        assert render([1/16]*16, 0, small) == 136
        assert render([0.98], 0, small) == 178
    for bad in ([], [0.96], [0.6, 0.45], [-0.1, 1], [float('nan')]):
        render(bad, 0, expect_rejection=True)
    # Reject a bad jaw, vertex or texture coordinate before the first pixel.
    for index in (0, 1, 4, stride-1):
        saved = rig[index]
        rig[index] = float('nan')
        render([1], 0, expect_rejection=True)
        rig[index] = saved
    # The final texture coordinate of the final active row is checked before
    # compositing. An inactive row with bad data must never be sampled.
    sparse = [0]*15 + [1]
    for column in (0, stride-5, stride-4, stride-3, stride-2, stride-1):
        index = 15*stride + column
        saved = rig[index]
        for bad in (-4097, 4097, float('inf'), float('nan')):
            rig[index] = bad
            render(sparse, -1, expect_rejection=True)
        assert render([1], -1) == 178
        rig[index] = saved
    assert render(sparse, -1) == 94
    # Private 2D output and normalized weights must not leak between calls.
    cases = [([1], 178), (sparse, 94), ([1/16]*16, 136)] * 2
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(lambda case: render(case[0], 0), cases)) == [v for _, v in cases]
    print('Speech mesh passed both sizes, 16 layers, sparse rows, invalid inputs and concurrent rendering.')


def check_hands(lib):
    draw = lib.zero_live_arms
    draw.argtypes = [PTR, PTR, INT, INT, PTR, INT, INT, PTR, INT, INT, INT, PTR, INT]
    draw.restype = INT
    w, h = 1088, 800
    tex = (PIXEL*(1122*1402))()
    fabric = (PIXEL*(1254*1254))()
    ct.memset(tex, 78, ct.sizeof(tex))
    ct.memset(fabric, 32, ct.sizeof(fabric))

    def render(case):
        hood, n = case
        pose = [1, 0.33, 0.31, 0.41, 0, 0, 0, 1.09] + [int(i<n) for i in range(5)] + [0, 0]
        if n == 6:
            pose[8:13] = [0.5]*5
        if n == 7:
            pose[8:14] = [0, 0, 0, 0, 1, 1]
        if n == 8:
            pose[8:] = [1, 0, 0, 0, 0.03, 0, 1]
        output = (PIXEL*(w*h))()
        depth = (FLOAT*(w*h))()
        args = (output, depth, w, h, tex, 1122, 1402, fabric, 1254, 1254, hood)
        packet = (FLOAT*30)(*(pose*2))
        assert draw(*args, packet, len(packet)) == 1
        for side in (-1, 1):
            x = round(w/2 + side*0.33*h)
            y = round((1-0.31-0.093)*h)
            assert output[y*w+x] >> 24 > 128
        digest = hashlib.sha256(output).digest()
        # Disjoint hands must produce exactly the union of the independently
        # filtered sides, with no stale data when a band shrinks or grows.
        if n in (0, 5):
            sides = []
            for side in (0, 15):
                single = (FLOAT*30)(*(pose*2))
                single[side] = 0
                layer = type(output)()
                assert draw(layer, *args[1:], single, len(single)) == 1
                sides.append(int.from_bytes(layer, 'little'))
            assert sides[0] & sides[1] == 0
            assert int.from_bytes(output, 'little') == sides[0] | sides[1]
        # A failed packet cannot alter the last composited layer.
        packet[8] = float('nan')
        assert draw(*args, packet, len(packet)) == 0
        assert hashlib.sha256(output).digest() == digest
        return digest

    cases = [(hood, n) for hood in (0, 1) for n in range(9)]
    reference = list(map(render, cases))
    assert len(set(reference)) == len(cases)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(render, reversed(cases))) == reference[::-1]
    print('18 two-hand poses passed with both materials and concurrent rendering.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('library', type=Path)
    args = parser.parse_args()
    renderer = ct.CDLL(str(args.library.resolve(strict=True)))
    check_mouth(renderer)
    check_hands(renderer)
