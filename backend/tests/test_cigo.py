import os
os.environ["DATABASE_URL"]="sqlite://"
import json
from datetime import date, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from fastapi import FastAPI
from fastapi.testclient import TestClient
from openpyxl import load_workbook
from app.database import Base,get_db
from app.models import Cantiere,User,Assegnazione,PresenzaGiornaliera
from app.security import get_current_user
from app.cigo import router,scheduler,Config,Observation,Review,Audit,today
from app.cigo_meteo import day_hours,assess

def test_dst_and_missing():
    assert len(day_hours(date(2026,3,29)))==23
    assert len(day_hours(date(2026,10,25)))==25
    d=date(2026,12,16); cfg=dict(inizio="08:00",fine="10:00",categoria="finiture",soglia_mm=1)
    h=day_hours(d)
    assert assess(d,[],cfg)["stato_meteo"]=="incompleto"
    assert assess(d,[SimpleNamespace(end_utc=h[8],mm=1.2)],cfg)["stato_meteo"]=="potenziale"
    result=assess(d,[SimpleNamespace(end_utc=h[8],mm=0)],cfg)
    assert result["stato_meteo"]=="incompleto" and result["mm_turno"]==0
    assert assess(d,[SimpleNamespace(end_utc=h[8],mm=0),SimpleNamespace(end_utc=h[9],mm=0)],cfg)["stato_meteo"]=="asciutto"

@pytest.fixture
def env():
    engine=create_engine("sqlite://",connect_args={"check_same_thread":False},poolclass=StaticPool)
    Base.metadata.create_all(engine)
    Session=sessionmaker(bind=engine)
    d=today()-timedelta(days=1)
    with Session() as db:
        db.add_all([User(id=1,nome="Admin",cognome="Test",email="a@test.local",password_hash="x",ruolo="admin"),User(id=2,nome="Operaio",cognome="Test",email="b@test.local",password_hash="x",ruolo="operaio"),Cantiere(id=1,nome="Test",latitudine=41.89,longitudine=12.49,attivo=True),Cantiere(id=2,nome="Altro",latitudine=42,longitudine=13,attivo=True)])
        db.add_all([Assegnazione(operaio_id=2,cantiere_id=i,data_inizio=d) for i in [1,2]])
        db.add(PresenzaGiornaliera(operaio_id=2,cantiere_id=1,data=d,ingresso=datetime.combine(d,datetime.min.time()),uscita=datetime.combine(d,datetime.min.time())+timedelta(hours=4),ore_lavorate=4,valida=True))
        db.commit()
    app=FastAPI();app.include_router(router);app.include_router(scheduler)
    role={"ruolo":"admin"}
    app.dependency_overrides[get_current_user]=lambda:SimpleNamespace(id=1,ruolo=role["ruolo"])
    def dep():
        with Session() as db: yield db
    app.dependency_overrides[get_db]=dep
    return TestClient(app),Session,d,role

def test_admin_only(env):
    c,_,d,role=env
    role["ruolo"]="operaio"
    for path in ["/cantieri","/calendario?mese="+d.isoformat()[:7],"/giornata/1/"+str(d),"/export?mese="+d.isoformat()[:7]]:
        assert c.get("/admin/cigo"+path).status_code==403
    assert c.post("/internal/cigo/sincronizza",json={"end_utc":day_hours(d)[0]}).status_code==403

