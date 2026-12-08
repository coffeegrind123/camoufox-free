#!/usr/bin/env python3
"""Fetch the bundled llvmpipe, a release asset rather than repo content.

A Linux x86_64 browser ships its own llvmpipe under mesa/, built on CI from
browser/mesa/ (.github/workflows/mesa.yml): stock llvmpipe takes 64 transform
feedback components, recorded Windows devices capture 120 and Linux ones up
to 128, so on a host rendering WebGL in software a program those devices link
failed to link. It also takes a 32768 viewport and 8191-pixel points, where
stock llvmpipe stops at 16384 and 256. The launcher loads it only where the
host's own WebGL is llvmpipe (capabilities.json "softwareGl").

scripts/data/mesa-bundle.json pins the asset by size and sha256, as the font
bundle is pinned (scripts/fetch-fonts.py); a mismatched download fails here.

Usage:
    python3 scripts/fetch-mesa.py              # download + verify the archive
    python3 scripts/fetch-mesa.py --extract    # ...and unpack to bundle/mesa/
    python3 scripts/fetch-mesa.py --check      # verify only; non-zero if absent
    python3 scripts/fetch-mesa.py stage DIR    # extract if needed, copy to DIR/mesa
"""

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tarfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPEC = os.path.join(REPO, 'scripts', 'data', 'mesa-bundle.json')
BUNDLE_DIR = os.path.join(REPO, 'bundle')
TARGET = os.path.join(BUNDLE_DIR, 'mesa')
STAMP = os.path.join(TARGET, '.bundle-sha256')


def load_spec():
    with open(SPEC, encoding='utf-8') as fh:
        return json.load(fh)


def digest(path, chunk=1 << 20):
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for block in iter(lambda: fh.read(chunk), b''):
            h.update(block)
    return h.hexdigest()


def archive_path(spec):
    return os.path.join(BUNDLE_DIR, spec['asset'])


def verify(spec, path, quiet=False):
    """True when `path` is the archive this commit pins."""
    if not os.path.exists(path):
        return False
    size = os.path.getsize(path)
    if size != spec['size']:
        if not quiet:
            print(f'size mismatch: have {size}, expected {spec["size"]}', file=sys.stderr)
        return False
    got = digest(path)
    if got != spec['sha256']:
        if not quiet:
            print(f'sha256 mismatch:\n  have     {got}\n  expected {spec["sha256"]}', file=sys.stderr)
        return False
    return True


def download(spec, path):
    print(f'fetching {spec["url"]}', file=sys.stderr)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.part'
    if subprocess.run(['curl', '-fL', '--retry', '3', '-o', tmp, spec['url']]).returncode != 0:
        sys.exit('mesa bundle download failed')
    os.replace(tmp, path)


def already_extracted(spec):
    try:
        with open(STAMP, encoding='utf-8') as fh:
            return fh.read().strip() == spec['sha256'] and os.path.exists(
                os.path.join(TARGET, 'lib', 'libEGL.so.1'))
    except OSError:
        return False


def extract(spec, path):
    if os.path.isdir(TARGET):
        shutil.rmtree(TARGET)
    with tarfile.open(path, 'r:xz') as tf:
        # Pinned by sha256 above; still refuse anything that escapes bundle/mesa/.
        root = os.path.realpath(BUNDLE_DIR) + os.sep
        for member in tf.getmembers():
            dest = os.path.realpath(os.path.join(BUNDLE_DIR, member.name))
            if not (dest + os.sep).startswith(os.path.realpath(TARGET) + os.sep) or not dest.startswith(root):
                sys.exit(f'refusing to extract outside bundle/mesa/: {member.name}')
            if member.issym() and os.path.isabs(member.linkname):
                sys.exit(f'refusing an absolute symlink: {member.name} -> {member.linkname}')
        # Checked above; 'data' would also refuse the symlinks the libraries need.
        try:
            tf.extractall(BUNDLE_DIR, filter='fully_trusted')
        except TypeError:  # Python without extraction filters
            tf.extractall(BUNDLE_DIR)
    # Written last: a crash mid-extract leaves no stamp, so the tree is redone.
    with open(STAMP, 'w', encoding='utf-8') as fh:
        fh.write(spec['sha256'] + '\n')


def ensure(spec, extract_too):
    path = archive_path(spec)
    if extract_too and already_extracted(spec):
        return
    if not verify(spec, path, quiet=True):
        download(spec, path)
        if not verify(spec, path):
            sys.exit('downloaded mesa bundle does not match scripts/data/mesa-bundle.json')
    if extract_too:
        extract(spec, path)


def stage(spec, dest_dir):
    """Copy bundle/mesa/ to DEST/mesa, symlinks kept, as package.py does."""
    ensure(spec, True)
    dest = os.path.join(dest_dir, 'mesa')
    if os.path.isdir(dest):
        shutil.rmtree(dest)
    shutil.copytree(TARGET, dest, symlinks=True, ignore=shutil.ignore_patterns('.bundle-sha256'))
    print(f'staged mesa {spec["version"]} -> {dest}', file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('command', nargs='?', choices=['stage'])
    ap.add_argument('dir', nargs='?')
    ap.add_argument('--extract', action='store_true', help='unpack to bundle/mesa/ after verifying')
    ap.add_argument('--check', action='store_true', help='verify only; exit non-zero if missing/corrupt')
    args = ap.parse_args()
    spec = load_spec()
    if args.command == 'stage':
        if not args.dir:
            ap.error('stage needs a directory')
        stage(spec, args.dir)
    elif args.check:
        sys.exit(0 if verify(spec, archive_path(spec)) else 1)
    else:
        ensure(spec, args.extract)


if __name__ == '__main__':
    main()
