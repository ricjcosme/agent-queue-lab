"""Independent remote state; intentionally allows duplicates outside idempotent mode."""
from contextlib import asynccontextmanager
import os
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field
from .db import tx, jsonb
from .model import digest


def remote_tx():
    return tx(os.environ['REMOTE_DATABASE_URL'])


@asynccontextmanager
async def lifespan(app):
    with remote_tx() as c:
        c.execute('''CREATE TABLE IF NOT EXISTS pull_requests (
          id uuid PRIMARY KEY, correlation text NOT NULL, idempotency_key text UNIQUE,
          request_body jsonb NOT NULL, request_digest text NOT NULL,
          created_at timestamptz NOT NULL DEFAULT clock_timestamp())''')
    yield


app = FastAPI(title='Mock Git service', lifespan=lifespan)


class Mutation(BaseModel):
    correlation: str = Field(min_length=1,max_length=200)
    mode: str
    payload: dict
    lose_response: bool = False


@app.get('/health')
def health():
    with remote_tx() as c: c.execute('SELECT 1')
    return {'ok':True}


@app.post('/pulls')
def create(m: Mutation):
    if m.mode not in ('idempotent','lookup','opaque','naive'):
        raise HTTPException(422,'invalid mode')
    key=m.correlation if m.mode=='idempotent' else None
    with remote_tx() as c:
        if key:
            row=c.execute('''INSERT INTO pull_requests(id,correlation,idempotency_key,request_body,request_digest)
                VALUES(%s,%s,%s,%s,%s) ON CONFLICT(idempotency_key) DO NOTHING RETURNING *''',
                (uuid4(),m.correlation,key,jsonb(m.payload),digest(m.payload))).fetchone()
            if not row:
                row=c.execute('SELECT * FROM pull_requests WHERE idempotency_key=%s',(key,)).fetchone()
                if row['request_digest']!=digest(m.payload): raise HTTPException(409,'idempotency key payload conflict')
        else:
            row=c.execute('INSERT INTO pull_requests(id,correlation,request_body,request_digest) VALUES(%s,%s,%s,%s) RETURNING *',
                (uuid4(),m.correlation,jsonb(m.payload),digest(m.payload))).fetchone()
    # The independent transaction has committed before the failure response.
    if m.lose_response: raise HTTPException(503,'simulated lost success response; outcome ambiguous')
    return {'id':str(row['id']),'request_digest':row['request_digest']}


@app.get('/pulls/lookup/{correlation}')
def lookup(correlation: str):
    with remote_tx() as c:
        rows=c.execute('SELECT id,request_digest FROM pull_requests WHERE correlation=%s ORDER BY created_at',(correlation,)).fetchall()
    return {'matches':rows}


@app.get('/inspect/{correlation}')
def inspect(correlation: str):
    """Lab observer endpoint, not available to the opaque-mode adapter."""
    with remote_tx() as c:
        rows=c.execute('SELECT * FROM pull_requests WHERE correlation=%s ORDER BY created_at',(correlation,)).fetchall()
    return {'count':len(rows),'pulls':rows}
