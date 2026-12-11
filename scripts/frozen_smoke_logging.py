"""Capture early frozen-import failures only for the explicit offline self-check."""
import os
import sys
import traceback

if "--smoke-test" in sys.argv:
    index = sys.argv.index("--smoke-test") + 1
    if index < len(sys.argv):
        log = open(sys.argv[index] + ".log", "w", encoding="utf-8", buffering=1)
        sys.stdout = sys.stderr = log

        def smoke_exception(kind, value, tb):
            traceback.print_exception(kind, value, tb, file=log)
            log.flush()
            os._exit(1)

        sys.excepthook = smoke_exception
