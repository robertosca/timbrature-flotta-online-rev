"""Predisposizione offline CIGO. Nessuna trasmissione al portale INPS."""
from datetime import date, timedelta
from calendar import monthrange
from io import BytesIO
from zipfile import ZipFile, ZIP_DEFLATED
from xml.sax.saxutils import escape
import json
import re
from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from openpyxl import Workbook
from .database import get_db
from .models import User
from .security import require_admin
from .cigo import Review, site_or_404, employees, safe_excel, today, Evidence, validate_worker_minutes, REGIONAL

router = APIRouter(prefix="/admin/cigo/domanda", dependencies=[Depends(require_admin)])
MANUAL = "https://portale.assimpredilance.it/uploads/allegati/misug20230704_347_067_allegato_omnia_is_manuale_utente_versione_1_1_64a41bcfd169b.pdf"

def valid_cf(value):
    cf = (value or "").strip().upper()
    if not re.fullmatch(r"[A-Z]{6}[0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{2}[A-Z][0-9LMNPQRSTUV]{3}[A-Z]", cf):
        return False
    odd = dict(zip("0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ", [1,0,5,7,9,13,15,17,19,21,1,0,5,7,9,13,15,17,19,21,2,4,18,20,11,3,6,8,12,14,16,10,22,25,24,23]))
    total = sum(odd[c] if i%2==0 else int(c) if c.isdigit() else ord(c)-65 for i,c in enumerate(cf[:15]))
    return cf[-1] == chr(65+total%26)

def beneficiaries_csv(codes):
    codes = sorted(set(c.strip().upper() for c in codes))
    if not codes or not all(valid_cf(c) for c in codes):
        raise ValueError("Codici fiscali mancanti o non validi")
    return ("\r\n".join(codes)+"\r\n").encode("ascii")

class Request(BaseModel):
    cantiere_id: int
    giorni: list[date] = Field(min_length=1,max_length=31)
    azienda: str = Field(min_length=1,max_length=200)
    matricola: str = Field(pattern=r"^[0-9]{10}$")
    unita_produttiva: str = Field(min_length=1,max_length=100)
    ripresa: str = Field(min_length=1,max_length=1000)
    pagamento: str = Field(min_length=1,max_length=100)

def collect(db, req):
    if not all(s.strip() for s in (req.azienda,req.unita_produttiva,req.ripresa,req.pagamento)):
        raise HTTPException(400,"Completare i dati aziendali e la ripresa")
    days = sorted(set(req.giorni))
    if len(days)!=len(req.giorni) or days[-1]>today() or days[0].strftime("%Y-%m")!=days[-1].strftime("%Y-%m"):
        raise HTTPException(400,"Selezionare date distinte, non future, nello stesso mese")
    site = site_or_404(db,req.cantiere_id)
    reviews = db.query(Review).filter(Review.cantiere_id==site.id,Review.giorno.in_(days)).order_by(Review.giorno).all()
    if len(reviews)!=len(days) or any(r.stato!="confermata" for r in reviews):
        raise HTTPException(409,"Usare soltanto schede confermate e non già presentate")
    total=0; workers={}; detail=[]; events=[]; errors=[]
    for r in reviews:
        current={a["id"]:a for a in employees(db,site,r.giorno)}
        minutes=0; count=0
        for w in json.loads(r.operai_json):
            if not w["minuti"]: continue
            u=db.get(User,w["id"]); a=current.get(w["id"])
            if not u or not a:
                errors.append(f"{r.giorno}: operaio non disponibile (ID {w['id']})")
                continue
            try: effective=validate_worker_minutes(w,a)
            except ValueError as exc:
                errors.append(f"{r.giorno}: {a['nome']}: {exc}")
                continue
            name=u.cognome+" "+u.nome; cf=(u.codice_fiscale or "").strip().upper()
            if not valid_cf(cf): errors.append(f"{name}: codice fiscale mancante o formalmente non valido")
            workers[u.id]={"nome":name,"cf":cf,"minuti":workers.get(u.id,{}).get("minuti",0)+w["minuti"]}
            detail.append([str(r.giorno),name,cf,w["previsti"],round(a["ore_giornata"]*60),w["minuti"],round(effective),w.get("nota_effettivi","")])
            total+=w["minuti"];minutes+=w["minuti"];count+=1
        snapshot=json.loads(r.meteo_json).get("riepilogo",{})
        events.append({"giorno":str(r.giorno),"lavorazione":r.lavorazione,"motivazione":r.motivazione,"fonte":REGIONAL[r.fonte][0],"riferimento":r.riferimento,"mm":snapshot.get("mm_turno"),"ore_rilevate":snapshot.get("ore_disponibili"),"ore_attese":snapshot.get("ore_attese"),"minuti":minutes,"lavoratori":count})
    if len({w["cf"] for w in workers.values()})!=len(workers): errors.append("Codici fiscali duplicati")
    if not total: errors.append("Nessuna ora CIGO confermata")
    end=(days[0].replace(day=1)+timedelta(days=32)).replace(day=1)
    deadline=end.replace(day=monthrange(end.year,end.month)[1])
    return {"cantiere":site.nome,"indirizzo":site.indirizzo or "", "dal":str(days[0]),"al":str(days[-1]),"scadenza":str(deadline),"minuti":total,"beneficiari":len(workers),"workers":sorted(workers.values(),key=lambda w:w["nome"]),"events":events,"detail":detail,"errors":errors}

