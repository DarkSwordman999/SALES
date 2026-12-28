import os
from .db import pg,ch
from .registry import facts

def checks(m):
    return "count(*),coalesce(sum(quantity),0)" + (",coalesce(sum(amount),0)" if "amount" in m.fields else "")

def verify(p,c,m):
    src=p.execute(f"SELECT {checks(m)} FROM {m.pg}").fetchone()
    dst=c.query(f"SELECT {checks(m)} FROM {m.ch} FINAL WHERE _is_deleted=0").first_row
    if src!=dst:
        raise ValueError(f"{m.ch}: PostgreSQL {src}, ClickHouse {dst}")
    return src

def load(c,m,source,mark):
    args=[os.getenv("PGHOST","postgres")+":"+os.getenv("PGPORT","5432"),os.getenv("PGDATABASE","sales"),
          source,os.getenv("PGUSER","postgres"),os.getenv("PGPASSWORD","demo"),"bridge"]
    params={f"a{i}":v for i,v in enumerate(args)}
    call=",".join(f"%({k})s" for k in params)
    fields=",".join(m.fields)
    c.command(f"""INSERT INTO {m.ch} SELECT {fields},_version,_is_deleted
        FROM postgresql({call}) WHERE _version > {int(mark)}""",parameters=params)

def snapshot():
    with pg() as p,ch() as c:
        for name,m in facts.items():
            c.command(f"TRUNCATE TABLE {m.ch}")
            load(c,m,name,0)
            verify(p,c,m)
