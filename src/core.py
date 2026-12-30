"""Configuration and read-only inventory. No Jellyfin or media writes."""
import json
import ntpath
import os
import tempfile
from pathlib import Path

DEFAULT = dict(version=1, folders=[], extensions="mkv mp4 avi ts m4v mov webm m2ts wmv mpg mpeg flv vob")
TYPES = ["Сериалы", "Фильмы", "Мультсериалы", "Другое"]


def validate(data):
    if not isinstance(data, dict) or set(data) != set(DEFAULT) or data["version"] != 1:
        raise ValueError("Неподдерживаемая конфигурация")
    if not isinstance(data["folders"], list) or not isinstance(data["extensions"], str):
        raise ValueError("Неверный формат параметров")
    ext = data["extensions"].split()
    if not ext or any(not x.isalnum() for x in ext):
        raise ValueError("Перечислите расширения через пробел без точек")
    paths = []
    for f in data["folders"]:
        if (not isinstance(f, dict) or set(f)-{"single"} != {"src", "dst", "kind", "on"} or type(f.get("single",False))!=bool
                or f["kind"] not in TYPES or type(f["on"]) is not bool
                or not isinstance(f["src"], str) or not isinstance(f["dst"], str)):
            raise ValueError("Неверный формат папки")
        for key in (["src","dst"] if f["dst"] else ["src"]):
            raw = f[key]
            if not os.path.isabs(raw) or "\0" in raw or (os.name == "nt" and not Path(raw).drive):
                raise ValueError("Укажите полный путь к папке")
            path = Path(os.path.abspath(raw))
            for prev, role in paths:
                if key == role == 'dst' and prev == path:
                    continue
                if prev == path or prev in path.parents or path in prev.parents:
                    raise ValueError(f"Папки совпадают или вложены друг в друга\n{prev}\n{path}")
            paths.append((path,key))
    return data


def load(path):
    return validate(json.loads(path.read_text(encoding="utf-8-sig")))


def save(path, data):
    validate(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as out:
            json.dump(data, out, ensure_ascii=False, indent=2)
            out.flush()
            os.fsync(out.fileno())
        os.replace(temp, path)
    finally:
        Path(temp).unlink(missing_ok=True)


def windows_scan_path(path):
    """Use literal Win32 paths so directory names keep final dots and spaces."""
    path = path.replace('/', '\\')
    if path.startswith(('\\\\?\\', '\\\\.\\')):
        return path
    path = ntpath.normpath(path)
    if path.startswith('\\\\'):
        return '\\\\?\\UNC\\' + path[2:]
    if ntpath.isabs(path) and ntpath.splitdrive(path)[0]:
        return '\\\\?\\' + path
    return path


def describe_error(err):
    if os.name != 'nt' or not err.filename:
        return str(err)
    name = str(err.filename)
    if name.startswith('\\\\?\\UNC\\'):
        name = '\\\\' + name[8:]
    elif name.startswith('\\\\?\\'):
        name = name[4:]
    code = getattr(err, 'winerror', None) or err.errno
    return f'[{code}] {name} — {err.strerror}'


def inventory(data, stop=lambda: False, progress=lambda *args: None, visit=None, ignored=()):
    skip = {os.path.normcase(windows_scan_path(x) if os.name=="nt" else x) for x in ignored}
    suffix = tuple('.'+s.lower() for s in data['extensions'].split())
    rows, errors = [], []
    for f in data['folders']:
        if not f['on']:
            continue
        base = f['src']
        pending = [windows_scan_path(base) if os.name == 'nt' else base]
        count = skipped = problems = 0
        while pending:
            if stop():
                return None
            folder = pending.pop()
            try:
                with os.scandir(folder) as entries:
                    for e in entries:
                        if stop():
                            return None
                        try:
                            if e.is_symlink() or getattr(e, "is_junction", lambda: False)():
                                skipped += 1
                            elif e.is_dir(follow_symlinks=False):
                                if os.path.normcase(e.path) not in skip:
                                    pending.append(e.path)
                            elif e.name.lower().endswith(suffix) and e.is_file(follow_symlinks=False):
                                count += 1
                                if visit:
                                    visit(f,e.path)
                                if count % 250 == 0:
                                    progress(base, count)
                        except OSError as err:
                            errors.append(describe_error(err))
                            problems += 1
            except OSError as err:
                errors.append(describe_error(err))
                problems += 1
        rows.append((base, count, skipped, problems))
    return rows, errors

def check_target(src, dst):
    """Check proposed destinations only, keeping offline settings readable."""
    def device(path):
        actual = windows_scan_path(path) if os.name == 'nt' else path
        return os.stat(actual).st_dev

    if os.name == 'nt':
        a, b = [ntpath.splitdrive(ntpath.normpath(x))[0].casefold() for x in (src,dst)]
        if a != b:
            try:
                if device(src) == device(dst):
                    return
            except FileNotFoundError:
                pass
            raise ValueError('Выберите папку на том же томе, что и источник.')
    try:
        if device(src) != device(dst):
            raise ValueError('Для жёстких ссылок нужен один и тот же том.')
        if not os.path.isdir(dst):
            raise ValueError('Укажите папку, а не файл.')
    except FileNotFoundError:
        # Allow a manually entered future directory. Recheck before any link creation.
        return
