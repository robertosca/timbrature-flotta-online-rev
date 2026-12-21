from fastapi import FastAPI, Depends, HTTPException, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from sqlalchemy import func
from pydantic import BaseModel, Field
import re
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
from calendar import monthrange
from io import BytesIO
from openpyxl import Workbook
from openpyxl.utils import get_column_letter
from .database import Base, engine, get_db
from .durate import ore_nette, hhmm, somma_ore, durata_excel
from .models import User, Cantiere, Assegnazione, Timbratura, PresenzaGiornaliera, LogSicurezza, VehicleTrip
from .schemas import LoginInput, UserCreate, CantiereCreate, AssegnazioneCreate, TimbraturaInput
from .security import hash_password, verify_password, create_access_token, get_current_user, require_admin
from .utils import distanza_metri, verifica_assegnazione, ha_ingresso_aperto, giornata_chiusa, calcola_ore, registra_log_sicurezza, SOGLIA_ACCURATEZZA_GPS


ITALY_TZ = ZoneInfo("Europe/Rome")

def now_italy():
    return datetime.now(ITALY_TZ).replace(tzinfo=None)

Base.metadata.create_all(bind=engine)

from sqlalchemy import text, Column, Integer, String, Date, Float, UniqueConstraint

class GiornoPaghe(Base):
    __tablename__ = "giorni_paghe"
    id = Column(Integer, primary_key=True)
    operaio_id = Column(Integer, nullable=False)
    data = Column(Date, nullable=False)
    pausa = Column(Integer, nullable=True)
    assenza = Column(String, nullable=True)
    ore_assenza = Column(Float, default=0)
    __table_args__ = (UniqueConstraint("operaio_id", "data"),)

class MesePaghe(Base):
    __tablename__ = "mesi_paghe"
    mese = Column(String, primary_key=True)
    stato = Column(String, nullable=False)

class CostoPaghe(Base):
    __tablename__ = "costi_paghe"
    id = Column(Integer, primary_key=True)
    operaio_id = Column(Integer, nullable=False)
    mese = Column(String, nullable=False)
    costo = Column(Float, nullable=False)
    __table_args__ = (UniqueConstraint("operaio_id", "mese"),)

# Le nuove tabelle vengono create esplicitamente tramite migrazione, non all’avvio.


def aggiorna_db():
    with engine.connect() as conn:
        try:
            conn.execute(text("ALTER TABLE cantieri ADD COLUMN ora_inizio_attivita VARCHAR DEFAULT '07:00'"))
            conn.commit()
        except Exception:
            pass

        try:
            conn.execute(text("ALTER TABLE cantieri ADD COLUMN ora_fine_attivita VARCHAR DEFAULT '18:00'"))
            conn.commit()
        except Exception:
            pass

aggiorna_db()

