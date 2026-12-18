"""Test UI locale con API simulate. Avviare Vite con VITE_API_URL=http://127.0.0.1:18888 sulla porta 15173."""
from datetime import datetime
from zoneinfo import ZoneInfo
from urllib.parse import urlparse, parse_qs
from playwright.sync_api import sync_playwright, expect
import os

mese = datetime.now(ZoneInfo("Europe/Rome")).strftime("%Y-%m")
calls = []

def mock(route):
    if route.request.method == "OPTIONS":
        route.fulfill(status=204, headers={"Access-Control-Allow-Origin":"*", "Access-Control-Allow-Methods":"GET, OPTIONS", "Access-Control-Allow-Headers":"content-type, authorization"})
        return
    parsed = urlparse(route.request.url)
    if parsed.path == "/me":
        payload = {"id": 7, "nome": "Operaio", "cognome": "Test", "ruolo": "operaio"}
    elif parsed.path == "/operaio/cantieri":
        payload = [{"id":1,"nome":"Cantiere A","raggio_metri":200}]
    elif parsed.path == "/operaio/active-vehicle-trip":
        payload = None
    elif parsed.path == "/operaio/mie-ore":
        period = parse_qs(parsed.query)["periodo"][0]
        calls.append(period)
        if period != mese:
            payload = {"periodo":period,"totale_ore":0,"giorni_lavorati":0,"giorni_anomalia":0,"giorni":[{"data":period+"-01","turni":[],"ore":0}]}
        else:
            payload = {"periodo":period,"totale_ore":8.93,"giorni_lavorati":1,"giorni_anomalia":0,"giorni":[
                {"data":period+"-01","ore":8.93,"turni":[
                    {"id":1,"cantiere":"Cantiere A","ingresso":period+"-01T08:00:00","uscita":period+"-01T12:00:00","ore":3.5,"stato":"completo"},
                    {"id":2,"cantiere":"Cantiere B","ingresso":period+"-01T13:00:00","uscita":period+"-01T18:56:00","ore":5.43,"stato":"completo"}]},
                {"data":period+"-02","ore":0,"turni":[{"id":3,"cantiere":"Cantiere A","ingresso":period+"-02T08:00:00","uscita":None,"ore":0,"stato":"in_corso"}]},
                {"data":period+"-03","ore":0,"turni":[]}]}
    else: raise AssertionError("Unexpected API: "+parsed.path)
    route.fulfill(json=payload,headers={"Access-Control-Allow-Origin":"*"})

with sync_playwright() as pw:
    browser = pw.chromium.launch(executable_path=os.getenv("CHROMIUM_PATH","/usr/bin/chromium"),args=["--no-sandbox"])
    for width in (360, 768):
        context = browser.new_context(viewport={"width":width,"height":800},locale="it-IT",timezone_id="Europe/Rome",service_workers="block")
        page = context.new_page()
        page.route("http://127.0.0.1:18888/**",mock)
        page.goto("http://127.0.0.1:15173/")
        expect(page.get_by_role("button",name="Le mie ore")).to_be_visible()
        expect(page.get_by_role("button",name="ENTRA")).to_be_visible()
        page.get_by_role("button",name="Le mie ore").click()
        expect(page.locator(".mie-ore-total strong")).to_have_text("8:56")
        expect(page.get_by_text("Cantiere B",exact=True)).to_be_visible()
        expect(page.get_by_text("In corso",exact=True)).to_be_visible()
        expect(page.get_by_text("Nessuna timbratura",exact=True)).to_be_visible()
        page.get_by_label("Solo giorni con timbrature").check()
        expect(page.get_by_text("Nessuna timbratura",exact=True)).to_have_count(0)
        page.get_by_label("Solo giorni con timbrature").uncheck()
        assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
        assert page.locator(".mie-ore").evaluate("(e) => e.scrollWidth <= e.clientWidth")
        page.get_by_role("button",name="Mese precedente").click()
        expect(page.locator(".mie-ore-total strong")).to_have_text("0:00")
        page.get_by_role("button",name="Mese successivo").click()
        expect(page.locator(".mie-ore-total strong")).to_have_text("8:56")
        before=len(calls)
        page.get_by_role("button",name="Aggiorna").click()
        expect(page.locator(".mie-ore-total strong")).to_have_text("8:56")
        assert len(calls)>before
        if width==360: page.screenshot(path="/tmp/mie-ore-mobile.png",full_page=True)
        page.get_by_role("button",name="Le mie ore").click()
        expect(page.locator("#mie-ore-panel")).to_have_count(0)
        context.close()
    browser.close()
print("Collaudo UI riuscito a 360 e 768 px.")
