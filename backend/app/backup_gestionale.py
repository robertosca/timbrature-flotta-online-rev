"""Esportazione gestionale di sola lettura, riservata all'amministratore."""
import base64
import json
import tempfile
from datetime import datetime, timezone
from decimal import Decimal
from zipfile import ZipFile, ZIP_DEFLATED
from fastapi import APIRouter, Depends
from fastapi.responses import StreamingResponse
from sqlalchemy import MetaData, Table, select, inspect
from .database import engine, Base
from .security import require_admin

router=APIRouter(prefix="/admin",dependencies=[Depends(require_admin)])

def encode(value):
    if isinstance(value,(bytes,bytearray,memoryview)):return {"encoding":"base64","data":base64.b64encode(value).decode("ascii")}
    if isinstance(value,Decimal):return str(value)
    if hasattr(value,"isoformat"):return value.isoformat()
    raise TypeError(type(value).__name__)

@router.get("/backup-gestionale")
def backup():
    out=tempfile.SpooledTemporaryFile(max_size=8*1024*1024, mode="w+b")
    created=datetime.now(timezone.utc)
    manifest={"created_utc":created.isoformat(),"format":"JSON Lines / UTF-8","tables":{},"missing":[],"excluded":"Password, hash e credenziali tecniche; non è un dump ripristinabile automaticamente."}
    try:
        with engine.connect() as conn:
            if conn.dialect.name=="postgresql":conn=conn.execution_options(isolation_level="REPEATABLE READ")
            with conn.begin():
                existing=set(inspect(conn).get_table_names())
                with ZipFile(out,"w",ZIP_DEFLATED) as z:
                    for name in sorted(Base.metadata.tables):
                        if name not in existing:
                            manifest["missing"].append(name);continue
                        table=Table(name,MetaData(),autoload_with=conn)
                        cols=[c for c in table.columns if not any(k in c.name.lower() for k in ("password","secret","token","api_key","credential"))]
                        n=0
                        with z.open(f"dati/{name}.jsonl","w",force_zip64=True) as f:
                            with conn.execute(select(*cols).execution_options(stream_results=True)) as result:
                                for row in result.mappings():
                                    f.write((json.dumps(dict(row),ensure_ascii=False,default=encode)+"\n").encode("utf-8"));n+=1
                        manifest["tables"][name]=n
                    z.writestr("manifest.json",json.dumps(manifest,ensure_ascii=False,indent=2))
                    z.writestr("LEGGIMI.txt","Archivio gestionale riservato. Contiene dati personali e GPS: conservare in luogo protetto. I documenti binari sono rappresentati in Base64. Controllare manifest.json per conteggi e tabelle non presenti. Non contiene credenziali né sostituisce un backup tecnico PostgreSQL.")
        out.seek(0)
    except Exception:
        out.close();raise
    def chunks():
        try:
            while True:
                data=out.read(65536)
                if not data:break
                yield data
        finally:out.close()
    return StreamingResponse(chunks(),media_type="application/zip",headers={"Content-Disposition":f'attachment; filename="Backup-gestionale-{created:%Y%m%d-%H%M%S}.zip"',"Cache-Control":"no-store"})
