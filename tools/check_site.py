"""Ensure that Pages is actually serving the file that passed verification."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import time
from urllib.request import Request, urlopen

ROOT=Path(__file__).resolve().parents[1]

def verify(attempts=18):
    repo=os.environ.get('GITHUB_REPOSITORY','StaffBao/A-Share-Value-Lab')
    if not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9._-]+',repo):
        raise ValueError('invalid repository')
    owner,name=repo.split('/')
    url='https://'+owner.lower()+'.github.io/'+name+'/'
    expected=json.loads((ROOT/'data/status.json').read_bytes())
    fingerprint=expected['html_sha256']
    if fingerprint!=hashlib.sha256((ROOT/'index.html').read_bytes()).hexdigest():
        raise ValueError('local HTML differs from the published manifest')
    for i in range(attempts):
        try:
            suffix='?build='+fingerprint[:12]+'-'+str(i)
            def read(which):
                req=Request(url+which+suffix,headers={'Cache-Control':'no-cache','User-Agent':'A-Share-Value-Lab/1.0'})
                with urlopen(req,timeout=50) as resp:
                    return resp.read(25_000_000)
            actual=json.loads(read('data/status.json'))
            if actual==expected and hashlib.sha256(read('index.html')).hexdigest()==fingerprint:
                print('Verified',url,expected['trade'],fingerprint)
                return True
            print('Pages is still serving another snapshot.',flush=True)
        except (OSError,ValueError) as exc:
            print('Waiting for Pages:',str(exc)[:150],flush=True)
        if i+1<attempts:
            time.sleep(12)
    raise RuntimeError('Pages did not publish the expected snapshot')

if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--once',action='store_true')
    verify(1 if parser.parse_args().once else 18)

