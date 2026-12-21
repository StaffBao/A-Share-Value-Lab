"""Public Eastmoney data pages. All dates are Shanghai dates, all amounts are CNY."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CN = timezone(timedelta(hours=8))
BASE = 'https://datacenter-web.eastmoney.com/api/data/v1/get?'
QUOTES = 'RPT_VALUEANALYSIS_DET'
DIVIDEND = 'RPT_SHAREBONUS_DET'
BALANCE = 'RPT_F10_FINANCE_GBALANCE'
FLOW = 'RPT_F10_FINANCE_GCASHFLOW'
INCOME = 'RPT_F10_FINANCE_GINCOME'
COMMON = 'SECUCODE SECURITY_CODE REPORT_DATE NOTICE_DATE UPDATE_DATE CURRENCY'
ASSETS = 'TOTAL_CURRENT_ASSETS TOTAL_LIABILITIES MONETARYFUNDS TRADE_FINASSET_NOTFVTPL ACCOUNTS_RECE INVENTORY PREFERRED_SHARES PREFERRED_SHARES_PAYBALE'
INTEREST = 'SHORT_LOAN LONG_LOAN BOND_PAYABLE LEASE_LIAB NONCURRENT_LIAB_1YEAR SHORT_BOND_PAYABLE BORROW_FUND SELL_REPO_FINASSET'
COLUMNS = {
 QUOTES: 'SECURITY_CODE SECUCODE SECURITY_NAME_ABBR BOARD_NAME TOTAL_MARKET_CAP CLOSE_PRICE PE_TTM PB_MRQ TRADE_DATE',
 DIVIDEND: 'SECUCODE SECURITY_CODE BONUS_IT_RATIO BONUS_RATIO IT_RATIO PRETAX_BONUS_RMB EX_DIVIDEND_DATE REPORT_DATE ASSIGN_PROGRESS',
 BALANCE: ' '.join((COMMON,ASSETS,INTEREST,'NOTE_PAYABLE TOTAL_ASSETS TOTAL_EQUITY')),
 FLOW: COMMON+' END_CCE BEGIN_CCE CCE_ADD END_CCE_BALANCE NETCASH_OPERATE NETPROFIT',
 INCOME: COMMON+' PARENT_NETPROFIT DEDUCT_PARENT_NETPROFIT TOTAL_OPERATE_INCOME',
}
REFERERS = {QUOTES:'gzfx/list.html',DIVIDEND:'yjfp/',BALANCE:'bbsj/zcfz.html',FLOW:'bbsj/xjll.html',INCOME:'bbsj/lrb.html'}
SPECIAL_FLOWS = ['RPT_F10_FINANCE_'+group+'CASHFLOW' for group in ('B','I','S')]
for name in SPECIAL_FLOWS:
    COLUMNS[name] = COMMON+' END_CCE BEGIN_CCE CCE_ADD END_CCE_BALANCE'
    REFERERS[name] = REFERERS[FLOW]

def previous_year(day):
    try:
        return day.replace(year=day.year-1)
    except ValueError:
        return day.replace(year=day.year-1,day=28)

def quarters(day):
    dates=[date(y,m,d) for y in (day.year-1,day.year) for m,d in [(3,31),(6,30),(9,30),(12,31)]]
    return [d for d in dates if d <= day][-2:]

def filter_for(name, day):
    if name==DIVIDEND:
        return f"(EX_DIVIDEND_DATE>'{previous_year(day)}')(EX_DIVIDEND_DATE<='{day}')"
    field = 'TRADE_DATE' if name==QUOTES else 'REPORT_DATE'
    return f"({field}='{day}')"

class FetchError(Exception):
    pass

class Feed:
    def __init__(self, cache=None):
        self.cache=cache
        if cache:
            Path(cache).mkdir(parents=True,exist_ok=True)

    def _page(self,name,day,page,size,allow_empty=False):
        order='SECURITY_CODE' if name==QUOTES else 'SECUCODE'
        if name==DIVIDEND:
            order='SECUCODE,EX_DIVIDEND_DATE,REPORT_DATE'
        args={'reportName':name,'columns':','.join(COLUMNS[name].split()),
              'filter':filter_for(name,day),'sortColumns':order,
              'sortTypes':','.join('1' for _ in order.split(',')),'pageNumber':page,
              'pageSize':size,'client':'WEB','source':'WEB'}
        url=BASE+urlencode(args)
        tag=f'{name}/{day}/{page}'
        path=Path(self.cache)/(hashlib.sha256(url.encode()).hexdigest()+'.json') if self.cache else None
        if path and path.exists():
            return json.loads(path.read_bytes())
        req=Request(url,headers={'User-Agent':'Mozilla/5.0 (compatible; A-Share-Value-Lab/1.0)',
                                 'Referer':'https://data.eastmoney.com/'+REFERERS[name]})
        for attempt in range(4):
            try:
                with urlopen(req,timeout=32) as res:
                    raw=res.read(8_000_000)
                doc=json.loads(raw)
                result=doc.get('result')
                if not result:
                    if allow_empty and page==1 and doc.get('message') in ('返回数据为空','暂无数据'):
                        return {'count':0,'pages':0,'data':[]}
                    raise FetchError(f"{tag}: {str(doc.get('message'))[:80]}")
                if not result.get('data') or result['count']>100000 or result['pages']>150:
                    raise FetchError(f'{tag}: invalid page')
                if path:
                    path.write_text(json.dumps(result,ensure_ascii=False),encoding='utf-8')
                time.sleep(0.38)
                return result
            except (OSError,ValueError,FetchError,KeyError) as exc:
                if attempt==3:
                    raise FetchError(f'{tag}: {exc}') from exc
                time.sleep(1.6*2**attempt)
        raise FetchError(tag)

    def table(self,name,day,allow_empty=False):
        size=500
        head=self._page(name,day,1,size,allow_empty)
        rows=list(head['data'])
        for i in range(2,head['pages']+1):
            part=self._page(name,day,i,size)
            if head['count']!=part['count'] or head['pages']!=part['pages']:
                raise FetchError(f'{name}/{day} changed during download')
            rows.extend(part['data'])
        if len(rows)!=head['count']:
            raise FetchError(f'{name}/{day} incomplete')
        needed=set(COLUMNS[name].split())
        if any(not needed.issubset(row) for row in rows):
            raise FetchError(f'{name}/{day} unexpected fields')
        print(f'{name:32} {day} {len(rows):5}',flush=True)
        return rows

