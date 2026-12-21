"""Modulo amministratore indipendente dalle timbrature e dalle paghe."""
from datetime import date, datetime, timedelta, timezone
from calendar import monthrange
from io import BytesIO
from typing import Literal
import json
import math
import logging
from hashlib import sha256
import os
import secrets
from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile, File, Header
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import Column, Integer, Float, String, Date, Text, BigInteger, Boolean, LargeBinary, ForeignKey, UniqueConstraint
from sqlalchemy.orm import Session
from openpyxl import Workbook
from .database import Base, get_db
from .models import Cantiere, User, Assegnazione, PresenzaGiornaliera, Timbratura
from .security import require_admin
from .durate import ore_nette
from .cigo_meteo import ROME, UTC, SOURCE, DOC, ORIGIN, REGIONAL, THRESHOLDS, day_hours, local_interval, assess, last_hour, sample_radar

router=APIRouter(prefix="/admin/cigo",dependencies=[Depends(require_admin)],tags=["CIGO – meteo"])
log=logging.getLogger(__name__)

class Config(Base):
    __tablename__="cigo_config"
    cantiere_id=Column(Integer,ForeignKey("cantieri.id"),primary_key=True)
    enabled=Column(Boolean,nullable=False)
    categoria=Column(String(24),nullable=False)
    inizio=Column(String(5),nullable=False)
    fine=Column(String(5),nullable=False)
    soglia_mm=Column(Float,nullable=True)
    fonte_regionale=Column(String(24),nullable=False)

class Observation(Base):
    __tablename__="cigo_meteo_ore"
    id=Column(Integer,primary_key=True)
    cantiere_id=Column(Integer,ForeignKey("cantieri.id"),nullable=False)
    end_utc=Column(BigInteger,nullable=False)
    mm=Column(Float,nullable=True)
    lat=Column(Float,nullable=False)
    lon=Column(Float,nullable=False)
    raster=Column(String(150),nullable=False)
    sha256=Column(String(64),nullable=False)
    acquired=Column(String(40),nullable=False)
    __table_args__=(UniqueConstraint("cantiere_id","end_utc"),)

class Review(Base):
    __tablename__="cigo_giornate"
    id=Column(Integer,primary_key=True)
    cantiere_id=Column(Integer,ForeignKey("cantieri.id"),nullable=False)
    giorno=Column(Date,nullable=False)
    stato=Column(String(24),nullable=False)
    motivazione=Column(Text,nullable=False)
    fonte=Column(String(24),nullable=False)
    riferimento=Column(Text,nullable=False)
    lavorazione=Column(Text,nullable=False)
    operai_json=Column(Text,nullable=False)
    meteo_json=Column(Text,nullable=False)
    updated=Column(String(40),nullable=False)
    __table_args__=(UniqueConstraint("cantiere_id","giorno"),)

class Audit(Base):
    __tablename__="cigo_audit"
    id=Column(Integer,primary_key=True)
    admin_id=Column(Integer,ForeignKey("users.id"),nullable=False)
    cantiere_id=Column(Integer,ForeignKey("cantieri.id"),nullable=False)
    giorno=Column(Date,nullable=True)
    azione=Column(String(30),nullable=False)
    payload=Column(Text,nullable=False)
    created=Column(String(40),nullable=False)

class Evidence(Base):
    __tablename__="cigo_documenti"
    id=Column(Integer,primary_key=True)
    cantiere_id=Column(Integer,ForeignKey("cantieri.id"),nullable=False)
    giorno=Column(Date,nullable=False)
    filename=Column(String(200),nullable=False)
    content=Column(LargeBinary,nullable=False)
    digest=Column(String(64),nullable=False)
    admin_id=Column(Integer,ForeignKey("users.id"),nullable=False)
    created=Column(String(40),nullable=False)
    __table_args__=(UniqueConstraint("cantiere_id","giorno","digest"),)

def now(): return datetime.now(UTC).isoformat()
def today(): return datetime.now(ROME).date()
def site_or_404(db,cid):
    s=db.get(Cantiere,cid)
    if not s: raise HTTPException(404,"Cantiere non trovato")
    return s
