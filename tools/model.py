"""A-share market and financial snapshots. Use integer fen for financial amounts."""
from collections import Counter, defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from math import isfinite
import re

from feeds import ASSETS, INTEREST, previous_year

BASE_DATE = '2026-12-17'
BASE_REPORT = '2026-09-30'
ST = re.compile(r'^(?:S)?\*?ST', re.I)
SECURITY = re.compile(r'(\d{6})\.(SH|SZ|BJ)')
MAXINT = (1<<53)-1

def require(ok, why):
    if not ok:
        raise ValueError(why)

def iso(value):
    return date.fromisoformat(str(value)[:10]).isoformat()

def fen(value):
    if value is None:
        return None
    result=int((Decimal(str(value))*100).quantize(Decimal(1),rounding=ROUND_HALF_UP))
    require(abs(result)<=MAXINT,'amount exceeds exact integer range')
    return result

def amount(row, key):
    return fen(row.get(key)) if row else None

def clean_text(s,limit):
    require(isinstance(s,str) and 0<len(s.strip())<=limit,'invalid security text')
    require(not re.search(r'[<>\x00-\x1f]|^\s*[=+@-]',s),'unsafe security text')
    return s.strip()

def security(row):
    match=SECURITY.fullmatch(row['SECUCODE'])
    if not match:
        return None
    code=match[1]
    require(code==row['SECURITY_CODE'],'inconsistent security identifiers')
    return code

def validate_market(rows,day,prev_codes):
    quotes={}
    for row in rows:
        k=security(row)
        require(k and k not in quotes,f'duplicate / invalid quote {k}')
        require(iso(row['TRADE_DATE'])==day.isoformat(),'mixed trading dates')
        price=row['CLOSE_PRICE']
        cap=amount(row,'TOTAL_MARKET_CAP')
        require(price and price>0 and isfinite(price) and cap and cap>0,f'invalid price or cap {k}')
        require(all(v is None or isfinite(v) for v in [row['PB_MRQ'],row['PE_TTM']]),'invalid valuation')
        quotes[k]=dict(name=clean_text(row['SECURITY_NAME_ABBR'],40),
            board=clean_text(row['BOARD_NAME'] or '行业待核',60),price=price,cap=cap,
            pb=row['PB_MRQ'],pe=row['PE_TTM'])
    require(len(quotes)>=5000 and len(quotes.keys() & prev_codes)>=.985*len(prev_codes),
            'incomplete market, preserving the last good file')
    require(all(any(k.startswith(p) for k in quotes) for p in ['60','00','30','68','92']),'missing market')
    return dict(sorted(quotes.items()))

def dividends(rows, quotes, day):
    events=defaultdict(list)
    seen=set()
    for r in rows:
        k=security(r)
        if k not in quotes or r['ASSIGN_PROGRESS']!='实施分配':
            continue
        ex=iso(r['EX_DIVIDEND_DATE'])
        require(previous_year(day).isoformat()<ex<=day.isoformat(),'dividend outside trailing year')
        report=iso(r['REPORT_DATE'])
        cash=r['PRETAX_BONUS_RMB'] or 0
        bonus=r['BONUS_IT_RATIO']
        if bonus is None:
            bonus=(r['BONUS_RATIO'] or 0)+(r['IT_RATIO'] or 0)
        uid=(k,ex,report,cash,bonus)
        require(uid not in seen,f'duplicate dividend {uid}')
        seen.add(uid)
        require(min(cash,bonus)>=0,'invalid dividend')
        events[k].append([ex,report,cash,bonus])
    require(len(events)>=len(quotes)*.4,'incomplete cash dividend history')
    for k in quotes:
        # Convert old distributions to current shares. Include later stock splits.
        factor=Decimal(1)
        active=[]
        for ex,report,cash,bonus in sorted(events[k],reverse=True):
            factor*=1+Decimal(str(bonus))/10
            if cash>0:
                per=Decimal(str(cash))/10/factor
                active.append([ex,report,cash,bonus,float(per)])
        quotes[k]['ev']=active
    return quotes

