#!/usr/bin/env python3
"""Entry-level APK diff: what actually changed between two builds.

Two jobs, both recurring:

  1. **Audit a build you did not produce.** Given an original and a
     "cracked"/"modded" copy, this lists every entry that differs, every entry
     the author ADDED, and every entry they REMOVED. Added entries under
     `lib/`, `assets/`, or new dex files are the interesting ones -- that is
     where injected payloads live.

  2. **Verify your own build was surgical.** After repacking, the diff against
     the original must contain exactly the entries you intended to touch and
     nothing else. A surprise entry is a bug in your pipeline, not in the app.

It compares *content*, not just sizes: two builds can have identical sizes and
different bytes, and a same-size replacement is exactly the case a careless
comparison misses.

Usage
-----
  python apk_diff.py original.apk modified.apk
  python apk_diff.py original.apk modified.apk --hide-identical
  python apk_diff.py original.apk modified.apk --only 'classes.*\\.dex|lib/.*'
  python apk_diff.py original.apk modified.apk --summary
"""

import argparse
import hashlib
import html
import json
import os
import re
import subprocess
import xml.etree.ElementTree as ET
import zipfile

from capabilities import Probe
from redact import redact

# Directories worth naming explicitly -- this is where injected code lives.
INTERESTING = ("lib/", "assets/", "META-INF/services/")


def snapshot(path):
    """{entry_name: (size, sha256, compress_type, crc)}"""
    out = {}
    with zipfile.ZipFile(path) as z:
        for it in z.infolist():
            if it.is_dir():
                continue
            if it.filename in out:
                raise ValueError("duplicate APK entry")
            with z.open(it) as stream:
                digest = hashlib.file_digest(stream, 'sha256').hexdigest()
            out[it.filename] = (
                it.file_size,
                digest,
                it.compress_type,
                it.CRC,
            )
    return out


def classify(name):
    if re.match(r"^classes\d*\.dex$", name):
        return "dex"
    if name.startswith("META-INF/") and name.endswith((".RSA", ".SF", ".MF", ".DSA", ".EC")):
        return "signature"
    if name.startswith(INTERESTING):
        return "code/assets"
    return "other"


MANIFEST = 'AndroidManifest.xml'


def permissions(path, probe):
    """Return None for unsupported or ambiguous input, including missing tools."""
    with zipfile.ZipFile(path) as archive:
        if MANIFEST not in archive.namelist() or archive.getinfo(MANIFEST).file_size > 8 * 1024 * 1024:
            return None
        data = archive.read(MANIFEST)
    if data.removeprefix(b'\xef\xbb\xbf').lstrip().startswith(b'<'):
        try:
            if b'<!DOCTYPE' in data:
                return None
            root = ET.fromstring(data)
            if root.tag != 'manifest':
                return None
            names = set()
            for item in root:
                if item.tag in ('uses-permission', 'uses-permission-sdk-23', 'uses-permission-sdk-m'):
                    names.add(item.attrib['{http://schemas.android.com/apk/res/android}name'])
            return names
        except (ET.ParseError, KeyError, ValueError, LookupError):
            return None

    aapt = probe.which('aapt')
    if not aapt:
        return None
    try:
        proc = subprocess.run([aapt, 'dump', 'permissions', os.path.abspath(path)], timeout=30,
                              capture_output=True, encoding='utf-8', errors='replace')
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode or not re.search(r'^package:[ \t]*\S+', proc.stdout, re.M):
        return None
    names = set()
    for line in proc.stdout.splitlines():
        if line.lstrip().startswith('uses-permission'):
            match = re.match(r"\s*uses-permission(?:-sdk-\w+)?:\s*(?:name=)?'([^']+)'", line)
            if not match:
                return None
            names.add(match[1])
    return names


def report(args, a, b, changes):
    probe = Probe()
    before, after = (permissions(p, probe) for p in (args.original, args.modified))
    delta = None
    if before is not None and after is not None:
        delta = {'added': sorted(after - before), 'removed': sorted(before - after)}
    manifest = {key: snap[MANIFEST][1] if MANIFEST in snap else None
                for key, snap in (('before', a), ('after', b))}
    result = {
        'schema': 1,
        'status': 'ok' if delta is not None else 'partial',
        'manifest_sha256': manifest,
        'permissions': delta,
        'counts': {key: len(paths) for key, paths in changes.items()},
        'native_libraries': {key: [n for n in paths if n.startswith('lib/') and n.endswith('.so')]
                             for key, paths in changes.items()},
        'entries': changes,
    }

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, str):
            return redact(value)
        return value

    # Only user-controlled strings are identifiers. Keep hexadecimal digests intact.
    for field in ('permissions', 'native_libraries', 'entries'):
        result[field] = clean(result[field])
    return result