def config_dict(db,s):
    c=db.get(Config,s.id)
    if c: return {k:getattr(c,k) for k in ("enabled","categoria","inizio","fine","soglia_mm","fonte_regionale")}
    # No automatic classification of unconfigured restoration activities.
    # Default weather window only: no automatic CIGO qualification.
    start=s.ora_inizio_attivita or "07:00"
    finish=s.ora_fine_attivita or "18:00"
    try:
        from datetime import time
        if time.fromisoformat(start)>=time.fromisoformat(finish): raise ValueError()
    except (ValueError,TypeError):
        start,finish="07:00","18:00"
    return dict(enabled=False,categoria="restauro",inizio=start,fine=finish,soglia_mm=None,fonte_regionale="altro")

def observed(db,s,day):
    hours=day_hours(day)
    return db.query(Observation).filter(Observation.cantiere_id==s.id,Observation.end_utc>=hours[0],Observation.end_utc<=hours[-1],Observation.lat==s.latitudine,Observation.lon==s.longitudine).order_by(Observation.end_utc).all()

def daily(db,s,day,cfg=None):
    cfg=cfg or config_dict(db,s)
    obs=observed(db,s,day)
    prev=[o.mm for i in (1,2) for o in observed(db,s,day-timedelta(days=i))]
    return calendar_assess(day,obs,cfg,prev,s.attivo)

def valid_coordinates(site):
    return (site.latitudine is not None and site.longitudine is not None
            and math.isfinite(site.latitudine) and math.isfinite(site.longitudine)
            and -90 <= site.latitudine <= 90 and -180 <= site.longitudine <= 180)

def active_weather_sites(db):
    return [s for s in db.query(Cantiere).filter(Cantiere.attivo==True).all() if valid_coordinates(s)]

def archive_hours(current=None):
    """14 local dates, intersected with provider's rolling 14*24h and concluded UTC hours."""
    current=current or datetime.now(UTC)
    first=current.astimezone(ROME).date()-timedelta(days=13)
    floor=int(current.timestamp())-14*86400
    last=int(current.timestamp())//3600*3600
    return [h for i in range(14) for h in day_hours(first+timedelta(days=i)) if floor<=h<=last]

def calendar_assess(day,obs,cfg,prev,active):
    result=assess(day,obs,cfg,prev)
    if day>today():
        result.update(stato_meteo="futuro",archivio="futuro")
        return result
    h=day_hours(day)
    completed=sum(x<=int(datetime.now(UTC).timestamp()) for x in h)
    observed=result["ore_giorno_disponibili"]
    if observed==len(h): coverage="completo"
    elif day<today()-timedelta(days=13): coverage="storico"
    elif day==today() and observed==completed: coverage="in_attesa"
    elif observed: coverage="parziale"
    else: coverage="assente"
    result["archivio"]=coverage
    if not active and not cfg["enabled"]:
        result["stato_meteo"]="disattivo"
    elif not cfg["enabled"]:
        # All active sites have weather irrespective of CIGO configuration.
        # Do not infer eligibility for sites where it was not enabled.
        if result["mm_turno"] is not None and result["mm_turno"]>0:
            result["stato_meteo"]="meteo_pioggia"
        elif result["ore_disponibili"]<result["ore_attese"]:
            result["stato_meteo"]="incompleto"
        else:
            result["stato_meteo"]="asciutto"
    if result["stato_meteo"]=="incompleto":
        if coverage=="storico": result["stato_meteo"]="storico"
        elif coverage=="in_attesa": result["stato_meteo"]="in_attesa"
    return result

def review_dict(r):
    if not r: return None
    return dict(stato=r.stato,motivazione=r.motivazione,fonte=r.fonte,riferimento=r.riferimento,lavorazione=r.lavorazione,operai=json.loads(r.operai_json),meteo_snapshot=json.loads(r.meteo_json),updated=r.updated)

def audit(db,admin,cid,day,action,payload):
    db.add(Audit(admin_id=admin.id,cantiere_id=cid,giorno=day,azione=action,payload=json.dumps(payload,ensure_ascii=False,default=str),created=now()))

class Settings(BaseModel):
    enabled:bool
    categoria:Literal["costruzione","scavi","finiture","restauro","protetto"]
    inizio:str=Field(pattern=r"^(?:[01][0-9]|2[0-3]):00$")
    fine:str=Field(pattern=r"^(?:[01][0-9]|2[0-3]):00$")
    soglia_mm:float|None=Field(default=None,ge=0.1,le=500,allow_inf_nan=False)
    fonte_regionale: Literal["campania","lazio","emilia-romagna","ance-campania","altro","radar-dpc"]="altro"
    @model_validator(mode="after")
    def check(self):
        if self.fine<=self.inizio: raise ValueError("Fascia oraria non valida")
        if self.categoria in ("restauro","protetto"): self.soglia_mm=None
        elif self.soglia_mm is None: self.soglia_mm=THRESHOLDS[self.categoria]
        return self

