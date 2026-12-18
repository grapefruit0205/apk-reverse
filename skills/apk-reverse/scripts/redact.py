#!/usr/bin/env python3
"""Filter common credentials and personal identifiers from UTF-8 text logs."""

import argparse
import re
import sys

MASK = '[redacted]'
HEADERS = re.compile(r'(?im)^([ \t]*(?:set-cookie|cookie|(?:proxy-)?authorization)\s*:\s*)[^\r\n]+')
ASSIGNMENT = re.compile(
    r"""(?ix)(\b(?:access[_-]?token|refresh[_-]?token|token|api[_-]?key|password|passwd|secret|sessionid|serial|authorization|cookie)\b"""
    r"""["']?\s*[:=]\s*)(?:"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|[^\s&,;]+)""")
PATTERNS = (
    re.compile(r'(?i)\b(?:bearer|basic)[ \t]+[a-z0-9._~+/=-]+'),
    re.compile(r'\b(?:gh[pousr]_|github_pat_|sk-)[\w-]{12,}'),
    re.compile(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]{2,}'),
    re.compile(r'(?<!\d)(?:\+82[- ]?|0)1[016789][- ]?\d{3,4}[- ]?\d{4}(?!\d)'),
    re.compile(r'(?i)(?:/home/|/Users/|[a-z]:[\\/]Users[\\/])[^/\\\s]+'),
)


def redact(text):
    text = HEADERS.sub(lambda m: m[1] + MASK, text)
    for pattern in PATTERNS:
        text = pattern.sub(MASK, text)
    return ASSIGNMENT.sub(lambda m: m[1] + MASK, text)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', help='UTF-8 log file, or - for stdin')
    args = parser.parse_args()
    try:
        if args.log == '-':
            for line in sys.stdin:
                sys.stdout.write(redact(line))
        else:
            with open(args.log, encoding='utf-8', errors='replace') as stream:
                for line in stream:
                    sys.stdout.write(redact(line))
    except OSError as exc:
        parser.error(exc.strerror or 'cannot read input')


if __name__ == '__main__':
    main()