app = FastAPI(title="Timbrature Cantiere Pro", version="1.0.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://localhost:5173",
        "https://timbrature-flotta-frontend-rev.onrender.com",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.on_event("startup")
def seed_admin():
    db = next(get_db())
    if not db.query(User).filter(User.email == "admin@cantiere.local").first():
        db.add(User(nome="Admin", cognome="Cantiere", email="admin@cantiere.local", password_hash=hash_password("admin123"), ruolo="admin", attivo=True))
        db.commit()

@app.get("/")
def home():
    return {"status": "Sistema Timbrature Cantiere Pro attivo"}

@app.post("/auth/login")
def login(data: LoginInput, db: Session = Depends(get_db)):
    user = db.query(User).filter(User.email == data.email, User.attivo == True).first()
    if not user or not verify_password(data.password, user.password_hash):
        raise HTTPException(status_code=401, detail="Credenziali non valide")
    token = create_access_token({"sub": str(user.id), "role": user.ruolo})
    return {"access_token": token, "token_type": "bearer", "user": {"id": user.id, "nome": user.nome, "cognome": user.cognome, "ruolo": user.ruolo, "email": user.email}}

@app.get("/me")
def me(user: User = Depends(get_current_user)):
    return {"id": user.id, "nome": user.nome, "cognome": user.cognome, "ruolo": user.ruolo, "email": user.email}

@app.post("/admin/operai")
def crea_operaio(data: UserCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if db.query(User).filter(User.email == data.email).first():
        raise HTTPException(status_code=400, detail="Email già registrata")
    user = User(nome=data.nome, cognome=data.cognome, email=data.email, codice_fiscale=data.codice_fiscale, password_hash=hash_password(data.password), ruolo=data.ruolo, attivo=True)
    db.add(user); db.commit(); db.refresh(user)
    return anagrafica_operatore(user)

@app.get("/admin/operai")
def lista_operai(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return [anagrafica_operatore(u) for u in db.query(User).filter(User.attivo == True).order_by(User.cognome, User.nome).all()]


def anagrafica_operatore(u):
    # Non esporre hash delle password attraverso l'anagrafica.
    return {k: getattr(u, k) for k in ("id", "nome", "cognome", "email", "codice_fiscale", "ruolo", "attivo")}


class AnagraficaUpdate(BaseModel):
    nome: str = Field(max_length=150)
    cognome: str = Field(max_length=150)
    email: str = Field(max_length=254)
    codice_fiscale: str | None = Field(default=None, max_length=50)


@app.put("/admin/operai/{operaio_id}")
def modifica_anagrafica(operaio_id: int, data: AnagraficaUpdate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    user = db.query(User).filter(User.id == operaio_id, User.ruolo == "operaio").with_for_update().first()
    if not user:
        raise HTTPException(404, "Operaio non trovato")
    nome, cognome, email = data.nome.strip(), data.cognome.strip(), data.email.strip()
    cf = (data.codice_fiscale or "").strip().upper() or None
    if not nome or not cognome or not email:
        raise HTTPException(400, "Nome, cognome ed email sono obbligatori")
    # Consentire la correzione di altri campi anche in presenza di vecchi dati non conformi.
    if email != user.email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
        raise HTTPException(400, "Indirizzo email non valido")
    if cf and cf != (user.codice_fiscale or "").strip().upper() and not re.fullmatch(r"(?:[A-Z0-9]{16}|[0-9]{11})", cf):
        raise HTTPException(400, "Codice fiscale: inserire 16 caratteri alfanumerici o 11 cifre per il codice provvisorio")
    if email != user.email and db.query(User.id).filter(User.id != user.id, func.lower(func.trim(User.email)) == email.lower()).first():
        raise HTTPException(409, "Email già associata a un altro utente")
    if cf and cf != user.codice_fiscale and db.query(User.id).filter(User.id != user.id, func.upper(func.trim(User.codice_fiscale)) == cf).first():
        raise HTTPException(409, "Codice fiscale già associato a un altro utente: verificare eventuali duplicati")
    user.nome, user.cognome, user.email, user.codice_fiscale = nome, cognome, email, cf
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "Email o codice fiscale già registrati")
    db.refresh(user)
    return anagrafica_operatore(user)


@app.post("/admin/cantieri")
def crea_cantiere(data: CantiereCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = Cantiere(**data.model_dump())
    db.add(c); db.commit(); db.refresh(c)
    return c

@app.get("/admin/cantieri")
def lista_cantieri(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return db.query(Cantiere).filter(Cantiere.attivo == True).order_by(Cantiere.nome).all()

@app.put("/admin/cantieri/{cantiere_id}")
def modifica_cantiere(cantiere_id: int, data: CantiereCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    c = db.query(Cantiere).filter(Cantiere.id == cantiere_id).first()
    if not c: raise HTTPException(status_code=404, detail="Cantiere non trovato")
    for k, v in data.model_dump().items(): setattr(c, k, v)
    db.commit(); db.refresh(c)
    return c
@app.delete("/admin/cantieri/{cantiere_id}")
def elimina_cantiere(
    cantiere_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin)
):
    c = db.query(Cantiere).filter(Cantiere.id == cantiere_id).first()

    if not c:
        raise HTTPException(status_code=404, detail="Cantiere non trovato")

    c.attivo = False
    db.commit()

    return {"ok": True}
@app.post("/admin/assegnazioni")
def assegna(data: AssegnazioneCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):

    # 🔴 controllo duplicato (stesso operaio + stesso cantiere attivo)
    esiste = db.query(Assegnazione).filter(
        Assegnazione.operaio_id == data.operaio_id,
        Assegnazione.cantiere_id == data.cantiere_id,
        Assegnazione.data_fine == None
    ).first()

    if esiste:
        raise HTTPException(
            status_code=400,
            detail="Operaio già assegnato a questo cantiere"
        )

    # ✅ crea assegnazione
    a = Assegnazione(**data.model_dump())
    db.add(a)
    db.commit()
    db.refresh(a)

    return a
@app.get("/admin/assegnazioni")
def lista_assegnazioni(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    rows = db.query(Assegnazione).order_by(Assegnazione.data_inizio.desc()).all()
    out = []

    for a in rows:
        u = db.query(User).filter(User.id == a.operaio_id).first()
        c = db.query(Cantiere).filter(Cantiere.id == a.cantiere_id).first()

        out.append({
            "id": a.id,
            "operaio_id": a.operaio_id,
            "operaio": f"{u.nome} {u.cognome}" if u else "",
            "cantiere_id": a.cantiere_id,
            "cantiere": c.nome if c else "",
            "data_inizio": a.data_inizio,
            "data_fine": a.data_fine,
            "attiva": a.data_fine is None
        })

    return out

@app.delete("/admin/assegnazioni/{assegnazione_id}")
def elimina_assegnazione(assegnazione_id: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    a = db.query(Assegnazione).filter(Assegnazione.id == assegnazione_id).first()

    if not a:
        raise HTTPException(status_code=404, detail="Assegnazione non trovata")

    db.delete(a)
    db.commit()

    return {"ok": True}
@app.get("/operaio/cantieri")
def cantieri_assegnati(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    oggi = date.today()
    rows = db.query(Cantiere).join(Assegnazione, Assegnazione.cantiere_id == Cantiere.id).filter(
        Assegnazione.operaio_id == user.id,
        Cantiere.attivo == True,
        Assegnazione.data_inizio <= oggi,
        ((Assegnazione.data_fine == None) | (Assegnazione.data_fine >= oggi))
    ).all()
    return rows

@app.get("/operaio/mie-ore")
def mie_ore(response: Response, periodo: str | None = None, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    """Registro personale, in sola lettura. L'identità proviene dal token."""
    if user.ruolo != "operaio":
        raise HTTPException(403, "Accesso riservato all'operaio")
    response.headers["Cache-Control"] = "private, no-store"
    oggi = now_italy().date()
    if periodo is None:
        periodo = oggi.strftime("%Y-%m")
    try:
        inizio = date.fromisoformat(periodo + "-01")
        if inizio.isoformat()[:7] != periodo:
            raise ValueError()
    except (ValueError, TypeError):
        raise HTTPException(400, "Periodo non valido: usare AAAA-MM")
    if inizio > oggi:
        raise HTTPException(400, "Non è possibile consultare un mese futuro")
    fine = min(date(inizio.year, inizio.month, monthrange(inizio.year, inizio.month)[1]), oggi)
    # Il filtro per operaio è obbligatorio e non modificabile dal client.
    righe = (db.query(PresenzaGiornaliera, Cantiere.nome)
             .outerjoin(Cantiere, Cantiere.id == PresenzaGiornaliera.cantiere_id)
             .filter(PresenzaGiornaliera.operaio_id == user.id,
                     PresenzaGiornaliera.data >= inizio,
                     PresenzaGiornaliera.data <= fine)
             .order_by(PresenzaGiornaliera.data, PresenzaGiornaliera.ingresso, PresenzaGiornaliera.id)
             .all())
    giorni = {inizio + timedelta(days=i): [] for i in range((fine - inizio).days + 1)}
    for p, nome in righe:
        completo = bool(p.valida and p.ingresso and p.uscita)
        aperto = bool(p.valida and p.ingresso and not p.uscita and p.data == oggi)
        stato = "completo" if completo else ("in_corso" if aperto else "anomalia")
        ore = ore_nette(p)
        giorni[p.data].append({
            "id": p.id, "cantiere": nome or "Cantiere non disponibile",
            "ingresso": p.ingresso, "uscita": p.uscita, "stato": stato,
            "ore": ore, "ore_hhmm": hhmm(ore) if completo else None,
        })
    dettaglio = []
    for giorno, turni in giorni.items():
        ore = somma_ore(t["ore"] for t in turni)
        dettaglio.append({
            "data": giorno, "turni": turni, "ore": ore, "ore_hhmm": hhmm(ore),
            "in_corso": any(t["stato"] == "in_corso" for t in turni),
            "anomalia": any(t["stato"] == "anomalia" for t in turni),
        })
    totale = somma_ore(t["ore"] for turni in giorni.values() for t in turni)
    return {
        "periodo": periodo, "mese_corrente": oggi.strftime("%Y-%m"), "oggi": oggi,
        "totale_ore": totale, "totale_ore_hhmm": hhmm(totale),
        "giorni_lavorati": sum(any(t["stato"] == "completo" for t in g["turni"]) for g in dettaglio),
        "giorni_anomalia": sum(g["anomalia"] for g in dettaglio),
        "giorni": dettaglio,
    }


def ripartisci_pausa_giornaliera(turni, pausa=60):
    gruppi = {}
    for t in turni:
        gruppi.setdefault(t.cantiere_id, []).append(t)
    lordi = {t.id: max(0, round((t.uscita - t.ingresso).total_seconds())) for t in turni}
    capacita = {cid: sum(lordi[t.id] for t in ts) for cid, ts in gruppi.items()}
    quote = dict.fromkeys(gruppi, 0)
    residuo = min(pausa * 60, sum(capacita.values()))
    while residuo:
        disponibili = [cid for cid in sorted(gruppi) if quote[cid] < capacita[cid]]
        if not disponibili:
            break
        quota = max(1, residuo // len(disponibili))
        for cid in disponibili:
            delta = min(quota, residuo, capacita[cid] - quote[cid])
            quote[cid] += delta
            residuo -= delta
    for cid, ts in gruppi.items():
        restante = quote[cid]
        for t in ts:
            detrazione = min(restante, lordi[t.id])
            restante -= detrazione
            t.ore_lavorate = (lordi[t.id] - detrazione) / 3600
            t.note = f"Turno completo - pausa detratta: {detrazione / 60:.2f} min"

@app.post("/timbrature/timbra")
def timbra(data: TimbraturaInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    if data.tipo not in ["ingresso", "uscita"]:
        raise HTTPException(status_code=400, detail="Tipo timbratura non valido")
    now = now_italy()
    cantiere = db.query(Cantiere).filter(Cantiere.id == data.cantiere_id, Cantiere.attivo == True).first()
    if not cantiere:
        registra_log_sicurezza(db, user.id, data.cantiere_id, "CANTIERE_NON_VALIDO", data.latitudine, data.longitudine, accuratezza_gps=data.accuratezza_gps)
        return {"valida": False, "messaggio": "Cantiere non valido o non attivo."}
    if not verifica_assegnazione(db, user.id, data.cantiere_id):
        registra_log_sicurezza(db, user.id, data.cantiere_id, "OPERAIO_NON_ASSEGNATO", data.latitudine, data.longitudine, accuratezza_gps=data.accuratezza_gps)
        return {"valida": False, "messaggio": "Non sei assegnato a questo cantiere."}

    ora_corrente = now.strftime("%H:%M")

    if data.tipo == "ingresso" and ora_corrente < cantiere.ora_inizio_attivita:
        registra_log_sicurezza(
            db,
            user.id,
            data.cantiere_id,
            "INGRESSO_ANTICIPATO",
            data.latitudine,
            data.longitudine,
            accuratezza_gps=data.accuratezza_gps
        )
        return {
            "valida": False,
            "messaggio": f"Non puoi timbrare prima delle {cantiere.ora_inizio_attivita}."
        }
    
    if data.accuratezza_gps is None or data.accuratezza_gps > SOGLIA_ACCURATEZZA_GPS:
        registra_log_sicurezza(db, user.id, data.cantiere_id, "GPS_IMPRECISO", data.latitudine, data.longitudine, accuratezza_gps=data.accuratezza_gps)
        return {"valida": False, "messaggio": "GPS troppo impreciso. Spostati all’aperto e riprova."}
    db.query(User).filter(User.id == user.id).with_for_update().first()
    verifica_mese_aperto(db, now.date())
    aperte = db.query(PresenzaGiornaliera).filter(
        PresenzaGiornaliera.operaio_id == user.id,
        PresenzaGiornaliera.data == now.date(),
        PresenzaGiornaliera.ingresso != None,
        PresenzaGiornaliera.uscita == None
    ).all()
    if data.tipo == "ingresso" and aperte:
        return {"valida": False, "messaggio": "Chiudi prima il turno aperto di oggi nel cantiere di ingresso."}
    if data.tipo == "uscita" and (len(aperte) != 1 or aperte[0].cantiere_id != data.cantiere_id):
        return {"valida": False, "messaggio": "Nessun turno univoco aperto oggi in questo cantiere. Verifica il cantiere selezionato o contatta l’amministratore."}
    distanza = distanza_metri(data.latitudine, data.longitudine, cantiere.latitudine, cantiere.longitudine)
    valida = distanza <= min(200, cantiere.raggio_metri)
    if not valida:
        registra_log_sicurezza(db, user.id, data.cantiere_id, "FUORI_AREA", data.latitudine, data.longitudine, distanza, data.accuratezza_gps)
    t = Timbratura(operaio_id=user.id, cantiere_id=data.cantiere_id, tipo=data.tipo, data_ora=now, latitudine=data.latitudine, longitudine=data.longitudine, distanza=distanza, accuratezza_gps=data.accuratezza_gps, valida=valida, sospetta=not valida, motivo="OK" if valida else "Fuori area GPS", motivo_sospetto=None if valida else "Distanza superiore al raggio autorizzato")
    db.add(t)
    if not valida:
        db.commit()
        return {"valida": False, "distanza": round(distanza, 2), "messaggio": "Timbratura rifiutata: sei fuori dall’area autorizzata."}
    if data.tipo == "ingresso":
        db.add(PresenzaGiornaliera(operaio_id=user.id, cantiere_id=data.cantiere_id, data=now.date(), ingresso=now, valida=True, note="Ingresso registrato"))
    else:
        p = aperte[0]
        p.uscita = now
        p.note = "Turno completo - pausa giornaliera"
        db.flush()
        turni = db.query(PresenzaGiornaliera).filter(
            PresenzaGiornaliera.operaio_id == user.id,
            PresenzaGiornaliera.data == p.data,
            PresenzaGiornaliera.valida == True,
            PresenzaGiornaliera.ingresso != None,
            PresenzaGiornaliera.uscita != None
        ).order_by(PresenzaGiornaliera.ingresso, PresenzaGiornaliera.id).all()
        ripartisci_pausa_giornaliera(turni, pausa_giorno(db, user.id, p.data))
    db.commit()
    return {"valida": True, "distanza": round(distanza, 2), "messaggio": "Timbratura registrata correttamente."}

@app.get("/admin/dashboard")
def dashboard(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    oggi = date.today()
    return {
        "cantieri_attivi": db.query(Cantiere).filter(Cantiere.attivo == True).count(),
        "operai_attivi": db.query(User).filter(User.ruolo == "operaio", User.attivo == True).count(),
        "presenti_oggi": db.query(PresenzaGiornaliera).filter(PresenzaGiornaliera.data == oggi, PresenzaGiornaliera.ingresso != None, PresenzaGiornaliera.uscita == None).count(),
        "anomalie_oggi": db.query(LogSicurezza).filter(LogSicurezza.data_ora >= datetime.combine(oggi, datetime.min.time())).count()
    }

@app.get("/admin/presenze")
def presenze(data: str | None = None, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    q = db.query(PresenzaGiornaliera).order_by(PresenzaGiornaliera.data.desc())

    if data:
        q = q.filter(PresenzaGiornaliera.data == date.fromisoformat(data))

    rows = q.limit(300).all()
    out = []

    for p in rows:
        u = db.query(User).filter(User.id == p.operaio_id).first()
        c = db.query(Cantiere).filter(Cantiere.id == p.cantiere_id).first()

        out.append({
            "id": p.id,
            "operaio_id": p.operaio_id,
            "operaio": f"{u.nome} {u.cognome}" if u else "",
            "cantiere_id": p.cantiere_id,
            "cantiere": c.nome if c else "",
            "data": p.data,
            "ingresso": p.ingresso,
            "uscita": p.uscita,
            "ore_lavorate": p.ore_lavorate,
            "ore_lavorate_hhmm": hhmm(ore_nette(p)) if p.valida and p.ingresso and p.uscita else None,
            "valida": p.valida,
            "note": p.note,
        })

    return out
@app.get("/admin/presenti-mappa")
def presenti_mappa(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    oggi = date.today()

    presenze = db.query(PresenzaGiornaliera).filter(
        PresenzaGiornaliera.data == oggi,
        PresenzaGiornaliera.ingresso != None,
        PresenzaGiornaliera.uscita == None
    ).all()

    out = []

    for p in presenze:
        u = db.query(User).filter(User.id == p.operaio_id).first()
        c = db.query(Cantiere).filter(Cantiere.id == p.cantiere_id).first()

        ultima_timbratura = db.query(Timbratura).filter(
            Timbratura.operaio_id == p.operaio_id,
            Timbratura.cantiere_id == p.cantiere_id,
            Timbratura.tipo == "ingresso"
        ).order_by(Timbratura.data_ora.desc()).first()

        auto = db.query(VehicleTrip).filter(
            VehicleTrip.operaio_id == p.operaio_id,
            VehicleTrip.status == "IN_CORSO"
        ).first()

        out.append({
            "id": p.id,
            "operaio": f"{u.nome} {u.cognome}" if u else "",
            "cantiere": c.nome if c else "",
            "ingresso": p.ingresso,
            "latitudine": ultima_timbratura.latitudine if ultima_timbratura else None,
            "longitudine": ultima_timbratura.longitudine if ultima_timbratura else None,
            "auto_in_uso": True if auto else False,
        })

    return out

@app.get("/admin/log-sicurezza")
def log_sicurezza(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    logs = db.query(LogSicurezza).order_by(LogSicurezza.data_ora.desc()).limit(300).all()
    out = []

    for l in logs:
        u = db.query(User).filter(User.id == l.operaio_id).first() if l.operaio_id else None
        c = db.query(Cantiere).filter(Cantiere.id == l.cantiere_id).first() if l.cantiere_id else None

        out.append({
            "id": l.id,
            "operatore": f"{u.cognome} {u.nome}" if u else "—",
            "cantiere": c.nome if c else "—",
            "data_ora": l.data_ora,
            "evento": l.evento,
            "distanza": round(l.distanza, 2) if l.distanza is not None else None,
            "accuratezza_gps": round(l.accuratezza_gps, 2) if l.accuratezza_gps is not None else None,
            "note": l.note,
        })

    return out
@app.get("/admin/report-mensile")
def report_mensile(
    mese: int,
    anno: int,
    operaio_id: int | None = None,
    tutti: bool = False,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin)
):
    start = date(anno, mese, 1)
    end = date(anno, mese, monthrange(anno, mese)[1])

    q = db.query(PresenzaGiornaliera).filter(
        PresenzaGiornaliera.data >= start,
        PresenzaGiornaliera.data <= end
    )

    if not tutti and operaio_id:
        q = q.filter(PresenzaGiornaliera.operaio_id == operaio_id)

    presenze = q.order_by(PresenzaGiornaliera.data).all()

    giorni = []
    for p in presenze:
        u = db.query(User).filter(User.id == p.operaio_id).first()
        giorni.append({
            "id": p.id,
            "operaio": f"{u.cognome} {u.nome}" if u else "",
            "cantiere": db.get(Cantiere, p.cantiere_id).nome if db.get(Cantiere, p.cantiere_id) else "",
            "data": p.data,
            "ingresso": p.ingresso,
            "uscita": p.uscita,
            "ore_lavorate": p.ore_lavorate,
            "ore_lavorate_hhmm": hhmm(ore_nette(p)) if p.valida and p.ingresso and p.uscita else None,
            "note": p.note,
        })

    return {
        "totale_ore": somma_ore(ore_nette(p) for p in presenze),
        "totale_ore_hhmm": hhmm(somma_ore(ore_nette(p) for p in presenze)),
        "giorni": giorni
    }

@app.get("/admin/export-presenze")
def export_presenze(operaio_id: int, mese: int, anno: int, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    start = date(anno, mese, 1); end = date(anno, mese, monthrange(anno, mese)[1])
    operaio = db.query(User).filter(User.id == operaio_id).first()
    presenze = db.query(PresenzaGiornaliera).filter(PresenzaGiornaliera.operaio_id == operaio_id, PresenzaGiornaliera.data >= start, PresenzaGiornaliera.data <= end).order_by(PresenzaGiornaliera.data).all()
    wb = Workbook(); ws = wb.active; ws.title = "Presenze"
    ws.append(["Report presenze mensile"]); ws.append([f"Operaio: {operaio.nome} {operaio.cognome}" if operaio else ""]); ws.append([f"Mese: {mese}/{anno}"]); ws.append([])
    ws.append(["Data", "Cantiere ID", "Ingresso", "Uscita", "Ore nette (h:mm)", "Validità", "Note"])
    totale = somma_ore(ore_nette(p) for p in presenze)
    for p in presenze:
        ore = ore_nette(p)
        ws.append([p.data.strftime("%d/%m/%Y"), p.cantiere_id, p.ingresso.strftime("%H:%M") if p.ingresso else "", p.uscita.strftime("%H:%M") if p.uscita else "", ore, "OK" if p.valida else "ANOMALIA", p.note or ""])
        durata_excel(ws.cell(ws.max_row, 5), ore)
    ws.append([]); ws.append(["Totale ore", totale]); durata_excel(ws.cell(ws.max_row, 2), totale)
    ws.column_dimensions["E"].width = 22
    ws.column_dimensions["B"].width = 18
    stream = BytesIO(); wb.save(stream); stream.seek(0)
    filename = f"presenze_{operaio.cognome if operaio else operaio_id}_{mese}_{anno}.xlsx"
    return StreamingResponse(stream, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", headers={"Content-Disposition": f"attachment; filename={filename}"})

# =========================
# MODULO FLOTTA AZIENDALE
# =========================
import os, base64, uuid
import qrcode
from io import BytesIO as _BytesIO
from .models import Vehicle, VehicleTrip, VehicleTripPoint, FuelRecord, FleetSettings
from .schemas import VehicleCreate, VehicleCheckInput, VehiclePointInput, VehicleCheckoutInput, FuelInput, FleetSettingsInput

Base.metadata.create_all(bind=engine)

FRONTEND_URL = os.getenv("FRONTEND_URL", "https://flotta-frontend.onrender.com")

def _settings(db: Session) -> FleetSettings:
    s = db.query(FleetSettings).first()
    if not s:
        s = FleetSettings()
        db.add(s); db.commit(); db.refresh(s)
    return s

def _qr_data_url(text: str) -> str:
    img = qrcode.make(text)
    buf = _BytesIO(); img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")

def _vehicle_out(v: Vehicle):
    return {
        "id": v.id,
        "targa": v.targa,
        "modello": v.modello,
        "descrizione": v.descrizione,
        "status": v.status,
        "attivo": v.attivo,
        "qr_url": f"{FRONTEND_URL}/vehicle/{v.id}",
        "qr_code": v.qr_code,
        "created_at": v.created_at,
    }

def _trip_km(db: Session, trip_id: int) -> float:
    pts = db.query(VehicleTripPoint).filter(VehicleTripPoint.trip_id == trip_id).order_by(VehicleTripPoint.data_ora).all()
    coords = [(p.latitudine, p.longitudine) for p in pts]
    if len(coords) < 2:
        t = db.query(VehicleTrip).filter(VehicleTrip.id == trip_id).first()
        if t and t.start_latitudine is not None and t.end_latitudine is not None:
            return round(distanza_metri(t.start_latitudine, t.start_longitudine, t.end_latitudine, t.end_longitudine) / 1000, 2)
        return 0
    total = 0
    for a, b in zip(coords, coords[1:]):
        total += distanza_metri(a[0], a[1], b[0], b[1])
    return round(total / 1000, 2)

def _trip_out(db: Session, t: VehicleTrip):
    v = db.query(Vehicle).filter(Vehicle.id == t.vehicle_id).first()
    u = db.query(User).filter(User.id == t.operaio_id).first()
    c = db.query(Cantiere).filter(Cantiere.id == t.cantiere_id).first() if t.cantiere_id else None
    points = db.query(VehicleTripPoint).filter(VehicleTripPoint.trip_id == t.id).order_by(VehicleTripPoint.data_ora).all()
    logs_auto = db.query(LogSicurezza).filter(
        LogSicurezza.operaio_id == t.operaio_id,
        LogSicurezza.cantiere_id == t.cantiere_id,
        LogSicurezza.data_ora >= t.start_time
    ).all()
    fuel_total = sum(f.amount_euro or 0 for f in db.query(FuelRecord).filter(FuelRecord.trip_id == t.id).all())
    s = _settings(db)
    expected_km = round((fuel_total / s.fuel_price_euro_per_liter) * s.expected_km_per_liter, 2) if fuel_total else 0
    return {
        "id": t.id,
        "vehicle_id": t.vehicle_id,
        "targa": v.targa if v else "",
        "modello": v.modello if v else "",
        "operaio_id": t.operaio_id,
        "operaio": f"{u.nome} {u.cognome}" if u else "",
        "cantiere_id": t.cantiere_id,
        "cantiere": c.nome if c else "",
        "start_time": t.start_time,
        "end_time": t.end_time,
        "start_latitudine": t.start_latitudine,
        "start_longitudine": t.start_longitudine,
        "end_latitudine": t.end_latitudine,
        "end_longitudine": t.end_longitudine,
        "status": t.status,
        "km_stimati": t.km_stimati or _trip_km(db, t.id),
        "fuori_orario": t.fuori_orario,
        "anomalia_carburante": t.anomalia_carburante,
        "fuel_total_euro": round(fuel_total, 2),
        "expected_km_from_fuel": expected_km,
        "points_count": len(points),
        "anomalie": ", ".join([l.evento for l in logs_auto]) if logs_auto else "",
        "points": [{"latitudine": p.latitudine, "longitudine": p.longitudine, "data_ora": p.data_ora} for p in points],
    }

@app.post("/admin/vehicles")
def crea_vehicle(data: VehicleCreate, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    existing = db.query(Vehicle).filter(Vehicle.targa == data.targa.upper().strip()).first()
    if existing:
        raise HTTPException(status_code=400, detail="Targa già registrata")
    token = str(uuid.uuid4())
    v = Vehicle(targa=data.targa.upper().strip(), modello=data.modello, descrizione=data.descrizione, qr_token=token, status="disponibile")
    db.add(v); db.commit(); db.refresh(v)
    qr_url = f"{FRONTEND_URL}/vehicle/{v.id}"
    v.qr_code = _qr_data_url(qr_url)
    db.commit(); db.refresh(v)
    return _vehicle_out(v)

@app.get("/admin/vehicles")
def lista_vehicles(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    return [_vehicle_out(v) for v in db.query(Vehicle).order_by(Vehicle.targa).all()]

@app.get("/operaio/vehicles/{vehicle_id}")
def detail_vehicle(vehicle_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = db.query(Vehicle).filter(Vehicle.id == vehicle_id, Vehicle.attivo == True).first()
    if not v: raise HTTPException(status_code=404, detail="Autovettura non trovata")
    return {"id": v.id, "targa": v.targa, "modello": v.modello, "status": v.status}

RAGGIO_AUTO = 1000

def cantiere_auto(db, lat, lon):
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    candidati = [(distanza_metri(lat, lon, c.latitudine, c.longitudine), c.id) for c in db.query(Cantiere).filter(Cantiere.attivo == True).all()]
    vicino = min(candidati, default=None)
    return vicino[1] if vicino and vicino[0] <= RAGGIO_AUTO else None

@app.post("/operaio/vehicle-checkin")
def vehicle_checkin(data: VehicleCheckInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    v = db.query(Vehicle).filter(Vehicle.id == data.vehicle_id, Vehicle.attivo == True).first()
    if not v:
        raise HTTPException(status_code=404, detail="Autovettura non trovata")

    # Controllo che l'operaio sia assegnato al cantiere selezionato
    if data.cantiere_id:
        assegnato = db.query(Assegnazione).filter(
            Assegnazione.operaio_id == user.id,
            Assegnazione.cantiere_id == data.cantiere_id,
            (Assegnazione.data_fine == None) | (Assegnazione.data_fine >= date.today())
        ).first()

        if not assegnato:
            registra_log_sicurezza(
                db,
                user.id,
                data.cantiere_id,
                "AUTO_CANTIERE_NON_ASSEGNATO",
                data.latitudine,
                data.longitudine,
                accuratezza_gps=data.accuratezza_gps,
                note="L'operaio ha avviato un utilizzo auto per un cantiere a cui non risulta assegnato"
            )

    open_trip = db.query(VehicleTrip).filter(VehicleTrip.vehicle_id == v.id, VehicleTrip.status == "IN_CORSO").first()
    if open_trip:
        raise HTTPException(status_code=400, detail="Autovettura già in uso")

    user_open = db.query(VehicleTrip).filter(VehicleTrip.operaio_id == user.id, VehicleTrip.status == "IN_CORSO").first()
    if user_open:
        raise HTTPException(status_code=400, detail="Hai già un’autovettura in uso")

    now = now_italy()
    s = _settings(db)
    fuori = now.hour < s.working_start_hour or now.hour >= s.working_end_hour

    t = VehicleTrip(
        vehicle_id=v.id,
        operaio_id=user.id,
        cantiere_id=cantiere_auto(db, data.latitudine, data.longitudine),
        start_time=now,
        start_latitudine=data.latitudine,
        start_longitudine=data.longitudine,
        accuratezza_gps=data.accuratezza_gps,
        status="IN_CORSO",
        fuori_orario=fuori
    )

    db.add(t)
    db.commit()
    db.refresh(t)

    db.add(VehicleTripPoint(
        trip_id=t.id,
        latitudine=data.latitudine,
        longitudine=data.longitudine,
        accuratezza_gps=data.accuratezza_gps
    ))

    v.status = "in_uso"
    db.commit()
    db.refresh(t)

    return _trip_out(db, t)

@app.post("/operaio/vehicle-point")
def vehicle_point(data: VehiclePointInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = db.query(VehicleTrip).filter(VehicleTrip.id == data.trip_id, VehicleTrip.operaio_id == user.id, VehicleTrip.status == "IN_CORSO").first()
    if not t: raise HTTPException(status_code=404, detail="Viaggio non trovato o già chiuso")
    p = VehicleTripPoint(trip_id=t.id, latitudine=data.latitudine, longitudine=data.longitudine, accuratezza_gps=data.accuratezza_gps)
    db.add(p); db.commit()
    return {"ok": True}

@app.get("/operaio/active-vehicle-trip")
def active_vehicle_trip(db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    t = db.query(VehicleTrip).filter(VehicleTrip.operaio_id == user.id, VehicleTrip.status == "IN_CORSO").first()
    return _trip_out(db, t) if t else None

@app.post("/operaio/vehicle-checkout")
def vehicle_checkout(data: VehicleCheckoutInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    q = db.query(VehicleTrip).filter(
        VehicleTrip.operaio_id == user.id,
        VehicleTrip.status == "IN_CORSO"
    )

    if data.trip_id:
        q = q.filter(VehicleTrip.id == data.trip_id)

    t = q.first()

    if not t:
        raise HTTPException(status_code=404, detail="Nessun utilizzo autovettura aperto")

    db.add(VehicleTripPoint(
        trip_id=t.id,
        latitudine=data.latitudine,
        longitudine=data.longitudine,
        accuratezza_gps=data.accuratezza_gps
    ))

    t.end_time = now_italy()
    t.end_latitudine = data.latitudine
    t.end_longitudine = data.longitudine
    if t.cantiere_id is None:
        t.cantiere_id = cantiere_auto(db, data.latitudine, data.longitudine)
    t.status = "CHIUSO"

    db.flush()

    t.km_stimati = _trip_km(db, t.id)

    v = db.query(Vehicle).filter(Vehicle.id == t.vehicle_id).first()
    if v:
        v.status = "disponibile"

    db.commit()
    db.refresh(t)

    return _trip_out(db, t)

@app.delete("/admin/vehicle-trips/{trip_id}")
def delete_trip(
    trip_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin)
):
    trip = db.query(VehicleTrip).filter(VehicleTrip.id == trip_id).first()

    if not trip:
        raise HTTPException(status_code=404, detail="Viaggio non trovato")

    # elimina punti GPS
    db.query(VehicleTripPoint).filter(
        VehicleTripPoint.trip_id == trip.id
    ).delete()

    # elimina eventuali rifornimenti collegati
    db.query(FuelRecord).filter(
        FuelRecord.trip_id == trip.id
    ).delete()

    db.delete(trip)
    db.commit()

    return {"ok": True}
    
@app.delete("/admin/fuel/{fuel_id}")
def delete_fuel(
    fuel_id: int,
    db: Session = Depends(get_db),
    admin: User = Depends(require_admin)
):
    fuel = db.query(FuelRecord).filter(FuelRecord.id == fuel_id).first()

    if not fuel:
        raise HTTPException(status_code=404, detail="Rifornimento non trovato")

    db.delete(fuel)
    db.commit()

    return {"ok": True}
    

@app.post("/operaio/fuel")
def operaio_fuel(data: FuelInput, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    s = _settings(db)
    expected = round((data.amount_euro / s.fuel_price_euro_per_liter) * s.expected_km_per_liter, 2)
    f = FuelRecord(vehicle_id=data.vehicle_id, trip_id=data.trip_id, operaio_id=user.id, amount_euro=data.amount_euro, expected_km=expected, note=data.note)
    db.add(f); db.commit(); db.refresh(f)
    if data.trip_id:
        t = db.query(VehicleTrip).filter(VehicleTrip.id == data.trip_id).first()
        if t:
            km = t.km_stimati or _trip_km(db, t.id)
            min_expected = expected * (1 - s.anomaly_tolerance_percent / 100)
            if km and km < min_expected:
                t.anomalia_carburante = True
                db.commit()
    return {"id": f.id, "expected_km": f.expected_km, "amount_euro": f.amount_euro}

@app.get("/admin/vehicle-trips")
def admin_vehicle_trips(dal: date | None = None, al: date | None = None, offset: int = 0, limite: int = 30, targa: str = "", cantiere: str = "", operaio: str = "", db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    q = db.query(VehicleTrip).join(Vehicle, Vehicle.id == VehicleTrip.vehicle_id).join(User, User.id == VehicleTrip.operaio_id).outerjoin(Cantiere, Cantiere.id == VehicleTrip.cantiere_id)
    if dal: q = q.filter(VehicleTrip.start_time >= datetime.combine(dal, datetime.min.time()))
    if al: q = q.filter(VehicleTrip.start_time < datetime.combine(al + timedelta(days=1), datetime.min.time()))
    if targa: q = q.filter(Vehicle.targa.ilike(f"%{targa}%"))
    if cantiere: q = q.filter(Cantiere.nome.ilike(f"%{cantiere}%"))
    if operaio: q = q.filter((User.nome + " " + User.cognome).ilike(f"%{operaio}%"))
    trips = q.order_by(VehicleTrip.start_time.desc(), VehicleTrip.id.desc()).offset(max(0, offset)).limit(max(1, min(limite, 100))).all()
    return [_trip_out(db, t) for t in trips]

@app.put("/admin/vehicle-trips/{trip_id}/cantiere")
def correggi_cantiere_auto(trip_id: int, data: dict, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    t = db.get(VehicleTrip, trip_id)
    if not t:
        raise HTTPException(404, "Viaggio non trovato")
    cid = data.get("cantiere_id")
    if cid is not None and (not isinstance(cid, int) or not db.get(Cantiere, cid)):
        raise HTTPException(400, "Cantiere non valido")
    precedente = t.cantiere_id
    t.cantiere_id = cid
    db.add(LogSicurezza(operaio_id=admin.id, cantiere_id=cid, evento="CORREZIONE_CANTIERE_AUTO", note=f"Viaggio {trip_id}: {precedente} -> {cid}"))
    db.commit()
    return _trip_out(db, t)

@app.post("/admin/vehicle-trips/recupera-cantieri")
def recupera_cantieri_auto(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    n = 0
    for t in db.query(VehicleTrip).filter(VehicleTrip.cantiere_id == None).all():
        cid = cantiere_auto(db, t.start_latitudine, t.start_longitudine) or cantiere_auto(db, t.end_latitudine, t.end_longitudine)
        if cid is not None:
            t.cantiere_id = cid
            db.add(LogSicurezza(operaio_id=admin.id, cantiere_id=cid, evento="RECUPERO_CANTIERE_AUTO", note=f"Viaggio {t.id}"))
            n += 1
    db.commit()
    return {"aggiornati": n}

@app.get("/admin/fuel")
def admin_fuel(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    out = []
    for f in db.query(FuelRecord).order_by(FuelRecord.created_at.desc()).limit(300).all():
        v = db.query(Vehicle).filter(Vehicle.id == f.vehicle_id).first()
        u = db.query(User).filter(User.id == f.operaio_id).first() if f.operaio_id else None
        s = _settings(db)

        fuel_auto_totale = sum(
            x.amount_euro or 0
            for x in db.query(FuelRecord).filter(FuelRecord.vehicle_id == f.vehicle_id).all()
        )
        
        km_attesi_auto = round(
            (fuel_auto_totale / s.fuel_price_euro_per_liter) * s.expected_km_per_liter,
            2
        ) if fuel_auto_totale else 0
        
        trips_auto = db.query(VehicleTrip).filter(
            VehicleTrip.vehicle_id == f.vehicle_id,
            VehicleTrip.status == "CHIUSO"
        ).all()
        
        km_realizzati_auto = round(
            sum((t.km_stimati or _trip_km(db, t.id) or 0) for t in trips_auto),
            2
        )
        
        differenza_km = round(km_attesi_auto - km_realizzati_auto, 2)
        
        out.append({
            "id": f.id,
            "vehicle_id": f.vehicle_id,
            "targa": v.targa if v else "",
            "operaio": f"{u.nome} {u.cognome}" if u else "",
            "trip_id": f.trip_id,
            "amount_euro": f.amount_euro,
            "expected_km": f.expected_km,
            "km_attesi_auto": km_attesi_auto,
            "km_realizzati_auto": km_realizzati_auto,
            "differenza_km": differenza_km,
            "anomalia": differenza_km > 50,
            "note": f.note,
            "created_at": f.created_at
        })
    return out



@app.get("/admin/fleet-settings")
def admin_fleet_settings(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    s = _settings(db)
    return {"default_fuel_amount_euro": s.default_fuel_amount_euro, "fuel_price_euro_per_liter": s.fuel_price_euro_per_liter, "expected_km_per_liter": s.expected_km_per_liter, "anomaly_tolerance_percent": s.anomaly_tolerance_percent, "working_start_hour": s.working_start_hour, "working_end_hour": s.working_end_hour}

@app.put("/admin/fleet-settings")
def put_fleet_settings(data: FleetSettingsInput, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    s = _settings(db)
    for k, v in data.model_dump().items(): setattr(s, k, v)
    db.commit(); db.refresh(s)
    return admin_fleet_settings(db, admin)

@app.get("/admin/fleet-report")
def fleet_report(db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    trips = db.query(VehicleTrip).all()
    return {
        "vehicles": db.query(Vehicle).count(),
        "trips": len(trips),
        "open_trips": sum(1 for t in trips if t.status == "IN_CORSO"),
        "km_total": round(sum((t.km_stimati or 0) for t in trips), 2),
        "fuel_anomalies": sum(1 for t in trips if t.anomalia_carburante),
        "outside_working_hours": sum(1 for t in trips if t.fuori_orario),
    }


@app.get("/admin/registro-presenze")
def registro_presenze(dal: date, al: date, operaio_id: int | None = None, cantiere_id: int | None = None, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    if al < dal or (al-dal).days > 366:
        raise HTTPException(400, "Periodo non valido (massimo 367 giorni)")
    q = db.query(PresenzaGiornaliera, User, Cantiere).join(User, User.id == PresenzaGiornaliera.operaio_id).join(Cantiere, Cantiere.id == PresenzaGiornaliera.cantiere_id).filter(PresenzaGiornaliera.data >= dal, PresenzaGiornaliera.data <= al)
    if operaio_id: q = q.filter(User.id == operaio_id)
    if cantiere_id: q = q.filter(Cantiere.id == cantiere_id)
    return [{"id":p.id,"operaio_id":u.id,"operaio":f"{u.cognome} {u.nome}","cantiere_id":c.id,"cantiere":c.nome,"data":p.data,"ingresso":p.ingresso,"uscita":p.uscita,"ore":ore_nette(p),"ore_hhmm":hhmm(ore_nette(p)),"anomalia":not bool(p.valida and p.ingresso and p.uscita),"note":p.note} for p,u,c in q.order_by(User.cognome, User.nome, PresenzaGiornaliera.data, PresenzaGiornaliera.ingresso).all()]

@app.get("/admin/registro-export")
def registro_export(dal: date, al: date, operaio_id: int | None = None, cantiere_id: int | None = None, soglia: float = 8, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    rows = registro_presenze(dal, al, operaio_id, cantiere_id, db, admin)
    if not 0 <= soglia <= 24: raise HTTPException(400,"Soglia non valida")
    wb = Workbook(); ws = wb.active; ws.title = "Dettaglio"
    ws.append(["Operaio", "Cantiere", "Data", "Ingresso", "Uscita", "Ore nette (h:mm)", "Anomalia", "Note"])
    for r in rows:
        ws.append([r["operaio"],r["cantiere"],str(r["data"]),str(r["ingresso"] or ""),str(r["uscita"] or ""),r["ore"],"SI" if r["anomalia"] else "NO",r["note"] or ""])
        durata_excel(ws.cell(ws.max_row, 6), r["ore"])
    ws.freeze_panes = "C2"; ws.auto_filter.ref = ws.dimensions
    rie = wb.create_sheet("Operai e cantieri"); rie.append(["Operaio","Cantiere","Ore nette (h:mm)"])
    totals = {}
    for r in rows:
        k=(r["operaio_id"],r["cantiere_id"],r["operaio"],r["cantiere"]); totals.setdefault(k,[]).append(r["ore"])
    for k,v in totals.items():
        ore = somma_ore(v); rie.append([k[2],k[3],ore]); durata_excel(rie.cell(rie.max_row,3),ore)
    cal=wb.create_sheet("Calendario"); days=[dal+timedelta(days=i) for i in range((al-dal).days+1)]; cal.append(["Operaio"]+[str(d) for d in days]+["Totale (h:mm)"])
    for uid in sorted({r["operaio_id"] for r in rows}):
        rr=[r for r in rows if r["operaio_id"]==uid]
        valori=[somma_ore(r["ore"] for r in rr if r["data"]==d) if any(r["data"]==d for r in rr) else None for d in days]+[somma_ore(r["ore"] for r in rr)]
        cal.append([rr[0]["operaio"]]+valori)
        for col, ore in enumerate(valori, 2): durata_excel(cal.cell(cal.max_row,col),ore)
    cal.freeze_panes="B2"
    costi={(c.operaio_id,c.mese):c.costo for c in db.query(CostoPaghe).all()}
    cost=wb.create_sheet("Costi per cantiere"); cost.append(["Operaio","Cantiere","Mese","Ore nette (h:mm)","Tariffa EUR/h","Costo stimato EUR","Ore decimali (calcolo)"])
    gruppi={}
    for r in rows:
        k=(r["operaio_id"],r["operaio"],r["cantiere"],r["data"].strftime("%Y-%m")); gruppi.setdefault(k,[]).append(r["ore"])
    for (uid,nome,site,mese),valori in gruppi.items():
        ore = somma_ore(valori)
        tariffa=costi.get((uid,mese)); cost.append([nome,site,mese,ore,tariffa,round(ore*tariffa,2) if tariffa is not None else None,ore])
        durata_excel(cost.cell(cost.max_row,4),ore)
        for col in (5,6): cost.cell(cost.max_row,col).number_format = "0.00"
        cost.cell(cost.max_row,7).number_format = "0.000000"
    ass=wb.create_sheet("Assenze"); ass.append(["Operaio","Data","Causale","Ore (h:mm)","Pausa personalizzata min"])
    q=db.query(GiornoPaghe,User).join(User,User.id==GiornoPaghe.operaio_id).filter(GiornoPaghe.data>=dal,GiornoPaghe.data<=al)
    if operaio_id: q=q.filter(User.id==operaio_id)
    if not cantiere_id:
        for g,u in q.all():
            ass.append([f"{u.cognome} {u.nome}",str(g.data),g.assenza,g.ore_assenza,g.pausa]); durata_excel(ass.cell(ass.max_row,4),g.ore_assenza)
    stra=wb.create_sheet("Ordinarie e straordinarie"); stra.append(["Operaio","Data","Ore nette (h:mm)","Ordinarie indicative (h:mm)","Straordinarie indicative (h:mm)","Soglia giornaliera (h:mm)"])
    if not cantiere_id:
        giornaliere={}
        for r in rows:
            k=(r["operaio_id"],r["operaio"],r["data"]); giornaliere.setdefault(k,[]).append(r["ore"])
        for (_,nome,d),valori in giornaliere.items():
            ore = somma_ore(valori); valori_ore = [ore,min(ore,soglia),max(0,ore-soglia),soglia]
            stra.append([nome,str(d)]+valori_ore)
            for col, valore in enumerate(valori_ore,3): durata_excel(stra.cell(stra.max_row,col),valore)
    else:
        ass.append(["Assenze non attribuite a un cantiere"]); stra.append(["Selezionare tutti i cantieri per il calcolo giornaliero"])

    for sheet in wb:
        for cell in sheet[1]:
            cell.font=__import__('openpyxl').styles.Font(bold=True)
            sheet.column_dimensions[get_column_letter(cell.column)].width = max(13, len(str(cell.value or "")) + 3)
        sheet.column_dimensions["A"].width = 27
        for row in sheet:
            for cell in row:
                if cell.data_type == 'f': cell.data_type='s'
    stream=BytesIO(); wb.save(stream); stream.seek(0)
    return StreamingResponse(stream,media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",headers={"Content-Disposition":"attachment; filename=registro_presenze.xlsx"})


def blocca_mese(db, giorno):
    if db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(:namespace, :mese)"), {"namespace": 712304, "mese": giorno.year * 100 + giorno.month})

def verifica_mese_aperto(db, giorno):
    blocca_mese(db, giorno)
    m = db.get(MesePaghe, giorno.strftime("%Y-%m"))
    if m and m.stato in ("chiuso", "validato"):
        raise HTTPException(409, "Mese chiuso: contattare amministratore")

def pausa_giorno(db, uid, giorno):
    g = db.query(GiornoPaghe).filter_by(operaio_id=uid, data=giorno).first()
    return g.pausa if g and g.pausa is not None else 60

def audit_paghe(db, admin, evento, note):
    db.add(LogSicurezza(operaio_id=admin.id, evento=evento, note=note))

@app.put("/admin/paghe/rettifica/{pid}")
def rettifica_paghe(pid: int, data: dict, db: Session = Depends(get_db), admin: User = Depends(require_admin)):
    p = db.get(PresenzaGiornaliera, pid)
    if not p or not p.ingresso: raise HTTPException(404, "Presenza non trovata")
    db.query(User).filter(User.id == p.operaio_id).with_for_update().first()
    verifica_mese_aperto(db, p.data)
    db.refresh(p)
    motivo = str(data.get("motivo", "")).strip()
    try: uscita = datetime.fromisoformat(data["uscita"])
    except (ValueError, KeyError, TypeError): raise HTTPException(400, "Orario non valido")
    if not motivo or uscita.tzinfo or uscita.date() != p.data or uscita <= p.ingresso or uscita > now_italy(): raise HTTPException(400, "Uscita o motivazione non valida")
    altri = db.query(PresenzaGiornaliera).filter_by(operaio_id=p.operaio_id, data=p.data).all()
    if any(t.id != p.id and t.ingresso and t.ingresso < uscita and (not t.uscita or t.uscita > p.ingresso) for t in altri): raise HTTPException(409, "Turni sovrapposti")
    audit_paghe(db, admin, "RETTIFICA_PRESENZA", f"ID {pid}: uscita {p.uscita} -> {uscita}; ore precedenti {p.ore_lavorate}; {motivo}")
    p.uscita=uscita; p.valida=True
    ripartisci_pausa_giornaliera([t for t in altri if t.valida and t.ingresso and t.uscita], pausa_giorno(db,p.operaio_id,p.data))
    db.commit(); return {"ok":True}

@app.put("/admin/paghe/giorno/{uid}/{giorno}")
def modifica_giorno(uid:int, giorno:date, data:dict, db:Session=Depends(get_db), admin:User=Depends(require_admin)):
    modifica_giorno_impl(uid, giorno, data, db, admin)
    db.commit()
    return {"ok":True}

def modifica_giorno_impl(uid, giorno, data, db, admin):
    u=db.query(User).filter(User.id==uid, User.ruolo=="operaio").with_for_update().first()
    if not u: raise HTTPException(404,"Operaio non trovato")
    verifica_mese_aperto(db,giorno)
    pausa=data.get("pausa"); assenza=data.get("assenza"); ore=data.get("ore_assenza",0)
    if type(pausa) is not int or not 0<=pausa<=1440 or assenza not in (None,"FERIE","MALATTIA","PERMESSO","FESTIVITA","ASSENZA") or type(ore) not in (int,float) or not 0<=ore<=24 or not str(data.get("motivo", "")).strip(): raise HTTPException(400,"Dati non validi")
    g=db.query(GiornoPaghe).filter_by(operaio_id=uid,data=giorno).first()
    if not g: g=GiornoPaghe(operaio_id=uid,data=giorno); db.add(g)
    audit_paghe(db,admin,"RETTIFICA_GIORNO",f"{uid} {giorno}: {g.pausa}/{g.assenza}/{g.ore_assenza} -> {pausa}/{assenza}/{ore}; {data['motivo']}")
    g.pausa=pausa;g.assenza=assenza;g.ore_assenza=ore if assenza else 0
    turni=db.query(PresenzaGiornaliera).filter_by(operaio_id=uid,data=giorno,valida=True).all()
    ripartisci_pausa_giornaliera([t for t in turni if t.ingresso and t.uscita],pausa)
    db.flush()
    return {"ok":True}

@app.get("/admin/paghe/config")
def config_paghe(dal:date, al:date, db:Session=Depends(get_db),admin:User=Depends(require_admin)):
    return {"giorni":[{"operaio_id":g.operaio_id,"data":g.data,"pausa":g.pausa,"assenza":g.assenza,"ore_assenza":g.ore_assenza} for g in db.query(GiornoPaghe).filter(GiornoPaghe.data>=dal,GiornoPaghe.data<=al).all()],"mesi":{m.mese:m.stato for m in db.query(MesePaghe).all()},"costi":[{"operaio_id":c.operaio_id,"mese":c.mese,"costo":c.costo} for c in db.query(CostoPaghe).all()]}

@app.put("/admin/paghe/costo/{uid}/{mese}")
def costo_paghe(uid:int,mese:str,data:dict,db:Session=Depends(get_db),admin:User=Depends(require_admin)):
    try: giorno=date.fromisoformat(mese+"-01"); costo=float(data["costo"])
    except (ValueError,KeyError,TypeError): raise HTTPException(400,"Costo o mese non valido")
    verifica_mese_aperto(db,giorno)
    if not db.get(User,uid) or not 0<=costo<=10000: raise HTTPException(400,"Costo non valido")
    c=db.query(CostoPaghe).filter_by(operaio_id=uid,mese=mese).first()
    if not c: c=CostoPaghe(operaio_id=uid,mese=mese);db.add(c)
    audit_paghe(db,admin,"COSTO_PAGHE",f"{uid} {mese}: {c.costo} -> {costo}");c.costo=costo;db.commit();return {"ok":True}

@app.put("/admin/paghe/mese/{mese}")
def stato_paghe(mese:str,data:dict,db:Session=Depends(get_db),admin:User=Depends(require_admin)):
    try: giorno=date.fromisoformat(mese+"-01")
    except ValueError: raise HTTPException(400,"Mese non valido")
    blocca_mese(db, giorno)
    stato=data.get("stato")
    if stato not in ("aperto","validato","chiuso") or not str(data.get("motivo", "")).strip(): raise HTTPException(400,"Stato o motivo non valido")
    if stato in ("validato","chiuso"):
        if giorno.strftime("%Y-%m")>=now_italy().strftime("%Y-%m"): raise HTTPException(409,"Il mese deve essere terminato")
        if any(r["anomalia"] for r in registro_presenze(giorno,giorno.replace(day=monthrange(giorno.year,giorno.month)[1]),None,None,db,admin)): raise HTTPException(409,"Risolvere prima le anomalie")
    m=db.get(MesePaghe,mese)
    if not m: m=MesePaghe(mese=mese,stato="aperto");db.add(m)
    audit_paghe(db,admin,"STATO_PAGHE",f"{mese}: {m.stato} -> {stato}; {data['motivo']}");m.stato=stato;db.commit();return {"ok":True}

@app.put("/admin/paghe/assenze/{uid}")
def assenze_multiple(uid:int, data:dict, db:Session=Depends(get_db), admin:User=Depends(require_admin)):
    try:
        dal=date.fromisoformat(data["dal"]); al=date.fromisoformat(data["al"])
    except (ValueError,KeyError,TypeError): raise HTTPException(400,"Periodo non valido")
    if not 0 <= (al-dal).days <= 366: raise HTTPException(400,"Periodo non valido")
    if data.get("assenza") not in ("FERIE","MALATTIA","PERMESSO","FESTIVITA","ASSENZA"): raise HTTPException(400,"Causale non valida")
    n=0
    for i in range((al-dal).days+1):
        d=dal+timedelta(days=i)
        if data.get("solo_feriali",True) and d.weekday()>=5: continue
        modifica_giorno_impl(uid,d,{**data,"pausa":pausa_giorno(db,uid,d)},db,admin); n+=1
    db.commit(); return {"ok":True,"giorni":n}



# CIGO: solo amministratore, tabelle create con migrazione separata.
from .cigo import router as cigo_router, scheduler as cigo_scheduler
app.include_router(cigo_router)
app.include_router(cigo_scheduler)

# Predisposizione CIGO e backup: sola area amministratore.
from .cigo_domanda import router as cigo_domanda_router
from .backup_gestionale import router as backup_gestionale_router
app.include_router(cigo_domanda_router)
app.include_router(backup_gestionale_router)