def test_config_sync_review_evidence_excel(env,monkeypatch):
    c,Session,d,_=env
    conf=dict(enabled=True,categoria="finiture",inizio="08:00",fine="17:00",fonte_regionale="lazio")
    for cid in (1,2):
        assert c.put(f"/admin/cigo/cantieri/{cid}",json=conf).status_code==200
    h=day_hours(d)[8]
    calls=[]
    def fake(end,sites):
        calls.append(end);return ({s.id:2.1 for s in sites},"SRT1/test.tif","a"*64)
    monkeypatch.setattr("app.cigo.sample_radar",fake)
    for _ in range(2): assert c.post("/admin/cigo/sincronizza",json={"end_utc":h}).status_code==200
    assert len(calls)==1
    url=f"/admin/cigo/giornata/1/{d}"
    j=c.get(url).json();assert j["meteo"]["stato_meteo"]=="potenziale"
    assert j["operai"][0]["ore_giornata"]==4
    payload=dict(stato="confermata",motivazione="Sospensione effettiva 4 ore",lavorazione="intonaco esterno",fonte="lazio",riferimento="Bollettino XYZ",operai=[dict(id=2,minuti=241,previsti=480)])
    assert c.put(url,json=payload).status_code==400
    payload["operai"][0]["minuti"]=240
    r=c.put(url,json=payload);assert r.status_code==200,r.text
    assert c.put(url,json=payload).status_code==409
    assert c.put(f"/admin/cigo/giornata/2/{d}",json=payload).status_code==400
    evidence=c.post(f"/admin/cigo/documenti/1/{d}",files={"file":("bollettino.pdf",b"%PDF-1.4 test","application/pdf")})
    assert evidence.status_code==200,evidence.text
    id=evidence.json()["id"];assert c.get(f"/admin/cigo/documenti/{id}").content==b"%PDF-1.4 test"
    assert len(c.get(url).json()["documenti"])==1
    res=c.get("/admin/cigo/export?mese="+str(d)[:7]);assert res.status_code==200
    wb=load_workbook(BytesIO(res.content));assert wb["Pratiche CIGO"]["G2"].number_format=="[h]:mm"
    with Session() as db:
        assert db.query(PresenzaGiornaliera).one().ore_lavorate==4
        assert db.query(Observation).count()==2
        assert db.query(Review).count()==1
        assert db.query(Audit).count()==4

def test_sample_real_format(monkeypatch):
    from app import cigo_meteo as cm
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.transform import from_origin
    import numpy as np
    end=day_hours(date(2026,12,16))[0]
    with MemoryFile() as f:
        with f.open(driver="GTiff",height=1,width=2,count=1,dtype="float32",crs="EPSG:4326",transform=from_origin(12,42,1,1)) as ds:
            ds.write(np.array([[0,-9999]],dtype="float32"),1)
        raw=f.read()
    monkeypatch.setattr(cm,"fetch_json",lambda *a,**k:{"key":datetime.fromtimestamp(end,cm.UTC).strftime("SRT1/%d-%m-%Y-%H-%M.tif"),"url":"https://s3-prod-dpc-radar.s3.eu-south-1.amazonaws.com/x"})
    monkeypatch.setattr(cm,"urlopen",lambda *a,**k:BytesIO(raw))
    result,_,_=cm.sample_radar(end,[SimpleNamespace(id=1,longitudine=12.4,latitudine=41.5),SimpleNamespace(id=2,longitudine=13.4,latitudine=41.5),SimpleNamespace(id=3,longitudine=15,latitudine=41.5)])
    assert result=={1:0,2:None,3:None}