def render(result, fmt):
    if fmt == 'json':
        return json.dumps(result, ensure_ascii=False, indent=2)
    lines = ['APK comparison', 'Status: ' + result['status']]
    for group in ('manifest_sha256', 'permissions', 'counts', 'native_libraries', 'entries'):
        lines.extend(['', group.replace('_', ' ').title()])
        if result[group] is None:
            lines.append('  Unknown. Check both manifests and Android SDK aapt availability.')
            continue
        for key, value in result[group].items():
            if isinstance(value, list):
                lines.append(f'  {key} ({len(value)})')
                lines.extend('    ' + json.dumps(v, ensure_ascii=False) for v in value)
            else:
                lines.append(f'  {key}: {"missing" if value is None else value}')
    body = '\n'.join(lines)
    if fmt == 'markdown':
        return '# APK comparison\n\n' + '\n'.join('    ' + line for line in lines[1:])
    return ('<!doctype html><html lang="en"><meta charset="utf-8"><title>APK comparison</title>'
            '<style>body{margin:3rem auto;max-width:70rem;background:#f5f7fa;color:#183650}'
            'pre{white-space:pre-wrap;overflow-wrap:anywhere;font:16px/1.6 monospace}</style>'
            '<body><pre>' + html.escape(body) + '</pre></body></html>')


def main():
    ap = argparse.ArgumentParser(description="Entry-level APK diff.")
    ap.add_argument("original")
    ap.add_argument("modified")
    ap.add_argument("--only", help="regex: restrict output to matching entry names")
    ap.add_argument("--hide-identical", action="store_true",
                    help="omit the identical-count line")
    ap.add_argument("--summary", action="store_true",
                    help="counts only, no per-entry listing")
    ap.add_argument("--max", type=int, default=200,
                    help="max entries listed per section (default 200)")
    ap.add_argument("--format", choices=("json", "markdown", "html"), help="complete masked report")
    ap.add_argument("--output", help="create a new UTF-8 report file (requires --format)")
    args = ap.parse_args()
    if args.output and not args.format:
        ap.error("--output requires --format")
    if args.format and (args.only or args.summary or args.hide_identical or args.max != 200):
        ap.error("text display filters cannot be applied to complete reports")

    try:
        a = snapshot(args.original)
        b = snapshot(args.modified)
    except Exception as e:
        ap.error("error reading APK: %s" % redact(str(e)))

    only_a = sorted(set(a) - set(b))
    only_b = sorted(set(b) - set(a))
    common = sorted(set(a) & set(b))
    changed = [n for n in common if a[n][1] != b[n][1]]

    if args.format:
        changes = {'added': only_b, 'removed': only_a, 'changed': changed}
        try:
            body = render(report(args, a, b, changes), args.format)
            if args.output:
                with open(args.output, 'x', encoding='utf-8') as stream:
                    print(body, file=stream)
            else:
                print(body)
        except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
            ap.error(redact(str(exc)))
        return

    try:
        rx = re.compile(args.only) if args.only else None
    except re.error as exc:
        ap.error(str(exc))

    def keep(n):
        return rx.search(n) if rx else True

    def sha(path, n):
        return a[n][1][:16] if n in a else b[n][1][:16]

    print("A (original) %s  entries=%d" % (args.original, len(a)))
    print("B (modified) %s  entries=%d" % (args.modified, len(b)))
    print("")
    print("only in A (removed)  : %d" % len(only_a))
    print("only in B (added)    : %d" % len(only_b))
    print("content changed      : %d" % len(changed))
    if not args.hide_identical:
        print("identical            : %d" % (len(common) - len(changed)))
    print("")

    # Signature entries always differ; say so once instead of listing them.
    sig_only = [n for n in (only_a + only_b) if classify(n) == "signature"]
    if sig_only:
        print("(note: %d signature entries account for most of the add/remove noise)"
              % len(sig_only))

    if args.summary:
        return

    if only_b:
        print("\n=== ADDED in B  (injection candidates) ===")
        shown = 0
        for n in only_b:
            if not keep(n) or classify(n) == "signature":
                continue
            print("  + %-52s %9d B  [%s]" % (n, b[n][0], classify(n)))
            shown += 1
            if shown >= args.max:
                print("  ... (truncated)")
                break

    if only_a:
        print("\n=== REMOVED from A ===")
        shown = 0
        for n in only_a:
            if not keep(n) or classify(n) == "signature":
                continue
            print("  - %-52s %9d B  [%s]" % (n, a[n][0], classify(n)))
            shown += 1
            if shown >= args.max:
                print("  ... (truncated)")
                break

    if changed:
        print("\n=== CONTENT CHANGED ===")
        shown = 0
        for n in changed:
            if not keep(n):
                continue
            sa, sb = a[n], b[n]
            cmark = "" if sa[2] == sb[2] else "  ctype %d->%d" % (sa[2], sb[2])
            same_size = "  (SAME SIZE)" if sa[0] == sb[0] else ""
            print("  ~ %-52s A %9d %s  B %9d %s%s%s"
                  % (n, sa[0], sa[1][:16], sb[0], sb[1][:16], same_size, cmark))
            shown += 1
            if shown >= args.max:
                print("  ... (truncated)")
                break
        if any(a[n][0] == b[n][0] for n in changed if keep(n)):
            print("\n  (SAME SIZE means the change is not a length difference --")
            print("   a size-only comparison would have missed it entirely)")

    if not (only_a or only_b or changed):
        print("no differences at all")


if __name__ == "__main__":
    main()