@router.get("/cantieri")
def sites(db:Session=Depends(get_db)):
    return [{"id":s.id,"nome":s.nome,"attivo":s.attivo,"lat":s.latitudine,"lon":s.longitudine,**config_dict(db,s)} for s in db.query(Cantiere).order_by(Cantiere.nome).all()]

@router.put("/cantieri/{cid}")
def save_config(cid:int,data:Settings,db:Session=Depends(get_db),admin:User=Depends(require_admin)):
    s=site_or_404(db,cid); before=config_dict(db,s); c=db.get(Config,cid) or Config(cantiere_id=cid)
    for k,v in data.model_dump().items(): setattr(c,k,v)
    db.add(c);audit(db,admin,cid,None,"config",{"prima":before,"dopo":data.model_dump()});db.commit()
    return {"ok":True}

def month_days(mese):
    try:
        d=date.fromisoformat(mese+"-01")
        return [d+timedelta(days=i) for i in range(monthrange(d.year,d.month)[1])]
    except ValueError: raise HTTPException(400,"Mese non valido (AAAA-MM)")

@router.get("/calendario")
def calendar(mese:str,db:Session=Depends(get_db)):
    days=month_days(mese)
    results=[]
    for s in db.query(Cantiere).order_by(Cantiere.nome).all():
        cfg=config_dict(db,s)
        rows=db.query(Review).filter(Review.cantiere_id==s.id,Review.giorno>=days[0],Review.giorno<=days[-1]).all()
        reviews={r.giorno:r for r in rows}
        if not s.attivo and not rows: continue
        all_obs=db.query(Observation).filter(Observation.cantiere_id==s.id,Observation.end_utc>=day_hours(days[0]-timedelta(days=2))[0],Observation.end_utc<=day_hours(days[-1])[-1],Observation.lat==s.latitudine,Observation.lon==s.longitudine).all()
        grouped={}
        for o in all_obs: grouped.setdefault(local_interval(o.end_utc)[0].date(),[]).append(o)
        out=[]
        for d in days:
            prev=[o.mm for i in (1,2) for o in grouped.get(d-timedelta(days=i),[])]
            cell=calendar_assess(d,grouped.get(d,[]),cfg,prev,s.attivo)
            r=reviews.get(d)
            out.append({"giorno":d.isoformat(),**cell,"stato_pratica":r.stato if r else None,"minuti_cigo":sum(w["minuti"] for w in json.loads(r.operai_json)) if r and r.stato in ("confermata","presentata","autorizzata") else 0})
        results.append({"id":s.id,"nome":s.nome,"enabled":cfg["enabled"],"giorni":out})
    return results

def sync_hour(db,end):
    # Skip already successfully archived coordinates; retry NoData.
    if db.bind.dialect.name=="postgresql":
        from sqlalchemy import text
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"),{"k":end})
    sites=active_weather_sites(db)
    existing={o.cantiere_id:o for o in db.query(Observation).filter(Observation.end_utc==end).all()}
    pending=[s for s in sites if not (s.id in existing and existing[s.id].mm is not None and existing[s.id].lat==s.latitudine and existing[s.id].lon==s.longitudine)]
    if not pending: return {"salvati":0,"già_archiviati":len(sites),"mancanti":0}
    values,key,digest=sample_radar(end,pending)
    for s in pending:
        o=existing.get(s.id) or Observation(cantiere_id=s.id,end_utc=end)
        o.mm=values[s.id];o.lat=s.latitudine;o.lon=s.longitudine;o.raster=key;o.sha256=digest;o.acquired=now();db.add(o)
    db.commit()
    return {"salvati":sum(x is not None for x in values.values()),"mancanti":sum(x is None for x in values.values()),"già_archiviati":len(sites)-len(pending)}

