"""Run tests against an isolated native PostgreSQL cluster; never touches existing servers."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import psycopg

ROOT=Path(__file__).resolve().parents[1]
PG=Path(os.getenv('PG_BIN','/opt/homebrew/opt/postgresql@17/bin'))
if not (PG/'initdb').exists():
    raise SystemExit('Set PG_BIN to PostgreSQL bin directory, or use TEST_DATABASE_URL with pytest.')
with tempfile.TemporaryDirectory(prefix='hackathon-pg-') as temporary:
    folder=Path(temporary)
    subprocess.run([str(PG/'initdb'),'-D',str(folder/'data'),'-A','trust','-U','test_runner','--no-locale','-E','UTF8'],check=True,stdout=subprocess.DEVNULL)
    started=False
    try:
        subprocess.run([str(PG/'pg_ctl'),'-D',str(folder/'data'),'-l',str(folder/'postgres.log'),'-o',f"-c listen_addresses='' -k {folder} -p 55432",'-w','start'],check=True,stdout=subprocess.DEVNULL)
        started=True
        with psycopg.connect(host=str(folder), port=55432, user='test_runner', dbname='postgres', autocommit=True) as db:
            db.execute('CREATE DATABASE payments_test')
        env=dict(os.environ,TEST_DATABASE_URL=f'postgresql+psycopg://test_runner@/payments_test?host={folder}&port=55432')
        subprocess.run([sys.executable,'-m','pytest','-q'],cwd=ROOT,env=env,check=True)
    finally:
        if started:
            subprocess.run([str(PG/'pg_ctl'),'-D',str(folder/'data'),'-m','fast','-w','stop'],check=True,stdout=subprocess.DEVNULL)
