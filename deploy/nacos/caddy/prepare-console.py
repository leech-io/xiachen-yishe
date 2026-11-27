#!/usr/bin/env python3
"""Prepare the pinned Nacos 2.5.5 console for an independent HTTP Basic gate.

Keep Nacos' AccessToken, but omit the explicit Authorization assignment that
replaces browser Basic credentials. Unknown console bundles fail closed.
"""
import argparse
import hashlib
import os
from pathlib import Path
import tempfile
import urllib.request

SOURCE_SHA256 = '0681ab43f1a9ce2f0794659ad827ee88b92c5d7f585a6356f3c398bbb60d88fa'
AUTH_ASSIGNMENT = b'Authorization:localStorage.getItem("token")||void 0,'


def remove_conflicting_header(source: bytes) -> bytes:
    if source.count(AUTH_ASSIGNMENT) != 1:
        raise ValueError('Expected exactly one console Authorization assignment')
    return source.replace(AUTH_ASSIGNMENT, b'', 1)


def prepare(source: bytes) -> bytes:
    if hashlib.sha256(source).hexdigest() != SOURCE_SHA256:
        raise ValueError('Nacos console differs from approved 2.5.5; review before upgrading')
    return remove_conflicting_header(source)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    with urllib.request.urlopen('http://127.0.0.1:18848/nacos/js/main.js', timeout=15) as response:
        patched = prepare(response.read())
    args.output.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix='.nacos-main-', dir=args.output.parent)
    try:
        with os.fdopen(fd, 'wb') as stream:
            stream.write(patched)
        os.chmod(temporary, 0o600)
        os.replace(temporary, args.output)
    finally:
        Path(temporary).unlink(missing_ok=True)
    print('PASS: pinned Nacos 2.5.5 console compatibility resource prepared')


if __name__ == '__main__':
    main()
