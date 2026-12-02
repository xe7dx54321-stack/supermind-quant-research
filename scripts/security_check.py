#!/usr/bin/env python3
"""Heuristic checks; never prints matching contents."""
import os,re,subprocess,ssl
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
PATTERNS=[re.compile(rb'\bsk-[A-Za-z0-9_-]{16,}\b'),re.compile(rb'(?i)(?:api[_-]?key|authorization|jupyter[_-]?token)\s*[:=]\s*["\x27]?[A-Za-z0-9_./+-]{20,}')]
def scan():
    findings=[]
    for base,dirs,files in os.walk(ROOT):
        dirs[:]=[d for d in dirs if d not in {'.git','.venv','__pycache__','.pytest_cache','.local'}]
        for name in files:
            path=Path(base)/name
            if path.stat().st_size>2_000_000: continue
            try: data=path.read_bytes()
            except OSError: continue
            if any(p.search(data) for p in PATTERNS): findings.append(str(path.relative_to(ROOT)))
    tracked=subprocess.run(['git','ls-files','--cached','-z'],cwd=ROOT,capture_output=True).stdout.split(b'\0')
    for raw in tracked:
        if not raw: continue
        if raw==b'.env' or raw.startswith(b'.env.') and raw!=b'.env.example':
            findings.append('sensitive tracked configuration')
        blob=subprocess.run(['git','show',':'+os.fsdecode(raw)],cwd=ROOT,capture_output=True)
        if blob.returncode==0 and any(p.search(blob.stdout) for p in PATTERNS):
            findings.append('staged file: '+os.fsdecode(raw))
    tls_ok=ssl.create_default_context().verify_mode==ssl.CERT_REQUIRED and ssl.create_default_context().check_hostname
    if os.environ.get('PYTHONHTTPSVERIFY')=='0': tls_ok=False
    return findings,tls_ok
if __name__=='__main__':
    findings,tls=scan(); print('potential secret locations:', ', '.join(findings) if findings else 'none'); print('Python TLS verification:', 'enabled' if tls else 'FAIL'); print('Note: heuristic scan cannot prove third-party client TLS behavior.')
    raise SystemExit(bool(findings) or not tls)
