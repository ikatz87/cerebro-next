"""Verify the entire CT-02 sidecar against an independently supplied manifest digest."""

import argparse
import hashlib
import os
from pathlib import Path
import re
import stat


def walk_error(error):
    raise error


def verify(root, expected):
    if not re.fullmatch('[0-9a-f]{64}', expected):
        raise ValueError('Invalid sidecar manifest SHA-256')
    manifest = root / 'SHA256SUMS'
    data = manifest.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError('Sidecar manifest SHA-256 mismatch')
    entries = {}
    for line in data.decode('ascii').splitlines():
        match = re.fullmatch(r'([0-9a-f]{64})  ([A-Za-z0-9_.+-]+(?:/[A-Za-z0-9_.+-]+)*)', line)
        if not match:
            raise ValueError('Invalid sidecar manifest entry')
        digest, name = match.groups()
        if name in entries or name in {'SHA256SUMS', '.next-transfer-sha256'} or any(p in {'.', '..'} for p in name.split('/')):
            raise ValueError('Invalid sidecar manifest path')
        entries[name] = digest
    if not entries:
        raise ValueError('Empty sidecar manifest')
    files = set()
    for folder, directories, names in os.walk(root, onerror=walk_error):
        for name in directories:
            if (Path(folder) / name).is_symlink():
                raise ValueError('Symlink directory in sidecar')
        for name in names:
            path = Path(folder) / name
            info = path.lstat()
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                raise ValueError('Unsafe sidecar file')
            relative = path.relative_to(root).as_posix()
            if relative == 'SHA256SUMS':
                continue
            if relative == '.next-transfer-sha256':
                if path.read_text() != f'{expected}  SHA256SUMS\n':
                    raise ValueError('Sidecar transfer receipt differs')
                continue
            if entries.get(relative) != hashlib.sha256(path.read_bytes()).hexdigest():
                raise ValueError(f'Unexpected or corrupted sidecar file: {relative}')
            files.add(relative)
    if files != entries.keys():
        raise ValueError('Sidecar files are missing')
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sha256', required=True)
    args = parser.parse_args()
    try:
        print('Verified CT-02 sidecar: ' + verify(Path(__file__).resolve().parents[2], args.sha256))
    except (OSError, ValueError) as error:
        parser.exit(1, f'Sidecar verification failed: {error}\n')


if __name__ == '__main__':
    main()
