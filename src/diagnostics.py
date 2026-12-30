"""Read-only comparisons and local reports. No automatic media probing."""
import os
import json
import math
import shutil
import subprocess
from collections import Counter
from datetime import datetime
from html import escape
from pathlib import Path
from core import windows_scan_path
from review import CONFLICT,DUP,LINKED,OMIT,code


def source(e):
    return str(Path(e.src)/e.rel)


def peers(review,e):
    if e.state not in (CONFLICT,DUP):
        return []
    matches={}
    def add(path,reason):
        if path!=source(e):
            matches.setdefault(path,set()).add(reason)
    for slot in e.slots():
        number=code(slot[2],slot[3])
        for path in review.occupied.get(slot,()):
            add(path,number+' уже есть в папке Jellyfin')
        for other in review.candidates.get(slot,()):
            add(source(other),number+' указан в другом исходном файле')
    for other in review.same.get((e.dst,e.uid),()):
        add(source(other),'Совпадают том и идентификатор файла')
    return [(p,' · '.join(sorted(matches[p]))) for p in sorted(matches)]


def report(review,entries,scope,errors):
    rows=[]
    for e in entries:
        other=[dict(path=p,reason=r,media=review.media.get(p)) for p,r in peers(review,e)]
        rows.append(dict(path=source(e),relative=str(e.rel),group=str(Path(*e.group[1])),
            title=e.title,episode=e.number,status=e.state,reason=e.note+(" · "+review.alerts[source(e)] if source(e) in review.alerts else ""),
            target=e.target,new=e.new,media=review.media.get(source(e)),conflicts=other))
    return dict(version='1.0.4',created=datetime.now().astimezone().isoformat(timespec='seconds'),
        root_suggestions=review.suggestions,scope=scope,count=len(rows),statuses=dict(Counter(r['status'] for r in rows)),
        scan_total=len(review.items),scan_errors=errors,scan_gaps=review.gaps,items=rows)


def describe(m):
    if not m:return 'Не проверено'
    if m.get('error'):return m['error']
    secs=m.get('seconds')
    duration='—'
    if secs is not None:
        h,rem=divmod(round(secs),3600)
        duration=f'{h}:{rem//60:02}:{rem%60:02}'
    size=m.get('bytes')
    return ' · '.join([m.get('resolution') or '—',m.get('codec') or '—',duration,
        f'{size/1048576:.1f} МиБ' if size is not None else '—',str(m.get('bitrate') or '—')+' кбит/с',', '.join(m.get('audio',[])) or 'звук —'])


def render(data):
    h=escape
    out=['''<!doctype html><html lang="ru"><meta charset="utf-8">
<title>ThunderBird · Диагностика</title>
<style>body{background:#10141e;color:#eef6ff;font:15px/1.5 "Segoe UI",sans-serif;margin:3%}
small,p{color:#b4c6de}h1,b{color:#62cefc}table{border-collapse:collapse;table-layout:fixed;width:100%}
th,td{padding:12px;vertical-align:top;text-align:left;overflow-wrap:anywhere;border-bottom:1px solid #334056}
th{background:#21435c;position:sticky;top:0}tr:nth-child(odd),input,select{background:#192233}
input,select{padding:10px;border:1px solid #445269;color:white;border-radius:6px;margin:6px}
aside{color:#ffc585;margin-top:8px}summary{cursor:pointer}</style>
<h1>ThunderBird · Диагностика серий</h1>''',
        f"<p>{h(data['created'])} · {h(data['scope'])} · В отчёте {data['count']} из {data['scan_total']}</p>"]
    for title,k in [('Ошибки всей проверки','scan_errors'),('Разрывы всей проверки','scan_gaps')]:
        out.append(f'<details><summary>{title} · {len(data[k])}</summary>'+'<br>'.join(map(h,data[k]))+'</details>')
    out.append('<input id="q" placeholder="Поиск по отчёту"><select id="s"><option value="">Все статусы</option>')
    for status,count in data['statuses'].items():
        out.append(f'<option value="{h(status)}">{h(status)} · {count}</option>')
    out.append('</select><span id="n"></span><table><thead><tr><th style="width:18%">Статус</th><th style="width:37%">Источник и свойства</th><th>Назначение и конфликты</th></tr></thead><tbody>')
    for r in data['items']:
        out.append(f"""<tr data-status="{h(r['status'])}"><td><b>{h(r['status'])}</b><br>{h(r['reason'])}</td>
<td>{h(r['path'])}<br><small>{h(describe(r['media']))}</small></td>
<td><b>{h(r['title'])} {h(r['episode'])}</b><br>{h(r['target'])}""")
        for peer in r['conflicts']:
            out.append(f"""<aside>{h(peer['reason'])}<br>{h(peer['path'])}<br><small>{h(describe(peer['media']))}</small></aside>""")
        out.append('</td></tr>')
    out.append('''</tbody></table><script>
const q=document.querySelector('#q'),s=document.querySelector('#s');
function filter(){let n=0;for(const row of document.querySelectorAll('tbody tr')){
row.hidden=!!((s.value&&s.value!==row.dataset.status)||!row.textContent.toLowerCase().includes(q.value.toLowerCase()));
if(!row.hidden)n++} document.querySelector('#n').textContent=' Показано '+n}
q.oninput=s.onchange=filter;filter()</script></html>''')
    return ''.join(out)


