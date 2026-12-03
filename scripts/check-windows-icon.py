"""Check the actual default icon resources in the Windows application and installer."""
from pathlib import Path
import struct
import sys

import pefile


def expected_images(ico):
    data = ico.read_bytes()
    count = struct.unpack_from('<H', data, 4)[0]
    images = {}
    for index in range(count):
        width, height, _, _, _, _, size, offset = struct.unpack_from('<BBBBHHII', data, 6 + 16 * index)
        if width == height:
            images[width or 256] = data[offset:offset+size]
    return images


def check(exe, expected):
    with pefile.PE(str(exe), fast_load=True) as pe:
        pe.parse_data_directories(directories=[pefile.DIRECTORY_ENTRY['IMAGE_DIRECTORY_ENTRY_RESOURCE']])
        types = {entry.id: entry.directory for entry in pe.DIRECTORY_ENTRY_RESOURCE.entries}
        def contents(entry):
            data = entry.directory.entries[0].data.struct
            return pe.get_data(data.OffsetToData, data.Size)
        group = contents(types[14].entries[0])
        icons = {entry.id: entry for entry in types[3].entries}
        matched = set()
        for index in range(struct.unpack_from('<H', group, 4)[0]):
            width, _, _, _, _, _, _, identifier = struct.unpack_from('<BBBBHHIH', group, 6 + index * 14)
            size = width or 256
            if expected.get(size) == contents(icons[identifier]):
                matched.add(size)
        if not {16, 32, 48, 256} <= matched:
            raise ValueError(f'{exe.name}: the default Windows icon did not contain the expected Agent Zero images: {sorted(matched)}')
        print(exe.name, 'verified Agent Zero icon sizes', sorted(matched))


if __name__ == '__main__':
    expected = expected_images(Path(__file__).resolve().parents[1] / 'assets/store/agent-zero.ico')
    for path in sys.argv[1:]:
        check(Path(path), expected)
