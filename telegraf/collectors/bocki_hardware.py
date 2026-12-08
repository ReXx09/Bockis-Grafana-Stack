#!/usr/bin/env python3
"""Optional read-only native host collector. Emits only allowlisted numeric metrics.
Run explicitly via Telegraf inputs.exec; no auto-install, no shell or elevated privileges.
"""
import argparse
from pathlib import Path
import subprocess
import re


def parse_unraid(text):
    fields={}
    for line in text.splitlines():
        match=re.fullmatch(r'\s*(mdState|mdResyncPos|mdResyncSize|mdResync|sbSyncErrs)\s*=\s*"?([A-Za-z0-9]+)"?\s*',line)
        if match:
            fields[match[1]]=match[2]
    result=[]
    if fields.get('mdState') in ('STARTED','STOPPED'):
        result.append('array_started='+('1i' if fields['mdState']=='STARTED' else '0i'))
    if fields.get('sbSyncErrs','').isdigit():
        result.append('parity_errors='+str(int(fields['sbSyncErrs']))+'i')
    try:
        pos,size,active=(int(fields[key]) for key in ('mdResyncPos','mdResyncSize','mdResync'))
        if fields.get('mdState')=='STARTED' and size>0 and 0<=pos<=size and (active>0 or pos>0):
            result.append(f'parity_progress_percent={100*pos/size:.4f}')
    except (ValueError,KeyError):
        pass
    return ['bocki_unraid '+','.join(result)] if result else []


def parse_zpool(text):
    lines=[]
    for row in text.splitlines():
        cols=row.split('\t')
        if len(cols)!=4: continue
        name,size,allocated,health=cols
        if not re.fullmatch(r'[A-Za-z0-9_.:-]+',name): continue
        if not size.isdigit() or not allocated.isdigit() or not 0<=int(allocated)<=int(size) or int(size)==0: continue
        fields=[f'used_percent={100*int(allocated)/int(size):.4f}']
        if health in ('ONLINE','DEGRADED','FAULTED','OFFLINE','UNAVAIL','REMOVED','SUSPENDED'):
            fields.append('health_code='+('1i' if health=='ONLINE' else '0i'))
        lines.append('bocki_zpool,pool='+name+' '+','.join(fields))
    return lines


def fans(root):
    lines=[]
    for path in sorted(root.glob('hwmon*/fan*_input')):
        if not re.fullmatch(r'fan\d+_input',path.name): continue
        try:
            # Include hwmon name and resolved device path hash for distinct devices.
            import hashlib
            chip=(path.parent/'name').read_text().strip()
            if not re.fullmatch(r'[A-Za-z0-9_.-]+',chip): continue
            ident=hashlib.sha256(str(path.parent.resolve()).encode()).hexdigest()[:10]
            value=path.read_text().strip()
            if value.isdigit():
                lines.append(f'bocki_fan,sensor={chip}-{ident}-{path.stem} rpm={int(value)}i')
        except OSError:
            continue
    return lines


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--unraid',action='store_true')
    p.add_argument('--zpool',action='store_true')
    p.add_argument('--fans',action='store_true')
    args=p.parse_args()
    if args.unraid:
        try: print('\n'.join(parse_unraid(Path('/var/local/emhttp/var.ini').read_text())),end='\n')
        except OSError: pass
    if args.zpool:
        try:
            result=subprocess.run(['zpool','list','-Hp','-o','name,size,alloc,health'],capture_output=True,text=True,timeout=5,check=True)
            print('\n'.join(parse_zpool(result.stdout)),end='\n')
        except (OSError,subprocess.SubprocessError): pass
    if args.fans:
        print('\n'.join(fans(Path('/sys/class/hwmon'))),end='\n')


if __name__=='__main__': main()