def write_reports(folder,data):
    name='ThunderBird_'+datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    files=[]
    try:
        for ext,content in [('json',json.dumps(data,ensure_ascii=False,indent=2)),('html',render(data))]:
            path=Path(folder)/(name+'.'+ext)
            with path.open('x',encoding='utf-8') as out:
                files.append(path)
                out.write(content)
        return files
    except Exception:
        for path in files:path.unlink(missing_ok=True)
        raise


def binary():
    if os.name=='nt':
        p=Path(os.environ.get('ProgramFiles',r'C:\Program Files'))/'Jellyfin'/'Server'/'ffprobe.exe'
        if p.is_file():return str(p)
        return ''
    return shutil.which('ffprobe') or ''


def probe(exe,path):
    actual=windows_scan_path(path) if os.name=='nt' else path
    try:
        size=os.stat(actual).st_size
        proc=subprocess.run([exe,'-v','error','-protocol_whitelist','file',
            '-show_entries','stream=codec_type,codec_name,width,height,channels,bit_rate:stream_disposition=attached_pic:stream_tags=language,title,BPS,BPS-eng:format=duration,bit_rate','-of','json','-i',actual],
            stdin=subprocess.DEVNULL,capture_output=True,timeout=20,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        if proc.returncode:
            return dict(bytes=size,error='FFprobe не смог прочитать видео. '+proc.stderr.decode('utf8','replace')[:260])
        obj=json.loads(proc.stdout)
        streams=obj.get('streams',[])
        video=next((v for v in streams if v.get('codec_type')=='video' and not v.get('disposition',{}).get('attached_pic')), {})
        audio=[' '.join(str(x) for x in [a.get('tags',{}).get('language','und'),a.get('codec_name',''),str(a.get('channels','?'))+' кан.',a.get('tags',{}).get('title','')] if x) for a in streams if a.get('codec_type')=='audio']
        rate=str(obj.get('format',{}).get('bit_rate',''))
        dur=obj.get('format',{}).get('duration')
        seconds=float(dur) if dur not in (None,'N/A') else None
        tags=video.get('tags') or {}
        vr=next((int(str(n)) for n in (video.get('bit_rate'),tags.get('BPS'),tags.get('BPS-eng')) if str(n).isdigit() and int(n)>0),0)
        return dict(bytes=size,audio=audio,video=vr,total=int(rate) if rate.isdigit() else 0,bitrate=round(int(rate)/1000) if rate.isdigit() else None,seconds=seconds if seconds is not None and math.isfinite(seconds) else None,
            resolution=f"{video['width']}×{video['height']}" if video.get('width') and video.get('height') else '',
            codec=video.get('codec_name',''))
    except subprocess.TimeoutExpired:return dict(error='FFprobe не ответил за 20 секунд')
    except (OSError,ValueError,TypeError) as err:return dict(error=str(err))
