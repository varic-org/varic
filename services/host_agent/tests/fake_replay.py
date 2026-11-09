"""The pause between events keeps their times
apart on a coarse clock."""

import sys
import time

sys.stdin.readline()
with open(sys.argv[1], encoding='utf-8') as events:
    for line in events:
        print(line, end='', flush=True)
        time.sleep(0.03)