def archive_plan(db, *, source_latest=None):
    """Read-only plan, one query, no download for complete hours.
    Returns only counts/hour timestamps, never site names or coordinates.
    """
    now_utc=datetime.now(UTC)
    available=archive_hours(now_utc)
    sites=active_weather_sites(db)
    total_active=db.query(Cantiere).filter(Cantiere.attivo==True).count()
    by_id={s.id:(s.latitudine,s.longitudine) for s in sites}
    if not available or not sites:
        return {"ore":[], "ore_mancanti":0, "valori_attesi":0, "valori_validi":0,
                "cantieri_attivi":total_active,"cantieri_geolocalizzati":len(sites),
                "ultimo_dato":None,"ultima_ora_fonte":source_latest}
    if source_latest is not None:
        available=[h for h in available if h<=source_latest]
    valid={h:0 for h in available}
    last=None
    if available:
        rows=db.query(Observation).filter(Observation.cantiere_id.in_(list(by_id)),
            Observation.end_utc>=available[0],Observation.end_utc<=available[-1],
            Observation.mm.isnot(None)).all()
        for o in rows:
            if o.end_utc in valid and by_id[o.cantiere_id]==(o.lat,o.lon):
                valid[o.end_utc]+=1
                if o.acquired and (last is None or o.acquired>last): last=o.acquired
    holes=[h for h in available if valid[h]<len(sites)]
    return {"ore":holes,"ore_mancanti":len(holes),"valori_attesi":len(available)*len(sites),
            "valori_validi":sum(valid.values()),"cantieri_attivi":total_active,
            "cantieri_geolocalizzati":len(sites),"ultimo_dato":last,"ultima_ora_fonte":source_latest}

def provider_plan(db):
    try: latest=last_hour()
    except Exception: raise HTTPException(502,"Radar-DPC temporaneamente non disponibile")
    return archive_plan(db,source_latest=latest)

@router.get("/archivio/stato")
def archive_status(db:Session=Depends(get_db)):
    # Read database only. Expected hours include all concluded local hours;
    # some recent hours may still be awaiting publication by DPC.
    result=archive_plan(db)
    result.pop("ore",None)
    return result

@router.get("/archivio/piano")
def archive_admin_plan(db:Session=Depends(get_db)):
    return provider_plan(db)

@router.get("/ore-da-sincronizzare")
def hours(giorno:date,db:Session=Depends(get_db)):
    if giorno>today() or giorno<today()-timedelta(days=13): raise HTTPException(400,"Radar-DPC: intervallo recente (massimo 14 giorni)")
    try: latest=last_hour()
    except Exception: raise HTTPException(502,"Radar-DPC temporaneamente non disponibile")
    return [h for h in day_hours(giorno) if h<=latest and h in set(archive_hours())]

class SyncInput(BaseModel):
    end_utc:int

@router.post("/sincronizza")
def sync(data:SyncInput,db:Session=Depends(get_db)):
    end=data.end_utc
    if end%3600 or not int(datetime.now(UTC).timestamp())-14*86400<=end<=int(datetime.now(UTC).timestamp()): raise HTTPException(400,"Ora non disponibile")
    try: return sync_hour(db,end)
    except Exception:
        db.rollback();log.exception("Acquisizione Radar-DPC fallita")
        raise HTTPException(502,"Acquisizione Radar-DPC non riuscita; riprovare. Nessun dato inventato.")

