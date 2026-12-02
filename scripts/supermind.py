#!/usr/bin/env python3
"""Invoke the unmodified official entry point; metadata only, no output logging."""
import os,subprocess,sys,time
from pathlib import Path
root=Path(__file__).resolve().parents[1]
if __name__=='__main__':
    if not sys.argv[1:] or sys.argv[1] in ('-h','--help'):
        print('Usage: python scripts/supermind.py OFFICIAL_SUBCOMMAND [OPTIONS]\nSee skills/official/supermind/SKILL.md. Outputs are controlled by official arguments.'); raise SystemExit(0)
    if sys.argv[1]=='sync-files' and '--local-path' not in sys.argv[2:]:
        print('Explicit --local-path required to prevent uploading the entire project.',file=sys.stderr); raise SystemExit(2)
    os.environ.setdefault('JUPYTER_WORKDIR','mcp/supermind_autonomous_research_phase01')
    start=time.monotonic(); rc=subprocess.call([sys.executable,str(root/'skills/official/supermind/scripts/run.py'),*sys.argv[1:]],cwd=root)
    print(f'command={sys.argv[1]} exit={rc} elapsed_seconds={time.monotonic()-start:.2f}',file=sys.stderr); raise SystemExit(rc)
