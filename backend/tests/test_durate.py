"""Con database SQLite isolato, nessun accesso al database di produzione."""
import os
os.environ["DATABASE_URL"] = "sqlite:///:memory:"
os.environ["JWT_SECRET_KEY"] = "test-only-isolated-key-not-for-deploy-0123456789"
import asyncio
import unittest
from datetime import datetime, date, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import patch
from fastapi import Response, HTTPException
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from jose import jwt
from openpyxl import load_workbook
from app import main as m
from app.database import Base, engine, SessionLocal
from app.durate import hhmm

async def read_xlsx(response):
    out = bytearray()
    async for chunk in response.body_iterator:
        out.extend(chunk)
    return load_workbook(BytesIO(out))

class TestDurate(unittest.TestCase):
    def setUp(self):
        self.assertEqual(str(engine.url), "sqlite:///:memory:")
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        self.db = SessionLocal()
        self.d = date(2026, 11, 1)
        self.user = m.User(nome="Test", cognome="Operaio", email="test@example.com", password_hash="test")
        self.a = m.Cantiere(nome="A", latitudine=0, longitudine=0)
        self.b = m.Cantiere(nome="B", latitudine=0, longitudine=0)
        self.db.add_all([self.user,self.a,self.b]); self.db.flush()
        self.uid = self.user.id
        # Storico 8,93 ore, due giorni di cui uno con due cantieri.
        for i in range(3):
            start = datetime.combine(self.d + timedelta(days=i), datetime.min.time()).replace(hour=8)
            self.db.add(m.PresenzaGiornaliera(operaio_id=self.uid,cantiere_id=self.a.id,data=start.date(),ingresso=start,uscita=start+timedelta(hours=10),ore_lavorate=8.93,valida=True))
        d4 = self.d + timedelta(days=3)
        start = datetime.combine(d4,datetime.min.time()).replace(hour=8)
        self.db.add_all([m.PresenzaGiornaliera(operaio_id=self.uid,cantiere_id=self.a.id,data=d4,ingresso=start,uscita=start+timedelta(hours=4,seconds=25),valida=True),
                         m.PresenzaGiornaliera(operaio_id=self.uid,cantiere_id=self.b.id,data=d4,ingresso=start+timedelta(hours=5),uscita=start+timedelta(hours=10,seconds=35),valida=True)])
        self.db.flush()
        turns = self.db.query(m.PresenzaGiornaliera).filter_by(data=d4).order_by(m.PresenzaGiornaliera.id).all()
        m.ripartisci_pausa_giornaliera(turns)
        self.db.add(m.PresenzaGiornaliera(operaio_id=self.uid,cantiere_id=self.a.id,data=self.d+timedelta(days=4),ingresso=start+timedelta(days=1),ore_lavorate=9,valida=True))
        self.db.add(m.CostoPaghe(operaio_id=self.uid,mese="2026-11",costo=25))
        self.db.add(m.GiornoPaghe(operaio_id=self.uid,data=self.d,assenza="PERMESSO",ore_assenza=1.5,pausa=60))
        self.db.commit()
        self.end = self.d+timedelta(days=5)
        self.total = 3*8.93+8+60/3600

    def tearDown(self):
        self.db.close()

    def test_format(self):
        for v, expected in [(8.93,"8:56"),(7.5,"7:30"),(0,"0:00"),(0.999,"1:00"),(132.5,"132:30"),(1/120,"0:01")]:
            self.assertEqual(hhmm(v),expected)

    def test_pausa(self):
        start=datetime(2026,11,1,8)
        turns=[SimpleNamespace(id=1,cantiere_id=1,ingresso=start,uscita=start+timedelta(hours=4,seconds=25)),SimpleNamespace(id=2,cantiere_id=2,ingresso=start,uscita=start+timedelta(hours=5,seconds=35))]
        m.ripartisci_pausa_giornaliera(turns,60)
        self.assertAlmostEqual(turns[0].ore_lavorate*3600,12625)
        self.assertAlmostEqual(turns[1].ore_lavorate*3600,16235)

    def test_registro_and_history(self):
        rows=m.registro_presenze(self.d,self.end,self.uid,None,self.db,self.user)
        self.assertEqual(rows[0]["ore"],8.93)
        self.assertEqual(rows[0]["ore_hhmm"],"8:56")
        self.assertTrue(rows[-1]["anomalia"])
        self.assertEqual(rows[-1]["ore"],0)
        self.assertAlmostEqual(sum(r["ore"] for r in rows),self.total)
        self.assertEqual(self.db.get(m.PresenzaGiornaliera,rows[0]["id"]).ore_lavorate,8.93)
        report=m.report_mensile(11,2026,self.uid,False,self.db,self.user)
        self.assertAlmostEqual(report["totale_ore"],self.total)
        self.assertEqual(report["totale_ore_hhmm"],hhmm(self.total))
        dash=m.presenze(self.d.isoformat(),self.db,self.user)
        self.assertEqual(dash[0]["ore_lavorate_hhmm"],"8:56")

    def test_mie_ore_personali(self):
        other = m.User(nome="Altro", cognome="Operaio", email="altro@example.com", password_hash="test")
        self.db.add(other); self.db.flush()
        self.db.add(m.PresenzaGiornaliera(operaio_id=other.id,cantiere_id=self.a.id,data=self.d,
            ingresso=datetime(2026,11,1,8),uscita=datetime(2026,11,1,17),ore_lavorate=8,valida=True))
        self.db.add(m.PresenzaGiornaliera(operaio_id=self.uid,cantiere_id=self.a.id,data=date(2026,10,31),
            ingresso=datetime(2026,10,31,8),uscita=datetime(2026,10,31,17),ore_lavorate=8,valida=True))
        self.db.commit()
        response = Response()
        with patch.object(m,"now_italy",return_value=datetime(2026,11,5,12)):
            report = m.mie_ore(response,"2026-11",self.db,self.user)
            self.assertEqual(response.headers["cache-control"],"private, no-store")
            self.assertEqual(len(report["giorni"]),5)
            self.assertEqual(report["giorni"][0]["ore"],8.93)
            self.assertEqual(len(report["giorni"][3]["turni"]),2)
            self.assertTrue(report["giorni"][4]["in_corso"])
            self.assertEqual(report["giorni"][4]["ore"],0)
            self.assertAlmostEqual(report["totale_ore"],self.total)
            self.assertEqual(report["giorni_lavorati"],4)
            self.assertEqual(report["giorni_anomalia"],0)
            self.assertEqual(m.mie_ore(Response(),None,self.db,self.user)["periodo"],"2026-11")
            self.assertEqual(m.mie_ore(Response(),"2026-10",self.db,self.user)["totale_ore"],8)
            for periodo in ("2026-13","2026-1","2026-12","bad"):
                with self.assertRaises(HTTPException) as exc: m.mie_ore(Response(),periodo,self.db,self.user)
                self.assertEqual(exc.exception.status_code,400)
        with patch.object(m,"now_italy",return_value=datetime(2026,12,1,12)):
            report = m.mie_ore(Response(),"2026-11",self.db,self.user)
            self.assertEqual(len(report["giorni"]),30)
            self.assertEqual(report["giorni_anomalia"],1)
            self.assertEqual(report["giorni"][4]["turni"][0]["stato"],"anomalia")
            self.assertEqual(report["giorni"][5]["turni"],[])
            empty = m.mie_ore(Response(),"2026-12",self.db,self.user)
            self.assertEqual(empty["totale_ore"],0)
            self.assertEqual(empty["giorni_lavorati"],0)

    def test_mie_ore_http_autorizzazione(self):
        other = m.User(nome="Altro", cognome="Operaio", email="altro@example.com", password_hash="test", ruolo="operaio")
        admin = m.User(nome="Admin", cognome="Test", email="admin@example.com", password_hash="test", ruolo="admin")
        self.db.add_all([other,admin]); self.db.flush()
        other_id,admin_id = other.id,admin.id
        self.db.add(m.PresenzaGiornaliera(operaio_id=other_id,cantiere_id=self.a.id,data=self.d,
            ingresso=datetime(2026,11,1,8),uscita=datetime(2026,11,1,17),ore_lavorate=8,valida=True))
        self.db.commit()
        # Stessa connessione SQLite di test in memoria, non il database reale.
        with engine.connect() as conn:
            def test_db():
                with Session(bind=conn) as session:
                    yield session
            m.app.dependency_overrides[m.get_db] = test_db
            try:
                client = TestClient(m.app)
                with patch.object(m,"now_italy",return_value=datetime(2026,12,1,12)):
                    def headers(uid):
                        return {"Authorization":"Bearer "+m.create_access_token({"sub":str(uid)})}
                    path="/operaio/mie-ore?periodo=2026-11"
                    self.assertEqual(client.get(path).status_code,401)
                    r=client.get(path+"&operaio_id="+str(other_id),headers=headers(self.uid))
                    self.assertEqual(r.status_code,200)
                    self.assertAlmostEqual(r.json()["totale_ore"],self.total)
                    self.assertEqual(r.headers["cache-control"],"private, no-store")
                    self.assertEqual(client.get(path,headers=headers(other_id)).json()["totale_ore"],8)
                    self.assertEqual(client.get(path,headers=headers(admin_id)).status_code,403)
                    stale=jwt.encode({"sub":str(other_id)},"CAMBIA_QUESTA_CHIAVE_IN_PRODUZIONE_2026",algorithm="HS256")
                    self.assertEqual(client.get(path,headers={"Authorization":"Bearer "+stale}).status_code,401)
            finally:
                m.app.dependency_overrides.clear()

    def test_excel(self):
        wb=asyncio.run(read_xlsx(m.registro_export(self.d,self.end,self.uid,None,8,self.db,self.user)))
        self.assertEqual(len(wb.sheetnames),6)
        for sheet, pos in [("Dettaglio","F2"),("Operai e cantieri","C2"),("Calendario","B2"),("Costi per cantiere","D2"),("Assenze","D2"),("Ordinarie e straordinarie","C2"),("Ordinarie e straordinarie","D2"),("Ordinarie e straordinarie","E2"),("Ordinarie e straordinarie","F2")]:
            self.assertEqual(wb[sheet][pos].number_format,"[h]:mm")
        self.assertEqual(wb["Dettaglio"]["F2"].value,timedelta(hours=8.93))
        self.assertAlmostEqual(wb["Calendario"]["H2"].value.total_seconds()/3600,self.total)
        self.assertIsNone(wb["Calendario"]["G2"].value)
        cost=wb["Costi per cantiere"]
        self.assertAlmostEqual(cost["G2"].value,3*8.93+12625/3600)
        self.assertEqual(cost["F2"].value,round(cost["G2"].value*25,2))
        self.assertEqual(wb["Assenze"]["D2"].value,timedelta(hours=1.5))
        self.assertEqual(wb["Ordinarie e straordinarie"]["E2"].value,timedelta(hours=.93))
        filtered=asyncio.run(read_xlsx(m.registro_export(self.d,self.end,self.uid,self.b.id,8,self.db,self.user)))
        self.assertEqual(filtered["Dettaglio"].max_row,2)
        self.assertEqual(filtered["Assenze"].max_row,2)
        legacy=asyncio.run(read_xlsx(m.export_presenze(self.uid,11,2026,self.db,self.user)))
        ws=legacy.active
        self.assertEqual(ws["E6"].number_format,"[h]:mm")
        self.assertEqual(ws.cell(ws.max_row,2).number_format,"[h]:mm")
        self.assertAlmostEqual(ws.cell(ws.max_row,2).value.total_seconds()/3600,self.total)

if __name__ == "__main__":
    unittest.main()
