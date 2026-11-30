#!/usr/bin/env python3
"""Entry point of the benchmark's triggers for the systemd timer (agent-bench.service, PLN1179): runs bench/trigger.py
of the plugin this file belongs to (the copy ~/.claude/skills/agent points at), with the same arguments."""
import os, runpy, sys

PLUGIN = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.realpath(__file__)))))
TARGET = os.path.join(PLUGIN, 'bench', 'trigger.py')

if __name__ == '__main__':
    if not os.path.isfile(TARGET):
        sys.exit(f'bench_trigger: {TARGET} nao existe nesta copia do plugin')
    sys.argv[0] = TARGET
    runpy.run_path(TARGET, run_name='__main__')
