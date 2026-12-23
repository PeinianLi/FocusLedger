"""Single-user observations. Manual local inputs, no network, no event inference."""
from contextlib import closing
import csv
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from hashlib import sha256
import json
import re
import sqlite3

from focusledger.platform import screen_windows as local
from focusledger.services.mail_sensor import validate_alias

REQUIRED = {'transaction_id', 'date', 'amount', 'currency'}


def _read(path):
    db = sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True, timeout=3)
    db.execute("PRAGMA trusted_schema=OFF")
    return db


def _bank(root):
    return root / 'bank' / 'observations.sqlite3'


def _token(*parts):
    return sha256(json.dumps(parts, separators=(',', ':')).encode()).hexdigest()


def _parse(row, alias):
    key = row['transaction_id'].strip()
    amount = row['amount'].strip()
    currency = row['currency'].strip().upper()
    day = row['date'].strip()
    if not key or len(key)>240 or not re.fullmatch('[A-Z]{3}',currency):
        raise ValueError
    if not re.fullmatch(r'[+-]?[0-9]{1,18}(?:\.[0-9]{1,8})?',amount) or date.fromisoformat(day).isoformat()!=day:
        raise ValueError
    note = row.get('description','').strip()
    if len(note)>512:
        raise ValueError
    ref = _token('bank',alias,key)
    return dict(id=ref,source="bank",account=alias,day=day,precision='day',
                amount=format(Decimal(amount).normalize(),'f'),currency=currency,description=note)


def import_bank(root, alias, path, *, apply=False):
    """Require stable transaction IDs, reject changes atomically. Only commit on explicit apply."""
    validate_alias(alias)
    batch = {}
    n = 0
    with path.open(newline='',encoding='utf-8-sig') as f:
        data = csv.DictReader(f,strict=True)
        labels = data.fieldnames or []
        if not REQUIRED.issubset(labels) or len(set(labels))!=len(labels):
            raise ValueError('Use unique headers: transaction_id,date,amount,currency[,description].')
        for row in data:
            try:
                if None in row or None in row.values():
                    raise ValueError
                item = _parse(row,alias)
            except (ValueError,TypeError,OverflowError):
                raise ValueError(f'Check CSV line {data.line_num}. No batch written.') from None
            old = batch.setdefault(item['id'],item)
            if old!=item:
                raise ValueError(f'Conflicting transaction ID on line {data.line_num}.')
            n += 1
    db_path = _bank(root)
    if apply:
        db_path.parent.mkdir(parents=True,exist_ok=True)
        conn = sqlite3.connect(db_path)
    elif db_path.is_file():
        conn = _read(db_path)
    else:
        return dict(preview=True,rows=n,new=len(batch),duplicates=n-len(batch))
    new = 0
    with closing(conn) as db, db:
        if apply:
            db.execute('BEGIN IMMEDIATE')
            db.execute('CREATE TABLE IF NOT EXISTS bank (account TEXT, id TEXT PRIMARY KEY, day TEXT, data BLOB NOT NULL)')
            db.execute('CREATE INDEX IF NOT EXISTS by_day ON bank(account,day)')
        for key,value in batch.items():
            row = db.execute('SELECT data FROM bank WHERE id=?',(key,)).fetchone()
            if row:
                if json.loads(local.unprotect(row[0]))!=value:
                    raise ValueError('A saved transaction ID has changed. No batch written.')
                continue
            new += 1
            if apply:
                protected = local.protect(json.dumps(value,ensure_ascii=False).encode())
                db.execute('INSERT INTO bank VALUES(?,?,?,?)',(alias,key,value['day'],protected))
    return dict(preview=not apply,rows=n,new=new,duplicates=n-new)


def forget_bank(root,alias):
    validate_alias(alias)
    if not _bank(root).is_file():
        return 0
    with closing(sqlite3.connect(_bank(root))) as db, db:
        db.execute("PRAGMA secure_delete=ON")
        return db.execute('DELETE FROM bank WHERE account=?',(alias,)).rowcount


def show(root,day,*,bank=(),mail=(),screens=False):
    """Explicit source selection only. No bank timestamp inferred from a date."""
    if not (bank or mail or screens):
        raise ValueError('Choose --bank ALIAS, --mail ALIAS or --screens.')
    for alias in (*bank,*mail):
        validate_alias(alias)
    start = datetime.combine(day,time.min).astimezone(timezone.utc)
    end = datetime.combine(day+timedelta(days=1),time.min).astimezone(timezone.utc)
    day_only, timed, unavailable = [], [], []
    bp = _bank(root)
    if bank and not bp.is_file():
        unavailable.append('bank')
    elif bank:
        with closing(_read(bp)) as db:
            for alias in sorted(set(bank)):
                for key,data in db.execute('SELECT id,data FROM bank WHERE account=? AND day=? ORDER BY id',
                                           (alias,day.isoformat())):
                    item = json.loads(local.unprotect(data))
                    if (item['account'],item['day'],item['id'])!=(alias,day.isoformat(),key):
                        raise ValueError('Inconsistent protected record.')
                    day_only.append(item)
    mp = root / 'mail' / 'metadata.sqlite3'
    if mail and not mp.is_file():
        unavailable.append('mail')
    elif mail:
        with closing(_read(mp)) as db:
            for alias in sorted(set(mail)):
                for key,folder,stamp in db.execute('SELECT message_key,folder,message_utc FROM events '
                        'WHERE account=? AND message_utc>=? AND message_utc<?',(alias,start.isoformat(),end.isoformat())):
                    timed.append(dict(id=_token('mail',alias,key),source='mail',account=alias,
                                      at=datetime.fromisoformat(stamp).astimezone().isoformat(),folder=folder))
    sp = root / 'screenshots' / 'frames.sqlite3'
    if screens and not sp.is_file():
        unavailable.append('screens')
    elif screens:
        with closing(_read(sp)) as db:
            for at,display,primary in db.execute('SELECT at,display,is_primary FROM frames WHERE at>=? AND at<?',
                                               (start.timestamp(), end.timestamp())):
                timed.append(dict(id=_token('screen',display,at),source='screen',
                                  at=datetime.fromtimestamp(at,timezone.utc).astimezone().isoformat(),
                                  display=display,primary=bool(primary)))
    timed.sort(key=lambda row:(datetime.fromisoformat(row['at']).timestamp(),row['id']))
    return dict(day=day.isoformat(),timed=timed,day_only=day_only,unavailable=unavailable)
