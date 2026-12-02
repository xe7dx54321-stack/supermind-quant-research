import json,subprocess,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[2]
def test_doctor_json():
    p=subprocess.run([sys.executable,str(ROOT/'scripts/doctor.py'),'--json'],capture_output=True,text=True,cwd=ROOT)
    assert p.returncode == 0, p.stdout
    checks={c['name']:c['status'] for c in json.loads(p.stdout)}
    assert checks['files']=='PASS' and checks['remote']=='SKIP'
def test_no_unscoped_sync():
    p=subprocess.run([sys.executable,str(ROOT/'scripts/supermind.py'),'sync-files'],capture_output=True,text=True,cwd=ROOT)
    assert p.returncode==2