@router.post("/anteprima")
def preview(req:Request,response:Response,db:Session=Depends(get_db)):
    response.headers["Cache-Control"]="no-store"
    return collect(db,req)

def relation_pdf(req,data):
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.lib.pagesizes import A4
    buf=BytesIO(); styles=getSampleStyleSheet(); story=[]
    def p(value,style="BodyText"):
        story.append(Paragraph(escape(str(value)).replace("\n","<br/>"),styles[style]))
    p("Relazione tecnica - eventi meteorologici","Title")
    p("Bozza da verificare e sottoscrivere prima della presentazione")
    for label,value in [("Azienda",req.azienda),("Matricola INPS",req.matricola),("Unità produttiva",req.unita_produttiva),("Cantiere",data["cantiere"]+" - "+data["indirizzo"]),("Periodo",data["dal"]+" / "+data["al"]),("Causale","Motivi meteorologici - settore edilizia (verificare inquadramento)"),("Ripresa attività",req.ripresa),("Modalità pagamento",req.pagamento),("Beneficiari",data["beneficiari"]),("Totale ore richieste",f"{data['minuti']//60}:{data['minuti']%60:02}")]:
        p(f"{label}: {value}")
    for e in data["events"]:
        story.append(Spacer(1,10));p(e["giorno"],"Heading2")
        p("Lavorazione: "+e["lavorazione"]);p("Sospensione: "+e["motivazione"])
        p("Fonte e riferimento: "+e["fonte"]+" / "+e["riferimento"])
        p(f"Radar archiviato: {e['mm'] if e['mm'] is not None else 'non disponibile'} mm; copertura {e['ore_rilevate']}/{e['ore_attese']} ore. Non costituisce certificazione.")
        p(f"Lavoratori: {e['lavoratori']}; ore richieste: {e['minuti']//60}:{e['minuti']%60:02}")
    p("La presente bozza richiede verifica della non imputabilità, della temporaneità, delle alternative lavorative e dei requisiti; non costituisce domanda trasmessa.")
    p("Data e firma del datore di lavoro: _________________________")
    SimpleDocTemplate(buf,pagesize=A4).build(story);return buf.getvalue()

@router.post("/scarica")
def download(req:Request,db:Session=Depends(get_db)):
    data=collect(db,req)
    if data["errors"]: raise HTTPException(400,"; ".join(data["errors"]))
    wb=Workbook(); ws=wb.active;ws.title="Ore per giorno";ws.append(["Data","Operaio","Codice fiscale","Ore previste","Ore da timbrature","Ore CIGO","Ore effettive considerate","Motivazione verifica"])
    for row in data["detail"]:
        ws.append([safe_excel(x) for x in row[:3]]+[n/1440 for n in row[3:7]]+[safe_excel(row[7])])
        for col in (4,5,6,7): ws.cell(ws.max_row,col).number_format="[h]:mm"
    s=wb.create_sheet("Totali per lavoratore");s.append(["Operaio","Codice fiscale","Ore CIGO"])
    for w in data["workers"]:
        n=w["minuti"];s.append([safe_excel(w["nome"]),w["cf"],n/1440]);s.cell(s.max_row,3).number_format="[h]:mm"
    for sh in wb:
        sh.freeze_panes="A2";sh.auto_filter.ref=sh.dimensions
        for col in sh.columns:sh.column_dimensions[col[0].column_letter].width=max(18,len(str(col[0].value))+3)
    xlsx=BytesIO();wb.save(xlsx);buf=BytesIO()
    with ZipFile(buf,"w",ZIP_DEFLATED) as z:
        z.writestr("Beneficiari.csv",beneficiaries_csv([w["cf"] for w in data["workers"]]))
        z.writestr("Relazione_tecnica_BOZZA.pdf",relation_pdf(req,data))
        z.writestr("Prospetto_ore.xlsx",xlsx.getvalue())
        z.writestr("Riepilogo.json",json.dumps({"richiesta":req.model_dump(mode="json"),"riepilogo":data},ensure_ascii=False,indent=2))
        z.writestr("ISTRUZIONI.txt",f"Invio esclusivamente manuale su OMNIA IS.\nCSV: un codice fiscale per riga, senza intestazione (manuale INPS v1.1, §7.1, p.28: {MANUAL}). Confrontare con il tracciato scaricabile nel portale prima del caricamento.\nVerificare periodo, ore, matricola, UP, causale, modalità pagamento, ticket e requisiti; sottoscrivere la relazione.\nScadenza indicativa: {data['scadenza']}.\nIl CSV contiene esclusivamente i beneficiari; le ore sono nel prospetto separato.\nNessuna trasmissione né modifica dello stato viene effettuata.\n")
        for e in db.query(Evidence).filter(Evidence.cantiere_id==req.cantiere_id,Evidence.giorno.in_(req.giorni)).all():
            name=(e.filename or "allegato").replace("\\","/").split("/")[-1]
            z.writestr(f"Allegati/{e.giorno}_{e.id}_{name}",e.content)
    return Response(buf.getvalue(),media_type="application/zip",headers={"Content-Disposition":f'attachment; filename="CIGO-{req.cantiere_id}-{data["dal"]}.zip"',"Cache-Control":"no-store"})