def by_code(rows,period,asof,codes):
    out={}
    for r in rows:
        k=security(r)
        if k not in codes:
            continue
        require(iso(r['REPORT_DATE'])==period.isoformat(),'mixed financial periods')
        if r['CURRENCY']!='CNY' or not r['NOTICE_DATE'] or not r['UPDATE_DATE']:
            continue
        if max(iso(r['NOTICE_DATE']),iso(r['UPDATE_DATE']))>asof.isoformat():
            continue
        require(k not in out, f'duplicate statement {k}/{period}')
        out[k]=r
    return out

def check_balance(row):
    if not row:
        return None,None,None
    a=[amount(row,k) for k in ASSETS.split()]
    debt=[amount(row,k) for k in INTEREST.split()]
    ca,li,money,tr,ar,inv,pref,other=a
    require(all(v is None or v>=0 for v in a+debt),'negative balance-sheet component')
    require(li is not None and sum(v or 0 for v in debt)<=li+100,'inconsistent debt and liabilities')
    ta=amount(row,'TOTAL_ASSETS')
    te=amount(row,'TOTAL_EQUITY')
    if ta is not None and te is not None:
        require(abs(ta-te-li)<=100000,'unbalanced assets and liabilities')
    if ca is None or money is None:
        a=None
    else:
        require(sum(v or 0 for v in (money,tr,ar,inv))<=ca+1000,'overlapping current assets')
    return a,debt,amount(row,'NOTE_PAYABLE')

def check_flow(row):
    if not row:
        return None
    end,beg,add,delta=[amount(row,k) for k in ('END_CCE','BEGIN_CCE','CCE_ADD','END_CCE_BALANCE')]
    if end is not None:
        require(end>=0,'negative CCE')
        if beg is not None and add is not None:
            require(abs(end-beg-add-(delta or 0))<=10,'cash-flow statement mismatch')
    return end

def profit_set(k, period, incomes, key):
    now=amount(incomes[period].get(k),key)
    if period.month==12:
        return [now,None,None]
    return [now,amount(incomes[date(period.year-1,12,31)].get(k),key),
                amount(incomes[previous_year(period)].get(k),key)]

def to_report(k,period,balance,flow,incomes):
    b=balance.get(k)
    f=flow.get(k)
    inc=incomes[period].get(k)
    rows=[r for r in (b,f,inc) if r]
    if not rows:
        return None
    notices=[iso(r['NOTICE_DATE']) for r in rows]
    newest=max(iso(r['UPDATE_DATE']) for r in rows)
    assets,debt,notes=check_balance(b)
    end=check_flow(f)
    return dict(period=period.isoformat(),notice=max(notices),updated=newest,
                assets=assets,items=debt,notes=notes,end=end,
                bNotice=iso(b['NOTICE_DATE']) if b else None,
                fNotice=iso(f['NOTICE_DATE']) if f else None,
                iNotice=iso(inc['NOTICE_DATE']) if inc else None,
                net=profit_set(k,period,incomes,'PARENT_NETPROFIT'),
                core=profit_set(k,period,incomes,'DEDUCT_PARENT_NETPROFIT'))

def summarize(quotes,reports):
    counts=Counter()
    periods=Counter()
    for code,q in quotes.items():
        st=bool(ST.match(q['name']))
        counts['stocks']+=1
        counts['st']+=int(st)
        report=reports.get(code)
        if not report:
            counts['missingReport']+=1
            continue
        periods[report['period']]+=1
        if st:
            continue
        if report['items'] is not None and report['end'] is not None:
            net=report['end']-sum(n or 0 for n in report['items'])
            counts['cash']+=1
            counts['cash1']+=int(net>=q['cap'])
        if report['assets']:
            ca,li,money,tr,ar,inv,pref,_=[v or 0 for v in report['assets']]
            counts['ncav']+=1
            counts['ncav1']+=int(ca-li-pref>=q['cap'])
            counts['nnwc1']+=int(4*(money+tr-li-pref)+3*ar+2*inv>=4*q['cap'])
    return dict(counts),dict(sorted(periods.items()))

