"""Local synthetic bank. Fixed sources are compiled into scoped read-only SQL views."""
from contextlib import closing
from functools import lru_cache
import os
from pathlib import Path
from statistics import median
import sqlite3
from threading import Lock
from time import perf_counter
from uuid import uuid4

from fabric import Table

VERSION = 6
EVENTS = 144_000
EMPLOYEES = 1200
BRANCHES = ("Алматы", "Астана", "Караганда", "Атырау", "Павлодар", "Шымкент", "Актау", "Тараз", "Семей", "Костанай", "Актобе", "Уральск")
PROFILES = {"bank": "Аналитик банка", "bank:branch": "Отделение Алматы", "bank:review": "Аудитор"}
TITLES = {"access_path":"Путь доступа","access_log":"Операции","employees":"Сотрудники",
          "devices":"Рабочие станции","entitlements":"Разрешения","sessions":"Сеансы",
          "documents":"Документы","receipts":"Квитанции","customers":"Клиенты",
          "accounts":"Счета","branches":"Отделения","processes":"Запуски программ"}
INDEX = "ix_log_actor"
LIVE_TITLES={"mobile_events":"Входы и переводы","mobile_accounts":"Счета онлайн"}
def require_profile(profile):
    """Apply the operator's scope at the HTTP boundary, including saved histories."""
    assigned = os.getenv("ARIADNE_BANK_PROFILE", "")
    if assigned and profile in PROFILES and profile != assigned:
        from fastapi import HTTPException
        raise HTTPException(403, "Этот профиль закрыт. Используйте профиль, назначенный оператору.")


def title(table):
    return LIVE_TITLES.get(table) or TITLES.get(table,table)


