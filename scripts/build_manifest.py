"""Generate or verify the shareable source manifest. Standard library only."""
import argparse,hashlib
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
IGNORED_DIRS={'.git','__pycache__','.venv','venv','runtime','state','backups','tmp','dist'}
IGNORED_SUFFIXES={'.pyc','.pyo','.sqlite','.sqlite3','.db','.jsonl','.zip','.exe','.dll'}
IGNORED_NAMES={'SHA256SUMS.txt','auth.json','mcp_config.json','installation.json','runtime-source.json'}

def lines():
    result=[]
    for path in sorted(ROOT.rglob('*')):
        rel=path.relative_to(ROOT)
        if not path.is_file() or IGNORED_DIRS.intersection(rel.parts) or path.suffix.lower() in IGNORED_SUFFIXES or path.name in IGNORED_NAMES:continue
        result.append(hashlib.sha256(path.read_bytes()).hexdigest()+'  '+rel.as_posix())
    return result

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--check',action='store_true');args=parser.parse_args()
    expected='\n'.join(lines())+'\n'
    manifest=ROOT/'SHA256SUMS.txt'
    if args.check:
        assert manifest.read_text(encoding='utf-8')==expected,'Manifest differs; run python scripts/build_manifest.py'
        print('Manifest verified')
    else:
        manifest.write_text(expected,encoding='utf-8');print('Manifest generated')