def employees(db,s,day):
    assigned={x.operaio_id for x in db.query(Assegnazione).filter(Assegnazione.cantiere_id==s.id,Assegnazione.data_inizio<=day,(Assegnazione.data_fine==None)|(Assegnazione.data_fine>=day)).all()}
    local=db.query(PresenzaGiornaliera).filter(PresenzaGiornaliera.cantiere_id==s.id,PresenzaGiornaliera.data==day).all()
    # La giornata delle timbrature è registrata in ora locale italiana.
    start=datetime.combine(day,datetime.min.time())
    end=start+timedelta(days=1)
    punched={uid for (uid,) in db.query(Timbratura.operaio_id).filter(
        Timbratura.cantiere_id==s.id,Timbratura.data_ora>=start,Timbratura.data_ora<end,
        Timbratura.valida==True,Timbratura.tipo.in_(["ingresso","uscita"])
    ).distinct().all()}
    # Includere anche presenze storiche/rettificate, comprese quelle con un solo ingresso.
    punched.update(p.operaio_id for p in local if p.ingresso or p.uscita)
    saved=db.query(Review).filter_by(cantiere_id=s.id,giorno=day).first()
    saved_ids={w["id"] for w in json.loads(saved.operai_json)} if saved else set()
    ids=assigned|punched|saved_ids
    if not ids: return []
    all_p=db.query(PresenzaGiornaliera).filter(PresenzaGiornaliera.operaio_id.in_(ids),PresenzaGiornaliera.data==day).all()
    other={}; other_verified={}
    for r in db.query(Review).filter(Review.giorno==day,Review.cantiere_id!=s.id,Review.stato.in_(["confermata","presentata","autorizzata"])).all():
        for w in json.loads(r.operai_json):
            other[w["id"]]=other.get(w["id"],0)+w["minuti"]
            if w["minuti"] and w.get("minuti_effettivi") is not None:
                other_verified.setdefault(w["id"],set()).add(w["minuti_effettivi"])
    return [{"id":u.id,"nome":u.cognome+" "+u.nome,"ha_timbrato":u.id in punched,"ore_cantiere":sum(ore_nette(p) for p in local if p.operaio_id==u.id),"ore_giornata":sum(ore_nette(p) for p in all_p if p.operaio_id==u.id),"presenza_incompleta":(u.id in punched and not any(p.operaio_id==u.id and (p.ingresso or p.uscita) for p in local)) or any(not(p.valida and p.ingresso and p.uscita) for p in all_p if p.operaio_id==u.id),"minuti_altre_cigo":other.get(u.id,0),"effettivi_verificati_altrove":sorted(other_verified.get(u.id,set()))} for u in db.query(User).filter(User.id.in_(ids),User.ruolo=="operaio").order_by(User.cognome,User.nome).all()]

def split_employees(candidates, saved_workers):
    # Preservare ogni riga già significativa, anche se priva di timbrature.
    recorded={w["id"] for w in saved_workers if w.get("minuti") or w.get("minuti_effettivi") is not None or w.get("nota_effettivi") or w.get("previsti",480)!=480}
    visible=[w for w in candidates if w["ha_timbrato"] or w["id"] in recorded]
    available=[w for w in candidates if not w["ha_timbrato"] and w["id"] not in recorded]
    return visible,available

@router.get("/giornata/{cid}/{giorno}")
def detail(cid:int,giorno:date,db:Session=Depends(get_db)):
    s=site_or_404(db,cid);cfg=config_dict(db,s);obs=observed(db,s,giorno)
    r=db.query(Review).filter_by(cantiere_id=cid,giorno=giorno).first()
    endmonth=giorno.replace(day=1)+timedelta(days=32); endmonth=endmonth.replace(day=1)
    deadline=endmonth.replace(day=monthrange(endmonth.year,endmonth.month)[1])
    by={o.end_utc:o for o in obs}
    meteo=daily(db,s,giorno,cfg)
    visible,available=split_employees(employees(db,s,giorno), json.loads(r.operai_json) if r else [])
    return {"config":cfg,"meteo":meteo,"riferimento_radar":radar_reference(s,giorno,meteo,cfg),"fonte_radar":SOURCE,"url_radar":ORIGIN,"fonti_regionali":REGIONAL,"scadenza_indicativa":deadline.isoformat(),"ore":[{"end_utc":h,"inizio":local_interval(h)[0].isoformat(),"fine":local_interval(h)[1].isoformat(),"mm":by[h].mm if h in by else None,"raster":by[h].raster if h in by else None,"sha256":by[h].sha256 if h in by else None} for h in day_hours(giorno)],"operai":visible,"operai_aggiungibili":available,"pratica":review_dict(r),"documenti":[{"id":e.id,"nome":e.filename,"sha256":e.digest,"caricato":e.created} for e in db.query(Evidence.id,Evidence.filename,Evidence.digest,Evidence.created).filter(Evidence.cantiere_id==cid,Evidence.giorno==giorno).all()]}

def radar_reference(s,giorno,meteo,cfg):
    if meteo.get("mm_giorno") is None and meteo.get("mm_turno") is None:
        return ""
    def mm(v): return "non disponibile" if v is None else f"{v:.2f} mm".replace(".",",")
    return (f"{SOURCE} – {giorno:%d/%m/%Y} – {s.nome[:180]}. "
            f"Fascia {cfg['inizio']}–{cfg['fine']}: {mm(meteo.get('mm_turno'))}, "
            f"{meteo.get('ore_disponibili',0)}/{meteo.get('ore_attese',0)} ore disponibili. "
            f"Giornata: {mm(meteo.get('mm_giorno'))}, "
            f"{meteo.get('ore_giorno_disponibili',0)}/{meteo.get('ore_giorno_attese',0)} ore disponibili. "
            f"Fonte {ORIGIN}. Somme delle sole ore disponibili; dato radar, non bollettino certificato.")