def test_r02_backfill_all_active_and_idempotent(env,monkeypatch):
    from app.cigo import archive_hours
    c,Session,d,role=env
    # Site 1 intentionally unconfigured, site 2 explicitly disabled.
    conf=dict(enabled=False,categoria="finiture",inizio="08:00",fine="17:00",fonte_regionale="lazio")
    assert c.put("/admin/cigo/cantieri/2",json=conf).status_code==200
    with Session() as db:
        db.add(Cantiere(id=3,nome="Chiuso",latitudine=41,longitudine=12,attivo=False))
        db.commit()
    latest=day_hours(d)[-1]
    monkeypatch.setattr("app.cigo.last_hour",lambda:latest)
    token="X"*64
    monkeypatch.setenv("CIGO_SYNC_TOKEN",token)
    headers={"X-Cigo-Token":token}
    assert c.get("/internal/cigo/piano").status_code==403
    assert c.get("/internal/cigo/piano",headers={"X-Cigo-Token":"Y"*64}).status_code==403
    p=c.get("/internal/cigo/piano",headers=headers).json()
    assert p["cantieri_attivi"]==2
    assert p["valori_attesi"]==2*len(p["ore"]) and all(h<=latest for h in p["ore"])
    hour=day_hours(d)[8]
    called=[]
    def fake(end,sites):
        called.append([s.id for s in sites])
        return {s.id:0.0 if s.id==1 else 2.0 for s in sites},"SRT1/test.tif","a"*64
    monkeypatch.setattr("app.cigo.sample_radar",fake)
    r=c.post("/internal/cigo/sincronizza",json={"end_utc":hour},headers=headers).json()
    assert r["salvati"]==2 and called==[[1,2]]
    assert c.post("/internal/cigo/sincronizza",json={"end_utc":hour},headers=headers).json()["già_archiviati"]==2
    p2=c.get("/internal/cigo/piano",headers=headers).json()
    assert hour not in p2["ore"] and p2["valori_validi"]==2
    assert c.get(f"/admin/cigo/giornata/2/{d}").json()["meteo"]["stato_meteo"]=="meteo_pioggia"
    assert c.get(f"/admin/cigo/giornata/1/{d}").json()["meteo"]["stato_meteo"]=="incompleto"
    assert c.get("/admin/cigo/archivio/stato").json()["ultimo_dato"]
    role["ruolo"]="operaio"
    assert c.get("/admin/cigo/archivio/stato").status_code==403
    assert c.get("/admin/cigo/archivio/piano").status_code==403
    with Session() as db:
        assert db.query(PresenzaGiornaliera).one().ore_lavorate==4
        assert db.query(Observation).count()==2

def test_r02_retry_nodata_and_changed_coordinates(env,monkeypatch):
    c,Session,d,_=env
    h=day_hours(d)[8]
    monkeypatch.setattr("app.cigo.last_hour",lambda:day_hours(d)[-1])
    monkeypatch.setattr("app.cigo.sample_radar",lambda end,sites:({s.id:None if s.id==1 else 0 for s in sites},"SRT1/test.tif","a"*64))
    assert c.post("/admin/cigo/sincronizza",json={"end_utc":h}).json()["mancanti"]==1
    assert h in c.get("/admin/cigo/archivio/piano").json()["ore"]
    hits=[]
    def fake(end,sites):
        hits.extend(s.id for s in sites)
        return {s.id:0 for s in sites},"SRT1/test.tif","a"*64
    monkeypatch.setattr("app.cigo.sample_radar",fake)
    assert c.post("/admin/cigo/sincronizza",json={"end_utc":h}).json()["salvati"]==1
    assert hits==[1]
    assert h not in c.get("/admin/cigo/archivio/piano").json()["ore"]
    with Session() as db:
        db.get(Cantiere,1).latitudine=41.8;db.commit()
    assert h in c.get("/admin/cigo/archivio/piano").json()["ore"]

def test_r02_rolling_window_and_status():
    from app.cigo import archive_hours,calendar_assess
    from app.cigo_meteo import UTC
    fixed=datetime(2026,12,19,6,15,tzinfo=UTC)
    hours=archive_hours(fixed)
    assert hours[0]==day_hours(date(2026,12,6))[0]
    assert hours[-1]==int(fixed.timestamp())//3600*3600
    assert len(hours)==len(set(hours))
    cfg=dict(enabled=False,inizio="07:00",fine="19:00",categoria="restauro",soglia_mm=None)
    d=today()-timedelta(days=15)
    assert calendar_assess(d,[],cfg,[],True)["stato_meteo"]=="storico"
    d=today()-timedelta(days=1)
    obs=[SimpleNamespace(end_utc=h,mm=0) for h in day_hours(d)]
    assert calendar_assess(d,obs,cfg,[],True)["stato_meteo"]=="asciutto"
    assert calendar_assess(d,obs,cfg,[],True)["archivio"]=="completo"
