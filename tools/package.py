"""Bundle only explicit application paths. The runtime must come from a clean distribution."""
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED

ROOT = Path(__file__).resolve().parents[1]
VERSION = '1.0.4'

def build(output):
    files = [ROOT / name for name in (
        'app.py', 'ThunderBird.exe', 'Diagnose.cmd', 'LICENSE', 'COPYRIGHT', 'docs/Legacy-MIT.txt', 'docs/Guide.html', 'docs/Guide.pdf',
        'docs/AI.md', 'docs/Notices.md', 'CHANGELOG.md')]
    for key in ('src/*.py','assets/*.png','assets/*.svg','assets/*.ico','assets/*.qss','runtime/**/*'):
        files.extend(p for p in ROOT.glob(key) if p.is_file() and '__pycache__' not in p.parts)
    for name in ['runtime/pythonw.exe','runtime/python.exe','runtime/LICENSE.txt','runtime/GPL-3',
                 'runtime/LGPL-3','assets/bird.png','assets/check.png','assets/night.png',
                 'assets/style.qss','src/app.py','src/health.py','src/health_ui.py']:
        if ROOT/name not in files:
            raise FileNotFoundError(name)
    target=Path(output)/f'ThunderBird-{VERSION}-win64.zip'
    target.parent.mkdir(parents=True,exist_ok=True)
    with ZipFile(target,'w',ZIP_DEFLATED,compresslevel=5) as z:
        for path in sorted(files):
            if path.is_symlink() or path.suffix in {'.ini','.sqlite3','.log','.env'}:
                raise ValueError(path)
            z.write(path,'ThunderBird/'+path.relative_to(ROOT).as_posix())
    with ZipFile(target) as z:
        if z.testzip():
            raise ValueError('Corrupt archive')
    return target

if __name__=='__main__':
    print(build(ROOT/'dist'))
