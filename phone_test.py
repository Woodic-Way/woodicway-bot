#!/usr/bin/env python3
"""Alias for woodic_daily.py (the real phone tester). All logic lives in
woodic_daily.py so there is exactly one implementation to maintain."""
import sys

from woodic_daily import main, self_test

if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    else:
        sys.exit(main())