_LOCK = Lock()
# All names, references and balances are generated. No host or real bank is inspected.
SCHEMA = """
CREATE TABLE branches(branch TEXT PRIMARY KEY, region TEXT);
CREATE TABLE employees(actor TEXT PRIMARY KEY, person TEXT, role TEXT, branch TEXT);
CREATE TABLE devices(node TEXT PRIMARY KEY, managed INTEGER, platform TEXT, branch TEXT);
CREATE TABLE entitlements(grant_id TEXT PRIMARY KEY, actor TEXT, branch TEXT,
    resource TEXT, action TEXT, valid_from TEXT, valid_until TEXT, revoked_at TEXT);
CREATE TABLE customers(client TEXT PRIMARY KEY, segment TEXT, branch TEXT, alias TEXT);
CREATE TABLE accounts(account TEXT PRIMARY KEY, client TEXT, currency TEXT, branch TEXT, balance INTEGER);
CREATE TABLE documents(document TEXT PRIMARY KEY, resource TEXT, account TEXT, client TEXT, branch TEXT);
CREATE TABLE sessions(session TEXT PRIMARY KEY, actor TEXT, node TEXT, branch TEXT, started_at TEXT, mfa TEXT);
CREATE TABLE processes(run_id TEXT PRIMARY KEY, session TEXT, node TEXT, branch TEXT, program TEXT, pid INTEGER);
CREATE TABLE access_log(event TEXT PRIMARY KEY, at TEXT, actor TEXT, branch TEXT, session TEXT,
    run_id TEXT, document TEXT, grant_id TEXT, action TEXT, recipient TEXT);
CREATE TABLE receipts(receipt TEXT PRIMARY KEY, event TEXT UNIQUE, branch TEXT, document TEXT, recipient TEXT, accepted_at TEXT);
CREATE TABLE info(name TEXT PRIMARY KEY, total INTEGER);
"""
# Match the exact grant and phase of its lifetime. A missing receipt never proves absence.
VIEW = """
CREATE VIEW assembled AS
 SELECT l.event,l.at,l.actor,u.person,u.role,l.branch,s.node,s.session,s.mfa,
 v.managed,p.program,p.pid,p.run_id,d.document,d.resource,d.client,d.account,
 l.action,l.recipient,l.grant_id,g.valid_from,g.valid_until,g.revoked_at,
 CASE WHEN g.grant_id IS NULL THEN 'no_grant'
      WHEN g.actor!=l.actor OR g.branch!=d.branch OR g.resource!=d.resource
             OR g.action!=l.action OR g.valid_from>l.at THEN 'outside'
      WHEN g.revoked_at IS NOT NULL AND g.revoked_at<=l.at THEN 'revoked'
      WHEN l.at>=g.valid_until THEN 'expired'
      ELSE 'allowed' END AS decision,
 r.receipt,r.accepted_at
 FROM access_log l
 JOIN employees u ON u.actor=l.actor AND u.branch=l.branch
 JOIN sessions s ON s.session=l.session AND s.actor=l.actor AND s.branch=l.branch
 JOIN devices v ON v.node=s.node AND v.branch=l.branch
 JOIN processes p ON p.run_id=l.run_id AND p.session=s.session AND p.node=s.node
 JOIN documents d ON d.document=l.document AND d.branch=l.branch
 LEFT JOIN entitlements g ON g.grant_id=l.grant_id
 LEFT JOIN receipts r ON r.event=l.event AND r.recipient=l.recipient AND r.document=l.document
      AND r.accepted_at>=l.at
"""
FIRST=("Вера","Алия","Ирина","Дина","София","Аяна","Лейла","Елена","Инна","Аделя","Кира","Ирина")
LAST=("Зорина","Ахметова","Каримова","Садыкова","Ким","Тлеуова","Петрова","Романова","Ибраева","Морозова","Волкова","Исаева","Ли","Антонова","Серова","Омарова","Касымова")
RESOURCE=("Выписка","Кредитное досье","Платёжное поручение","Договор")
ROLE=("Специалист по счетам","Кредитный инспектор","Операционист","Менеджер")
def _seed(db):
    db.executescript(SCHEMA)
    db.executemany("INSERT INTO branches VALUES (?,?)",[(b,f"Филиал {i+1:02d}") for i,b in enumerate(BRANCHES)])
    for i in range(EMPLOYEES):
        actor=f"U-{i+1:04d}"
        branch=BRANCHES[i%12]
        person=FIRST[(i//12)%len(FIRST)]+" "+LAST[(i*7+i//144)%len(LAST)]
        slot=(i//12)%4
        db.execute("INSERT INTO employees VALUES (?,?,?,?)",(actor,person,ROLE[slot],branch))
        db.execute("INSERT INTO devices VALUES (?,?,?,?)",
                   (f"WS-{i+1:04d}",int(i%97!=15),"Linux" if i%9==3 else "Windows",branch))
        # A temporary grant and a regular grant describe the same employee at different scopes.
        for kind in range(2):
            end="2026-12-24T17:54:00+05:00" if kind else "2026-12-31T18:00:00+05:00"
            revoked="2026-12-20T08:00:00+05:00" if kind and i%4==1 else None
            db.execute("INSERT INTO entitlements VALUES (?,?,?,?,?,?,?,?)",
                       (f"G-{1+i+EMPLOYEES*kind:04d}",actor,branch,RESOURCE[slot],"Выгрузка",
                        "2026-12-01T08:00:00+05:00",end,revoked))
    db.executescript(f"""
    CREATE TEMP TABLE series(n INTEGER PRIMARY KEY);
    WITH RECURSIVE counter(n) AS (VALUES(0) UNION ALL SELECT n+1 FROM counter WHERE n<{EVENTS-1})
    INSERT INTO series SELECT n FROM counter;
    INSERT INTO customers
    SELECT printf('C-%06d',n+1), CASE n%5 WHEN 2 THEN 'Бизнес' ELSE 'Частный' END,
      b.branch,printf('Профиль %06d',n+1)
    FROM series JOIN branches b ON b.rowid=1+n%12 WHERE n<36000;
    INSERT INTO accounts SELECT printf('A-%06d',n+1),c.client,
       CASE WHEN n<36000 THEN 'KZT' ELSE 'USD' END,c.branch,(n*65371)%6270420
       FROM series JOIN customers c ON c.rowid=1+n%36000 WHERE n<72000;
    INSERT INTO documents SELECT printf('D-%06d',n+1),
       CASE ((n/12)%4) WHEN 0 THEN 'Выписка' WHEN 1 THEN 'Кредитное досье'
         WHEN 2 THEN 'Платёжное поручение' ELSE 'Договор' END,
       a.account,a.client,a.branch FROM series JOIN accounts a ON a.rowid=1+n WHERE n<72000;
    INSERT INTO sessions SELECT printf('S-%05d',n+1),u.actor,printf('WS-%04d',1+n%1200),u.branch,
        strftime('%Y-%m-%dT%H:%M:%S','2026-12-24 04:39:00',printf('-%d seconds',(n/1200)*48000))||'+05:00',
        CASE WHEN n%113=44 THEN 'Нет отметки' ELSE 'Подтверждён' END
        FROM series JOIN employees u ON u.rowid=1+n%1200 WHERE n<14400;
    INSERT INTO processes SELECT printf('P-%05d',rowid),session,node,branch,
        CASE WHEN rowid%59=6 THEN 'report-export' ELSE 'bank-desk' END,1000+rowid%3087 FROM sessions;
    -- d counts operations backwards from the end of the frozen window.
    CREATE TEMP VIEW workload AS
    SELECT n AS d, CASE WHEN n=1200 THEN 0 ELSE (n*197)%1200 END AS emp,
           (n*197)%1200+(n/12000)*1200 AS sid
    FROM series;
    INSERT INTO access_log
    SELECT printf('E-%06d',{EVENTS}-d),
        strftime('%Y-%m-%dT%H:%M:%S','2026-12-24 18:00:00',printf('-%d seconds',d*4))||'+05:00',
        s.actor,s.branch,s.session,printf('P-%05d',sid+1),
        printf('D-%06d',1+emp+48*(CASE WHEN d=1200 THEN 0 ELSE (d*13)%1460 END)),
        CASE WHEN d%127=6 THEN NULL
             WHEN d IN (0,1,1200) OR d%107=43 THEN printf('G-%04d',1201+emp)
             ELSE printf('G-%04d',emp+1) END,
        CASE WHEN d%151=8 THEN 'Печать' ELSE 'Выгрузка' END,
        CASE WHEN d%13=3 THEN 'Отдел отчётности' WHEN d%5=1 THEN 'Шлюз документов' ELSE 'Архив' END
    FROM workload JOIN sessions s ON s.rowid=sid+1;
    INSERT INTO receipts SELECT 'R-'||substr(event,3),event,branch,document,recipient,
        strftime('%Y-%m-%dT%H:%M:%S',substr(at,1,19),'+2 seconds')||'+05:00'
        FROM access_log WHERE rowid%89!=4;
    CREATE INDEX ix_log_actor ON access_log(actor,event);
    CREATE INDEX ix_log_session ON access_log(session);
    CREATE INDEX ix_log_branch ON access_log(branch,event);
    CREATE INDEX ix_log_document ON access_log(document);
    CREATE INDEX ix_log_time ON access_log(at);
    CREATE INDEX ix_grants_actor ON entitlements(actor);
    CREATE INDEX ix_program_session ON processes(session);
    CREATE INDEX ix_receipts_document ON receipts(document);
    CREATE INDEX ix_sessions_actor ON sessions(actor);
    CREATE INDEX ix_docs_client ON documents(client);
    CREATE INDEX ix_accounts_client ON accounts(client);
    """)
    db.execute(VIEW)
    # The demo is an immutable snapshot. Build its search projection exactly once
    # and atomically publish it together with its inputs. Never count it twice.
    db.executescript("""
    CREATE TABLE access_path AS SELECT * FROM assembled;
    CREATE UNIQUE INDEX ix_path_event ON access_path(event);
    CREATE INDEX ix_path_person ON access_path(person,event);
    CREATE INDEX ix_path_person_desc ON access_path(person DESC,event);
    CREATE INDEX ix_path_actor ON access_path(actor,event);
    CREATE INDEX ix_path_document ON access_path(document,event);
    CREATE INDEX ix_path_decision ON access_path(decision,event);
    CREATE INDEX ix_path_branch ON access_path(branch,event);
    CREATE INDEX ix_path_receipt ON access_path(receipt,event);
    CREATE INDEX ix_path_account ON access_path(account,event);
    CREATE INDEX ix_path_session ON access_path(session,event);
    CREATE INDEX ix_path_grant ON access_path(grant_id,event);
    """)
    for name in TITLES:
        count=db.execute(f"SELECT count(*) FROM {name}").fetchone()[0]
        if name in ("access_path","access_log") and count!=EVENTS:
            raise ValueError("Неполная история операций банка.")
        db.execute("INSERT INTO info VALUES (?,?)",(name,count))
    db.execute(f"PRAGMA user_version={VERSION}")


def ensure(folder):
    path=Path(folder)/f"bank-v{VERSION}.sqlite3"
    if path.is_file():
        return path
    with _LOCK:
        if path.is_file():
            return path
        path.parent.mkdir(parents=True,exist_ok=True)
        tmp=path.with_name(uuid4().hex+".sqlite3")
        try:
            with closing(sqlite3.connect(tmp)) as db,db:
                db.executescript("PRAGMA synchronous=OFF; PRAGMA journal_mode=MEMORY; PRAGMA temp_store=MEMORY;")
                _seed(db)
            os.replace(tmp,path)
        finally:
            tmp.unlink(missing_ok=True)
    return path


def _connect(path):
    db=sqlite3.connect(path.resolve().as_uri()+"?mode=ro",uri=True)
    db.row_factory=sqlite3.Row
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("PRAGMA temp_store=MEMORY")
    db.create_function("casefold",1,lambda x:None if x is None else str(x).casefold(),deterministic=True)
    return db


@lru_cache(maxsize=16)
def _metadata(path,profile):
    fields,counts={},{}
    with closing(_connect(path)) as db:
        for name in TITLES:
            fields[name]=tuple(r[1] for r in db.execute(f"PRAGMA table_info({name})")
                               if r[1] not in hidden(profile))
        counts=dict(db.execute("SELECT name,total FROM info"))
        if profile=="bank:branch":
            for name in TITLES:
                src="access_log" if name=="access_path" else name
                counts[name]=db.execute(f"SELECT count(*) FROM {src} WHERE branch=?",("Алматы",)).fetchone()[0]
    return fields,counts


def hidden(profile):
    return {"alias","balance"} if profile=="bank" else {"balance","alias","person"} if profile=="bank:branch" else set()


class BankCatalog:
    """Columns and scope are enforced below CaseScript including JOINs and aggregate queries."""
    reconciled=False
    def __init__(self,path,profile,folder=None):
        if profile not in PROFILES:
            raise ValueError("Выберите профиль просмотра учебного банка.")
        self.origin=profile
        self.alerts={profile:None}
        self.path=path
        self.fields,self.counts=_metadata(path,profile)
        from . import mobile
        self.ledger_folder=folder or path.parent
        self.live=mobile.active(self.ledger_folder)
        if self.live:
            self.fields={**self.fields,**mobile.schema(profile)}
            self.counts=self.counts.copy()
            with closing(self.connection()) as db:
                for name in LIVE_TITLES:
                    self.counts[name]=db.execute(f"SELECT COUNT(*) FROM temp.{name}").fetchone()[0]
        self.stable_keys={table:cols[0] for table,cols in self.fields.items()}
        self.tables=[Table(k,cols,self._unsupported) for k,cols in self.fields.items()]
        self.stats=[]

    @staticmethod
    def _unsupported(scope):
        raise ValueError("Выберите таблицу банка через CaseScript.")

    def connection(self):
        db=_connect(self.path)
        where=" WHERE branch='Алматы'" if self.origin=="bank:branch" else ""
        for name,cols in self.fields.items():
            if name in LIVE_TITLES:continue
            projection=",".join(f'"{col}"' for col in cols)
            db.execute(f"""CREATE TEMP VIEW "{name}" AS SELECT '{self.origin}' AS scope_id,
                       {projection} FROM main."{name}"{where}""")
        if self.live:
            from . import mobile
            mobile.install(db,self.ledger_folder,self.origin)
        db.execute("PRAGMA query_only=ON")
        return db

    def execute_compiled(self,sql,params):
        start=perf_counter()
        with closing(self.connection()) as db:
            plan=[r[3] for r in db.execute("EXPLAIN QUERY PLAN "+sql,params)]
            db.set_progress_handler(lambda:int(perf_counter()-start>4),2500)
            rows=[dict(r) for r in db.execute(sql,params).fetchmany(201)]
        self.stats.append(dict(plan=plan,returned=len(rows),ms=round((perf_counter()-start)*1000,2)))
        return rows

    def describe(self):
        return dict(profile=self.origin,title=PROFILES[self.origin],hidden=sorted(hidden(self.origin)),
                    branch="Алматы" if self.origin=="bank:branch" else None, counts=self.counts,
                    total=sum(v for k,v in self.counts.items() if k not in ("access_path","mobile_accounts")),tables=self.fields)


def catalog(folder,profile="bank"):
    if profile not in PROFILES:
        raise ValueError("Неизвестный профиль.")
    # Hosted workspaces share only the immutable seed, never a mobile ledger.
    seed = Path(folder).parent if os.getenv("VERCEL") == "1" else folder
    return BankCatalog(ensure(seed),profile,folder)


def benchmark(cat,actor):
    """Same bound selection, ordered identically. Timings include fetching all matching rows."""
    visible=" AND branch='Алматы'" if cat.origin=="bank:branch" else ""
    with closing(_connect(cat.path)) as db:
        db.execute("PRAGMA query_only=ON")
        query="SELECT event, at, actor, session, document FROM access_log {} WHERE actor=?"+visible+" ORDER BY event"
        queries=[query.format("NOT INDEXED"),query.format("INDEXED BY "+INDEX)]
        timing=[[],[]]
        reference=None
        for i in range(6):
            for k in ([0,1] if i%2==0 else [1,0]):
                start=perf_counter()
                rows=[tuple(r) for r in db.execute(queries[k],(actor,))]
                elapsed=(perf_counter()-start)*1000
                if not rows:
                    raise ValueError("В этом профиле нет записей выбранного сотрудника.")
                if reference is None:
                    reference=rows
                if reference!=rows:
                    raise ValueError("Выборки различаются. Сравнение остановлено.")
                if i:
                    timing[k].append(round(elapsed,4))
        plans=[[r[3] for r in db.execute("EXPLAIN QUERY PLAN "+q,(actor,))] for q in queries]
    t=[median(values) for values in timing]
    return dict(actor=actor,total=cat.counts["access_log"],matches=len(reference),equal=True,
                scan=t[0],indexed=t[1],factor=round(t[0]/t[1],1) if t[1] else None,
                runs=timing,plans=plans,repeats=5,sql=queries)