def effective_minutes(w,a):
    # A verified daily override does not modify punches or payroll.
    # It must explicitly document the actual work (including other sites).
    if w.get("minuti_effettivi") is not None:
        if not str(w.get("nota_effettivi") or "").strip():
            raise ValueError("Motivare la verifica delle ore effettive")
        return w["minuti_effettivi"]
    if a.get("presenza_incompleta"):
        raise ValueError("Presenza incompleta: verificare le ore effettive e motivare")
    return a["ore_giornata"]*60

def validate_worker_minutes(w,a):
    worked=effective_minutes(w,a)
    if any(abs(worked-v)>1e-6 for v in a.get("effettivi_verificati_altrove",[])):
        raise ValueError("Ore effettive giornaliere discordanti con altra scheda CIGO: riconciliare prima")
    if w["minuti"]+a["minuti_altre_cigo"]+worked>w["previsti"]+1e-6:
        raise ValueError("Ore effettive e CIGO (anche altri cantieri) oltre il turno previsto")
    return worked

class Worker(BaseModel):
    id:int
    minuti:int=Field(ge=0,le=1440)
    previsti:int=Field(ge=0,le=1440)
    minuti_effettivi:int|None=Field(default=None,ge=0,le=1440)
    nota_effettivi:str=Field(default="",max_length=1000)

class ReviewInput(BaseModel):
    stato:Literal["da_verificare","esclusa","confermata","presentata","autorizzata","respinta"]
    motivazione:str=Field(default="",max_length=4000)
    lavorazione:str=Field(default="",max_length=500)
    fonte:Literal["campania","lazio","emilia-romagna","ance-campania","altro","radar-dpc"]="altro"
    riferimento:str=Field(default="",max_length=1000)
    operai:list[Worker]=Field(default_factory=list,max_length=500)
    updated:str|None=None

@router.put("/giornata/{cid}/{giorno}")
def save_review(cid:int,giorno:date,data:ReviewInput,db:Session=Depends(get_db),admin:User=Depends(require_admin)):
    if giorno>today(): raise HTTPException(400,"Giorno futuro")
    s=site_or_404(db,cid)
    # Serialize review writes: daily ceiling must consider simultaneous edits for other sites.
    if db.bind.dialect.name=="postgresql":
        from sqlalchemy import text
        db.execute(text("SELECT pg_advisory_xact_lock(:k)"),{"k":giorno.toordinal()+1500000000})
    r=db.query(Review).filter_by(cantiere_id=cid,giorno=giorno).first()
    if (r.updated if r else None)!=data.updated: raise HTTPException(409,"Giornata modificata: ricaricare")
    previous=review_dict(r)
    allowed={w["id"]:w for w in employees(db,s,giorno)}
    if len(set(w.id for w in data.operai))!=len(data.operai): raise HTTPException(400,"Operai duplicati")
    active=data.stato in ("confermata","presentata","autorizzata")
    cfg=config_dict(db,s); meteo=daily(db,s,giorno,cfg)
    if data.fonte=="radar-dpc":
        data.riferimento=radar_reference(s,giorno,meteo,cfg)
    if active and (not data.motivazione.strip() or not data.lavorazione.strip() or not data.riferimento.strip() or not any(w.minuti for w in data.operai)):
        raise HTTPException(400,"Indicare sospensione effettiva, lavorazione, riferimento meteo e ore confermate")
    for w in data.operai:
        if w.id not in allowed: raise HTTPException(400,"Operaio non assegnato o presente in cantiere")
        a=allowed[w.id]
        if w.minuti>w.previsti: raise HTTPException(400,"Ore CIGO oltre il turno previsto")
        if active and w.minuti:
            try: validate_worker_minutes(w.model_dump(),a)
            except ValueError as exc: raise HTTPException(400,a["nome"]+": "+str(exc))
    if r is None: r=Review(cantiere_id=cid,giorno=giorno)
    for k in ("stato","motivazione","lavorazione","fonte","riferimento"):setattr(r,k,getattr(data,k))
    r.operai_json=json.dumps([w.model_dump() for w in data.operai])
    r.meteo_json=json.dumps({"fonte":SOURCE,"config":cfg,"riepilogo":meteo,"raster":[{"end":o.end_utc,"mm":o.mm,"key":o.raster,"sha256":o.sha256} for o in observed(db,s,giorno)]})
    r.updated=now();db.add(r);audit(db,admin,cid,giorno,"pratica",{"prima":previous,"dopo":review_dict(r)});db.commit()
    return review_dict(r)

