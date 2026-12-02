#!/usr/bin/env python3
import argparse,json,os,subprocess,sys
from pathlib import Path
import yaml
from security_check import scan
ROOT=Path(__file__).resolve().parents[1]
def checks(remote=False):
    out=[]
    def add(name,status,detail): out.append(dict(name=name,status=status,detail=detail))
    needed=['README.md','AGENTS.md','PROJECT_STATUS.md','config/project.yaml','config/supermind.yaml','config/environment.yaml','manifests/supermind_skill_manifest.json','skills/official/supermind/scripts/run.py']
    missing=[x for x in needed if not (ROOT/x).exists()]; add('files','FAIL' if missing else 'PASS',missing or 'required entry files exist')
    add('venv','PASS' if sys.prefix!=sys.base_prefix and Path(sys.prefix)==ROOT/'.venv' else 'FAIL',sys.version.split()[0])
    try:
        for name in ['project','supermind','environment']:
            with (ROOT/'config'/f'{name}.yaml').open() as f: assert isinstance(yaml.safe_load(f),dict)
        add('config','PASS','YAML readable')
    except Exception as e: add('config','FAIL',type(e).__name__)
    add('credential','PASS' if os.getenv('MGLLM_API_KEY') else 'PARTIAL','present' if os.getenv('MGLLM_API_KEY') else 'not present in current process')
    git=subprocess.run(['git','rev-parse','--is-inside-work-tree'],cwd=ROOT,capture_output=True,text=True)
    add('git','PASS' if git.returncode==0 else 'FAIL','repository present' if git.returncode==0 else 'repository missing')
    findings,tls=scan(); add('security','FAIL' if findings or not tls else 'PARTIAL','heuristic scan and Python TLS; official client TLS requires separate evidence')
    if remote:
        binary=Path(os.environ.get('LUMI_SUPERMIND_MCI_ROOT',str(Path(os.environ.get('SUPERMIND_MCP_HOME',str(Path.home()/'.supermind-mcp')))/'bin')))/'macos/arm64/supermind-mci'
        if not os.getenv('MGLLM_API_KEY') or not binary.is_file():
            add('remote','SKIP','Credential or existing client missing; no installation attempted')
        else:
            env=os.environ.copy(); env.setdefault('JUPYTER_WORKDIR','mcp/supermind_autonomous_research_phase01')
            try:
                proc=subprocess.run([sys.executable,str(ROOT/'skills/official/supermind/scripts/run.py'),'doctor'],cwd=ROOT,env=env,capture_output=True,text=True,timeout=90)
                add('remote','PASS' if proc.returncode==0 else 'FAIL',f'official doctor exit {proc.returncode}; output suppressed')
            except subprocess.TimeoutExpired: add('remote','UNKNOWN','official doctor timed out')
    else: add('remote','SKIP','not requested')
    return out
if __name__=='__main__':
    p=argparse.ArgumentParser(); p.add_argument('--json',action='store_true'); p.add_argument('--remote',action='store_true'); a=p.parse_args(); result=checks(a.remote)
    print(json.dumps(result,ensure_ascii=False,indent=2) if a.json else '\n'.join(f"{x['status']}: {x['name']} — {x['detail']}" for x in result)); raise SystemExit(any(x['status']=='FAIL' for x in result))
