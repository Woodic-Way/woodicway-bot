#!/usr/bin/env python3
"""Compatibility entry point with the old Termux habit:

    python -u woodic_daily.py

All logic lives in phone_test.py (reviewed, self-tested). This file only
forwards to it, so there is exactly one implementation to maintain.
"""
import sys

from phone_test import main, self_test

if __name__ == '__main__':
    if sys.argv[1:] == ['--self-test']:
        self_test()
    else:
        sys.exit(main())