def safe_excel(s):
    return "'"+s if isinstance(s,str) and s.lstrip().startswith(("=","+","-","@")) else s

@router.get("/export")
def export(mese:str,db:Session=Depends(get_db)):
    days=month_days(mese);wb=Workbook();ws=wb.active;ws.title="Pratiche CIGO"
    ws.append(["Data","Cantiere","Operaio","Stato","Ore previste","Ore da timbrature (attuali)","Ore CIGO registrate","Lavorazione","Motivazione","Fonte / riferimento","Scadenza da verificare","Ore effettive verificate (se inserite)","Motivazione verifica"])
    total=wb.create_sheet("Totali per operaio");total.append(["Operaio","Ore confermate","Ore presentate","Ore autorizzate","Totale attivo"])
    rel=wb.create_sheet("Schede relazione");rel.append(["Data","Cantiere","Stato","Lavorazione","Motivazione / orari","Fonte","Riferimento","Meteo al salvataggio (mm fascia)","Ore rilevate","Ore attese","Nota"])
    docs=wb.create_sheet("Documenti");docs.append(["Giorno","Cantiere","File","SHA256","Archiviato UTC"])
    totals={}
    met=wb.create_sheet("Meteo archiviato");met.append(["Cantiere","Ora fine UTC","Ora fine Italia","mm (1h)","Lat","Lon","Raster","SHA256","Acquisito UTC","Fonte"])
    for r in db.query(Review).filter(Review.giorno>=days[0],Review.giorno<=days[-1]).order_by(Review.giorno).all():
        s=site_or_404(db,r.cantiere_id); workers={w["id"]:w for w in employees(db,s,r.giorno)}
        snap=json.loads(r.meteo_json).get("riepilogo",{})
        rel.append([r.giorno,safe_excel(s.nome),r.stato,safe_excel(r.lavorazione),safe_excel(r.motivazione),REGIONAL[r.fonte][0],safe_excel(r.riferimento),snap.get("mm_turno"),snap.get("ore_disponibili"),snap.get("ore_attese"),"Bozza di lavoro: relazione e requisiti da verificare"])
        for w in json.loads(r.operai_json) or [{"id":None,"previsti":0,"minuti":0}]:
            u=db.get(User,w["id"]) if w["id"] else None
            a=workers.get(w["id"],{})
            if u and r.stato in ("confermata","presentata","autorizzata"):
                t=totals.setdefault(u.id,[u.cognome+" "+u.nome,0,0,0])
                t[["confermata","presentata","autorizzata"].index(r.stato)+1]+=w["minuti"]
            end=(r.giorno.replace(day=1)+timedelta(days=32)).replace(day=1)
            deadline=end.replace(day=monthrange(end.year,end.month)[1])
            ws.append([r.giorno,safe_excel(s.nome),safe_excel(u.cognome+" "+u.nome) if u else "",r.stato,w["previsti"]/1440,a.get("ore_giornata",0)/24,w["minuti"]/1440,safe_excel(r.lavorazione),safe_excel(r.motivazione),safe_excel(REGIONAL[r.fonte][0]+" / "+r.riferimento),deadline,w["minuti_effettivi"]/1440 if w.get("minuti_effettivi") is not None else None,safe_excel(w.get("nota_effettivi",""))])
            for i in (5,6,7,12): ws.cell(ws.max_row,i).number_format="[h]:mm"
    for v in sorted(totals.values(),key=lambda x:x[0]):
        total.append([safe_excel(v[0]),*[n/1440 for n in v[1:]],sum(v[1:])/1440])
        for i in range(2,6): total.cell(total.max_row,i).number_format="[h]:mm"
    for e in db.query(Evidence.giorno,Evidence.filename,Evidence.digest,Evidence.created,Cantiere.nome).join(Cantiere,Cantiere.id==Evidence.cantiere_id).filter(Evidence.giorno>=days[0],Evidence.giorno<=days[-1]).all():
        docs.append([e.giorno,safe_excel(e.nome),safe_excel(e.filename),e.digest,e.created])
    for o,s in db.query(Observation,Cantiere).join(Cantiere,Cantiere.id==Observation.cantiere_id).filter(Observation.end_utc>=day_hours(days[0])[0],Observation.end_utc<=day_hours(days[-1])[-1]).order_by(Observation.end_utc).all():
        met.append([safe_excel(s.nome),datetime.fromtimestamp(o.end_utc,UTC).isoformat(),local_interval(o.end_utc)[1].isoformat(),o.mm,o.lat,o.lon,o.raster,o.sha256,o.acquired,SOURCE])
    for sh in wb:
        sh.freeze_panes="A2";sh.auto_filter.ref=sh.dimensions
        for col in sh.columns: sh.column_dimensions[col[0].column_letter].width=min(65,max(15,len(str(col[0].value))+2))
    buf=BytesIO();wb.save(buf)
    return Response(buf.getvalue(),media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":f'attachment; filename="CIGO-{mese}.xlsx"'})

@router.post("/documenti/{cid}/{giorno}")
def upload_evidence(cid:int,giorno:date,file:UploadFile=File(...),db:Session=Depends(get_db),admin:User=Depends(require_admin)):
    site_or_404(db,cid)
    if giorno>today(): raise HTTPException(400,"Giorno futuro")
    name=(file.filename or "").replace("\\","/").split("/")[-1][:200]
    if not name.lower().endswith((".pdf",".p7m",".csv")) or any(ord(c)<32 for c in name):
        raise HTTPException(400,"Caricare un PDF, P7M o CSV ufficiale")
    content=file.file.read(5_000_001)
    if not content or len(content)>5_000_000: raise HTTPException(400,"Documento vuoto o oltre 5 MB")
    if name.lower().endswith(".pdf") and not content.startswith(b"%PDF-"): raise HTTPException(400,"PDF non valido")
    digest=sha256(content).hexdigest()
    old=db.query(Evidence).filter_by(cantiere_id=cid,giorno=giorno,digest=digest).first()
    if old: return {"id":old.id,"duplicato":True}
    if db.query(Evidence.id).filter_by(cantiere_id=cid,giorno=giorno).count()>=10: raise HTTPException(400,"Massimo 10 documenti per giornata")
    e=Evidence(cantiere_id=cid,giorno=giorno,filename=name,content=content,digest=digest,admin_id=admin.id,created=now())
    db.add(e);audit(db,admin,cid,giorno,"documento",{"nome":name,"sha256":digest});db.commit()
    return {"id":e.id,"sha256":digest}

@router.get("/documenti/{doc_id}")
def download_evidence(doc_id:int,db:Session=Depends(get_db)):
    e=db.get(Evidence,doc_id)
    if not e: raise HTTPException(404,"Documento non trovato")
    from urllib.parse import quote
    return Response(e.content,media_type="application/octet-stream",headers={"Content-Disposition":"attachment; filename*=UTF-8''"+quote(e.filename,safe=""),"X-Content-Type-Options":"nosniff"})

# Optional machine-only endpoint, isolated from all employee and admin records.
# It returns only counts, never names, payroll data or coordinates.
scheduler=APIRouter(tags=["CIGO – acquisizione automatica"])
def require_sync_token(x_cigo_token: str = Header(default="", alias="X-Cigo-Token")):
    token = os.getenv("CIGO_SYNC_TOKEN", "").strip()
    supplied = x_cigo_token.strip()
    if len(token) < 40:
        log.warning("CIGO_SYNC: chiave Render assente o troppo corta")
    elif not supplied:
        log.warning("CIGO_SYNC: header X-Cigo-Token assente")
    elif len(supplied) < 40:
        log.warning("CIGO_SYNC: chiave GitHub troppo corta")
    elif not secrets.compare_digest(supplied.encode("utf-8"), token.encode("utf-8")):
        log.warning("CIGO_SYNC: chiavi Render e GitHub non coincidenti")
    else:
        return
    raise HTTPException(403, "Acquisizione automatica non autorizzata")

@scheduler.post("/internal/cigo/sincronizza",dependencies=[Depends(require_sync_token)])
def scheduler_sync(data: SyncInput, db: Session = Depends(get_db)):
    return sync(data, db)

@scheduler.get("/internal/cigo/piano",dependencies=[Depends(require_sync_token)])
def scheduler_plan(db:Session=Depends(get_db)):
    return provider_plan(db)

