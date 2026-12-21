"""Offline checks for the committed file, accounting boundaries, and failure handling."""
from datetime import date
import json
import unittest
from unittest.mock import patch
from feeds import Feed, FetchError, QUOTES, previous_year
from model import (ASSETS, INTEREST, by_code, check_balance, check_flow, dividends, fen,
                   summarize, validate_market)
from refresh import ROOT, choose_reports, get_market, reporting_days
from snapshot import current, decode, manifest


def supply(k,day,amount=10):
    stamp=day.isoformat()
    return dict(SECURITY_CODE=k,SECUCODE=k+'.SZ',CURRENCY='CNY',REPORT_DATE=stamp,
                UPDATE_DATE=stamp,NOTICE_DATE=stamp,END_CCE=amount,BEGIN_CCE=amount,
                CCE_ADD=0,TOTAL_CURRENT_ASSETS=100,TOTAL_LIABILITIES=40,
                TOTAL_EQUITY=80,TOTAL_ASSETS=120,MONETARYFUNDS=10,SHORT_LOAN=4,
                ACCOUNTS_RECE=35,INVENTORY=20,PARENT_NETPROFIT=amount,
                DEDUCT_PARENT_NETPROFIT=amount-1)


class DailyTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.html=(ROOT/'index.html').read_bytes().decode()
        cls.live=current(cls.html)

    def test_manifest(self):
        self.assertEqual(manifest(self.html,self.live),(ROOT/'data/status.json').read_text('utf-8'))
        counts,periods=summarize(self.live['quotes'],self.live['reports'])
        self.assertEqual(counts,self.live['meta']['counts'])
        self.assertEqual(periods,self.live['meta']['periods'])
        self.assertEqual(sum(periods.values())+counts.get('missingReport',0),counts['stocks'])

    def test_sample_preserved(self):
        ref=json.loads(decode(self.html,'snapshot'))
        self.assertEqual(len(ref[0]['k']),5582)
        for key in ('whiteData','cashNC','balanceNC'):
            self.assertTrue(len(decode(self.html,key))>100000)

    def test_no_future_dates(self):
        meta=self.live['meta']
        self.assertLessEqual(meta['trade'],meta['asof'])
        for k,row in self.live['reports'].items():
            self.assertIn(k,self.live['quotes'])
            self.assertLessEqual(max(row['period'],row['notice'],row['updated']),meta['asof'])

    def test_period_rollover(self):
        self.assertEqual(reporting_days(date(2027,4,18)),
                         [date(2026,9,30),date(2026,12,31),date(2027,3,31)])
        self.assertEqual(previous_year(date(2028,2,29)),date(2027,2,28))

    def test_quarterly_join_and_corrections(self):
        k='000001'
        q=date(2027,3,31)
        year=date(2026,12,31)
        current=supply(k,q,15)
        annual=supply(k,year,40)
        compare=supply(k,previous_year(q),12)
        incomes={q:{k:current},year:{k:annual},previous_year(q):{k:compare}}
        balanced={year:{k:annual},q:{k:current}}
        partial={year:{k:annual},q:{}}
        rows,pending=choose_reports([k],([year,q],balanced,partial,incomes),None)
        self.assertEqual(rows[k]['period'],year.isoformat())
        self.assertEqual(pending[k],q.isoformat())
        rows,pending=choose_reports([k],([year,q],balanced,balanced,incomes),{'reports':rows})
        self.assertFalse(pending)
        self.assertEqual(rows[k]['net'],[1500,4000,1200])
        self.assertEqual(rows[k]['end'],1500)
        revised={**current,'UPDATE_DATE':'2027-05-10','PARENT_NETPROFIT':22}
        incomes[q][k]=revised
        after,_=choose_reports([k],([q],balanced,balanced,incomes),{'reports':rows})
        self.assertEqual(after[k]['net'][0],2200)
        self.assertEqual(after[k]['updated'],'2027-05-10')

    def test_late_reports_and_duplicates(self):
        p=date(2026,9,30)
        x=supply('000001',p)
        codes={'000001'}
        self.assertEqual({},by_code([{**x,'UPDATE_DATE':'2027-03-01'}],p,date(2027,2,28),codes))
        with self.assertRaises(ValueError):
            by_code([x,x],p,p,codes)
        with self.assertRaises(ValueError):
            by_code([x],date(2027,3,31),date(2027,4,15),codes)

    def test_statement_consistency(self):
        row=supply('000001',date(2026,12,31))
        self.assertEqual(check_balance(row)[1][0],400)
        self.assertEqual(fen(12.34),1234)
        with self.assertRaises(ValueError):
            check_balance({**row,'SHORT_LOAN':500})
        with self.assertRaises(ValueError):
            check_flow({**row,'END_CCE':800})
        self.assertIsNone(check_flow({**row,'END_CCE':None}))

    def test_corporate_actions(self):
        k='000001'
        base=dict(SECURITY_CODE=k,SECUCODE=k+'.SZ',REPORT_DATE='2025-12-31',ASSIGN_PROGRESS='实施分配')
        events=[dict(base,EX_DIVIDEND_DATE='2026-07-02',PRETAX_BONUS_RMB=10,BONUS_IT_RATIO=0),
                dict(base,EX_DIVIDEND_DATE='2026-08-01',PRETAX_BONUS_RMB=0,BONUS_IT_RATIO=10)]
        q=dividends(events,{k:{}},date(2026,12,21))
        self.assertEqual(q[k]['ev'][0][-1],0.5)
        with self.assertRaises(ValueError):
            dividends(events+events,{k:{}},date(2026,12,21))

    def test_network_is_not_a_holiday(self):
        class Outage:
            def table(self,*a,**kw):
                raise FetchError('connection lost')
        with self.assertRaises(FetchError):
            get_market(Outage(),None,date(2026,12,21),True,set())

    def test_holiday_fallback(self):
        attempts=[]
        class Calendar:
            def table(self,name,d,**kw):
                if name==QUOTES:
                    attempts.append(d.isoformat())
                return [1] if d==date(2026,12,18) else []
        with patch('refresh.validate_market', return_value={}),patch('refresh.dividends',return_value={}):
            picked,_=get_market(Calendar(),None,date(2026,12,21),True,set())
        self.assertEqual(picked,date(2026,12,18))
        self.assertEqual(attempts,['2026-12-21','2026-12-18'])

    def test_bad_market_rejected(self):
        with self.assertRaises(ValueError):
            validate_market([],date(2026,12,17),set())
        with self.assertRaises(ValueError):
            validate_market([{'SECURITY_CODE':'000001','SECUCODE':'000001.SZ',
                              'TRADE_DATE':'2026-12-16'}],date(2026,12,17),set())


if __name__=='__main__':
    unittest.main()

