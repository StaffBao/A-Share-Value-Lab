"""Read/write typed, compressed data blocks without modifying the reference tables."""
import base64
from hashlib import sha256
import json
import re
import zlib
from pathlib import Path
from model import require

ALPHABET = b'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!#$%,()*+-;.=:' + b'?@^_'+bytes([96])+b'{|}~'
PYTHON_B85 = b'0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz!#$%&()*+-;<=>?@^_'+bytes([96])+b'{|}~'
START = '<!-- DAILY_DATA_START -->'
END = '<!-- DAILY_DATA_END -->'

def canonical(obj):
    return json.dumps(obj,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()

def encode(key,obj):
    raw=canonical(obj)
    compressed=zlib.compress(raw,9)
    body=base64.b85encode(compressed,pad=True).translate(bytes.maketrans(PYTHON_B85,ALPHABET)).decode()
    wrapped='\n'.join(body[i:i+4096] for i in range(0,len(body),4096))
    return (f'<script type="application/octet-stream" id="{key}" data-bytes="{len(compressed)}" '
            f'data-output="{len(raw)}">\n{wrapped}\n</script>')

def decode(html,key):
    m=re.search('id="'+re.escape(key)+'" data-bytes="([0-9]+)" data-output="([0-9]+)">([^<]+)</script>',html)
    if not m:
        raise ValueError(f'missing block {key}')
    b=''.join(m[3].split()).encode().translate(bytes.maketrans(ALPHABET,PYTHON_B85))
    raw=zlib.decompress(base64.b85decode(b)[:int(m[1])])
    require(len(raw)==int(m[2]),f'truncated {key}')
    return raw

def current(html):
    if 'id="dailyQuotes"' not in html:
        return None
    return {key:json.loads(decode(html,'daily'+key.title())) for key in ('meta','quotes','reports')}

def rebuild(html,out):
    require(html.count(START)==html.count(END)==1,'snapshot markers not found')
    before,rest=html.split(START)
    after=rest.split(END)[1]
    data='\n'.join(encode('daily'+k.title(),out[k]) for k in ('meta','quotes','reports'))
    page=before+START+'\n'+data+'\n'+END+after
    page,n=re.subn(r'<title>A 股价值研究台[^<]*</title>',f'<title>A 股价值研究台 · 收盘 {out["meta"]["trade"]}</title>',page)
    require(n==1 and canonical(current(page))==canonical(out),'snapshot verification failed')
    for key in ('snapshot','whiteData','balanceNC','cashNC'):
        require(decode(page,key)==decode(html,key),f'archive changed: {key}')
    return page

def manifest(html,snapshot):
    metadata=dict(snapshot['meta'])
    metadata['html_sha256']=sha256(html.encode()).hexdigest()
    metadata['source_links']={
        'market':'https://data.eastmoney.com/gzfx/list.html',
        'balance':'https://data.eastmoney.com/bbsj/zcfz.html',
        'cash_flow':'https://data.eastmoney.com/bbsj/xjll.html',
        'income':'https://data.eastmoney.com/bbsj/lrb.html',
        'dividends':'https://data.eastmoney.com/yjfp/'}
    return json.dumps(metadata,sort_keys=True,ensure_ascii=False,indent=2)+'\n'

def write(root,html,snapshot):
    output=rebuild(html,snapshot)
    files={root/'index.html':output,root/'data'/'status.json':manifest(output,snapshot)}
    for path,content in files.items():
        path.parent.mkdir(exist_ok=True,parents=True)
        tmp=path.with_name(path.name+'.tmp')
        tmp.write_bytes(content.encode())
        tmp.replace(path)

