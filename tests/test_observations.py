from contextlib import closing
from datetime import date, datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
import sqlite3
import unittest
from unittest.mock import patch

from focusledger.services import personal_timeline as m
from focusledger.cli import build_parser


class StreamsTest(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root=Path(td.name)
        self.path=self.root/'export.csv'
        self.header='transaction_id,date,amount,currency,description\n'
        self.row='id1,2026-02-05,-2000.00,cny,example\n'
        self.day=date(2026,2,5)
        self.path.write_text(self.header+self.row*2,encoding='utf8')
        for method in ['protect','unprotect']:
            mock=patch.object(m.local,method,side_effect=lambda b:b[::-1])
            mock.start()
            self.addCleanup(mock.stop)

    def load(self,alias='checking',apply=True):
        return m.import_bank(self.root,alias,self.path,apply=apply)

    def test_preview_and_accounts(self):
        self.assertEqual(self.load(apply=False)['duplicates'],1)
        self.assertFalse(m._bank(self.root).exists())
        self.assertEqual(self.load()['new'],1)
        self.assertEqual(self.load(apply=False)['new'],0)
        self.assertEqual(self.load()['new'],0)
        self.assertEqual(self.load('other')['new'],1)
        self.assertNotIn(b'example',m._bank(self.root).read_bytes())
        data=m.show(self.root,self.day,bank=['checking'])['day_only']
        self.assertEqual(len(data),1)
        self.assertEqual((data[0]['currency'],data[0]['amount']),('CNY','-2000'))
        self.assertNotIn('at',data[0])
        from focusledger.services.events import Stream
        from focusledger.services.timeline_events import timeline_observations

        selected = {Stream("bank", "checking")}
        authorized = m.show(self.root, self.day, bank=["checking", "other"])
        (record,) = timeline_observations(authorized, allowed=selected)
        self.assertEqual(record.when, self.day)
        self.assertEqual(dict(record.fields), {"amount": "-2000", "currency": "CNY"})
        self.assertEqual(m.forget_bank(self.root,'checking'),1)
        self.assertEqual(len(m.show(self.root,self.day,bank=['other'])['day_only']),1)

    def test_atomic_conflict(self):
        self.load()
        self.path.write_text(self.header+self.row.replace('id1','id2')+self.row.replace('2000','1'),encoding='utf8')
        with self.assertRaises(ValueError):
            self.load()
        self.assertEqual(len(m.show(self.root,self.day,bank=['checking'])['day_only']),1)
        for v in ['1e3','2,000','NaN','0.123456789','--40']:
            self.path.write_text(self.header+self.row.replace('-2000.00',v),encoding='utf8')
            with self.assertRaises(ValueError):
                self.load()
        with self.assertRaises(ValueError):
            m.show(self.root,self.day)

    def test_merge_metadata_only(self):
        self.load()
        at=datetime(2026,2,5,13).astimezone(timezone.utc)
        for folder,name,stmt,values in [
            ('mail','metadata.sqlite3','events(account,message_key,folder,message_utc,secret)',
                ('school','key','sent',at.isoformat(),'hidden')),
            ('screenshots','frames.sqlite3','frames(at,display,is_primary,image)',
                (at.timestamp()-1,'main',1,b'hidden'))]:
            path=self.root/folder/name
            path.parent.mkdir()
            with closing(sqlite3.connect(path)) as db,db:
                db.execute('CREATE TABLE '+stmt)
                db.execute('INSERT INTO '+stmt+' VALUES('+','.join(['?']*len(values))+')',values)
        out=m.show(self.root,self.day,bank=['checking'],mail=['school'],screens=True)
        self.assertEqual([r['source'] for r in out['timed']],['screen','mail'])
        self.assertNotIn('hidden',str(out))
        self.assertEqual(m.show(self.root,self.day,mail=['other'])['timed'],[])
        self.assertEqual(m.show(self.root,self.day,screens=True)['day_only'],[])

    def test_cli(self):
        parser=build_parser()
        self.assertFalse(parser.parse_args('observations import-bank main data.csv'.split()).apply)
        args=parser.parse_args('observations show --day 2026-02-05 --screens --mail abc'.split())
        self.assertEqual((args.day,args.screens,args.mail),(self.day,True,['abc']))
