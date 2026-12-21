"""Build a self-contained A-share page using end-of-day data, without any account credentials."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from hashlib import sha256
import json
from pathlib import Path
import sys

from feeds import (CN, Feed, QUOTES, DIVIDEND, INCOME, BALANCE, FLOW, SPECIAL_FLOWS,
                   quarters, previous_year)
from model import (BASE_DATE, BASE_REPORT, require, by_code, dividends, summarize,
                   to_report, validate_market)
from snapshot import canonical, current, decode, manifest, write

ROOT=Path(__file__).resolve().parents[1]

def get_market(feed, last, asof, after_close, original):
    old_day=date.fromisoformat(last['meta']['trade'] if last else BASE_DATE)
    old_codes=set(last['quotes'] if last else original)
    require(asof>=old_day,'refusing to roll back the published market')
    target=asof if after_close else asof-timedelta(days=1)
    # The feed only returns the requested trade date. A transport error must never count
    # as a holiday. Stop on any failed request instead of selecting another date.
    for offset in range(15):
        day=target-timedelta(days=offset)
        if day<old_day:
            break
        if day.weekday()>=5:
            continue
        rows=feed.table(QUOTES,day,allow_empty=True)
        if not rows:
            continue
        quotes=validate_market(rows,day,old_codes)
        return day,dividends(feed.table(DIVIDEND,day),quotes,day)
    raise ValueError(f'no valid published close since {max(old_day,target-timedelta(days=14))}')

def reporting_days(asof):
    days=quarters(asof)
    # During first-quarter reporting, some companies are still on Q3 of the last year.
    if days[-1].month==3:
        days.insert(0,date(days[-1].year-1,9,30))
    return [d for d in days if d.isoformat()>=BASE_REPORT]

def read_financials(feed,asof,quotes):
    periods=reporting_days(asof)
    require(periods,'no valid reporting period')
    incomes={}
    balances={}
    flows={}
    def fetch(job):
        name,d=job
        data=feed.table(name,d,allow_empty=True)
        return (name,d),by_code(data,d,asof,quotes)
    jobs=[(n,d) for d in periods for n in (INCOME,BALANCE,FLOW,*SPECIAL_FLOWS)]
    with ThreadPoolExecutor(max_workers=2) as pool:
        tables=dict(pool.map(fetch,jobs))
        need=set()
        for d in periods:
            incomes[d]=tables[INCOME,d]
            balances[d]=tables[BALANCE,d]
            flows[d]=tables[FLOW,d]
            for name in SPECIAL_FLOWS:
                more=tables[name,d]
                require(not (more.keys() & flows[d].keys()),'duplicate cash-flow categories')
                flows[d].update(more)
            if d.month!=12 and incomes[d]:
                need.update([date(d.year-1,12,31),previous_year(d)])
        for (_,d),rows in pool.map(fetch,[(INCOME,d) for d in sorted(need-incomes.keys())]):
            require(len(rows)>len(quotes)*.80,'incomplete historical earnings reference')
            incomes[d]=rows
    return periods,balances,flows,incomes

def choose_reports(quotes,financials,last):
    periods,balances,flows,incomes=financials
    reports={}
    pending={}
    previous=last['reports'] if last else {}
    for k in quotes:
        old=previous.get(k)
        selected=old
        for day in periods:
            if selected and day.isoformat()<selected['period']:
                continue
            incoming=to_report(k,day,balances[day],flows[day],incomes)
            if not incoming:
                continue
            # Banks, insurers and brokers use financial statements without comparable
            # current assets. Their income and cash flow are still valid for display.
            incomplete=not incoming['iNotice'] or not incoming['fNotice']
            if selected and selected['items'] is not None and incoming['items'] is None:
                incomplete=True
            if selected and incoming['period']==selected['period'] and incoming['updated']<selected['updated']:
                incomplete=True
            if incomplete:
                pending[k]=day.isoformat()
                continue
            selected=incoming
            pending.pop(k,None)
        if selected:
            reports[k]=selected
    return reports,pending

def build(feed,html,asof,after_close):
    last=current(html)
    orig=json.loads(decode(html,'snapshot'))[0]['k']
    if last:
        require(last['meta']['asof']<=asof.isoformat(),'refusing to roll back financial documents')
    trade,quotes=get_market(feed,last,asof,after_close,orig)
    financials=read_financials(feed,asof,quotes)
    reports,pending=choose_reports(quotes,financials,last)
    counts,coverage=summarize(quotes,reports)
    total=len(quotes)
    require(len(reports)>=.95*total and counts.get('cash',0)>.80*total and
            counts.get('ncav',0)>.80*total,'insufficient usable balance sheets or cash flows')
    require(len(pending)<.15*total and counts['st']<.2*total,'abnormal missing or ST share')
    require(sum(bool(t) for table in financials[1].values() for t in table.values())>.88*total,
            'balance-sheet provider unavailable')
    require(sum(len(t) for t in financials[2].values())>.88*total,'cash flow provider unavailable')
    require(sum(len(financials[3][d]) for d in financials[0])>.9*total,'income provider unavailable')
    if last:
        for metric in ('cash','ncav'):
            require(counts[metric]>=.965*last['meta']['counts'][metric],f'drop in {metric} coverage')
    meta={'schema':1,'trade':trade.isoformat(),'asof':asof.isoformat(),'periods':coverage,
          'counts':counts,'pending':pending,'archive':BASE_DATE,
          'quotes_sha256':sha256(canonical(quotes)).hexdigest(),
          'reports_sha256':sha256(canonical(reports)).hexdigest()}
    if last and all(last['meta'].get(k)==v for k,v in meta.items() if k!='asof'):
        return last
    return {'meta':meta,'quotes':quotes,'reports':reports}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--cache',type=Path,help='single-run scratch data for reproducing a test')
    parser.add_argument('--dry-run',action='store_true',help='validate data without writing files')
    parser.add_argument('--verify',action='store_true',help='verify published snapshot, offline')
    parser.add_argument('--date',type=date.fromisoformat,help='replay an earlier day for a local dry run')
    args=parser.parse_args()
    now=datetime.now(CN)
    if args.date and (not args.dry_run or args.date>now.date()):
        parser.error('--date only permits past or current dates with --dry-run')
    asof=args.date or now.date()
    html=(ROOT/'index.html').read_bytes().decode('utf-8')
    if args.verify:
        out=current(html)
        require(bool(out),'daily data not embedded')
        meta=out['meta']
        require((ROOT/'data/status.json').read_text('utf-8')==manifest(html,out),'status mismatch')
        require(summarize(out['quotes'],out['reports'])==(meta['counts'],meta['periods']),'counts mismatch')
        for key in ('quotes','reports'):
            require(meta[key+'_sha256']==sha256(canonical(out[key])).hexdigest(),key+' mismatch')
    else:
        out=build(Feed(args.cache),html,asof,now.hour>=15 or asof<now.date())
        if not args.dry_run:
            write(ROOT,html,out)
    meta=out['meta']
    print('Trade:',meta['trade'],'disclosure cutoff:',meta['asof'],'reports:',meta['periods'])
    print('Samples:',meta['counts'],'pending:',len(meta['pending']),flush=True)
    return 0

if __name__=='__main__':
    sys.exit(main())

