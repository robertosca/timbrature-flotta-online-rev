# Aggiornamento CIGO meteo – R01 (18/12/2026)

## Contenuto
Patch della versione GitHub robertosca/timbrature-flotta-online-rev, ramo main letto il 18/12/2026. Non è un'installazione da zero. Sostituire soltanto i file contenuti nel pacchetto, mantenendo tutte le altre cartelle e configurazioni esistenti. L'interfaccia operaio non è modificata. Il nuovo menu CIGO è nel componente Admin. Le API /admin/cigo richiedono un JWT con ruolo admin; la sola API interna di acquisizione usa una chiave indipendente, disabilitata per impostazione predefinita.

## Pubblicazione sicura (non ancora eseguita)
1. Render: verificare Auto-Deploy Off sia backend sia frontend. Annotare i commit live di entrambi. Fare un backup aggiornato Supabase (pg_dump, verificare il file con pg_restore --list) e un backup del codice (GitHub Download ZIP).
2. Creare il ramo **aggiornamento-cigo-meteo** a partire da main. Nella radice del nuovo ramo caricare i file del pacchetto rispettando i percorsi backend e frontend. Non caricare la cartella esterna dello ZIP. Non rimuovere file preesistenti. Se main è cambiato dal 18/12, integrare invece le modifiche con un confronto.
3. Il file migrazione_cigo.sql va eseguito una sola volta nel SQL Editor del progetto Supabase corretto (prima su un DB di test). Crea esclusivamente cinque nuove tabelle CIGO, con RLS e revoca accessi ai ruoli API anon e authenticated. Non modifica le tabelle esistenti. Il backend deve usare il ruolo PostgreSQL di servizio già configurato; non cambiare DATABASE_URL. La migrazione è idempotente per lo schema R01.
4. Collaudare su un database separato, non effettuare timbrature reali di prova sul DB di produzione. Unire il ramo a main dopo aver verificato il diff, poi deploy manuale del backend su Render. Controllare che sia Live, /docs esponga /admin/cigo/cantieri e il login funzioni. Render installa rasterio dalla normale requirements.txt.
5. Deploy manuale del frontend. Aprire https://timbrature-flotta-frontend-rev.onrender.com, ricaricare con Ctrl+F5, accedere come amministratore. Il nuovo menu CIGO meteo si trova nella barra laterale.
6. Configurare il singolo cantiere con ⚙, fascia oraria a ore intere, tipologia lavorazione e fonte territoriale. Selezionare data recente e premere Acquisisci da Protezione Civile. L'acquisizione riguarda tutti i cantieri attivi configurati, non solo il filtro visivo. Attendere la fine; i dati già archiviati sono riutilizzati. Se un'ora è incompleta, ripetere l'acquisizione. Se sono passati oltre 14 giorni utilizzare bollettino storico dell'ente e archiviazione manuale.
7. Aprire una giornata, controllare i dati, allegare eventuale bollettino originale (PDF/P7M/CSV, max 5 MB), indicare lavorazione, sospensione effettiva, fonte, riferimento e minuti per operaio. Verificare che non vi siano sovrapposizioni di ore; la conferma controlla il totale delle ore di presenza registrate più CIGO di altri cantieri, non sostituisce la verifica delle fasce di lavoro. Nessuna registrazione automatica in paghe o modifica degli orari. Export Excel include pratiche, totali per operaio, schede relazione, documenti e osservazioni orarie.
8. Test regressione: accesso operaio, Mie ore, GPS ingresso/uscita, report paghe e flotta. Verificare da account operaio che /admin/cigo/cantieri dia HTTP 403. Non creare dati fittizi in produzione.

## Archivio automatico facoltativo (consigliato)
Il piano Render gratuito può sospendere il backend; non si affidano i download a un thread interno. Il file .github/workflows/cigo-meteo.yml predispone un job GitHub Actions ogni ora al minuto 23, che riprova le ultime quattro ore concluse. Sul ramo main il workflow deve essere effettivamente presente (se l'upload web ignora la cartella nascosta .github, creare il file separatamente in GitHub). Il workflow senza secret si arresta senza scrivere. Per abilitarlo:
- Generare sul proprio PC una chiave casuale: in PowerShell `python -c "import secrets; print(secrets.token_urlsafe(48))" | Set-Clipboard`.
- Render backend > Environment: aggiungere CIGO_SYNC_TOKEN, incollare la chiave e salvare. Non sostituire JWT_SECRET_KEY o DATABASE_URL.
- GitHub repository > Settings > Secrets and variables > Actions > New repository secret: nome CIGO_SYNC_TOKEN, stesso valore della chiave. Non incollare in chat o nel codice.
- Dopo il deploy, GitHub Actions > Archivio CIGO Radar-DPC > Run workflow, controllare i log. Il workflow riattiva il servizio e può consumare le ore gratuite di Render; verificare il piano. I job schedulati possono subire ritardi o essere disattivati da GitHub; non è garanzia di continuità. In caso di interruzione usare la sincronizzazione manuale entro la finestra del provider.

## Fonti e limiti
- Radar-DPC SRT1: https://dpc-radar.readthedocs.io/it/radar_v2/api.html — download del GeoTIFF grezzo e campionamento georeferenziato, prodotto ufficiale **stimato** a scala ~1 km, non pluviometro puntuale né bollettino validato. Fonte e licenza Radar-DPC CC-BY-SA; dati derivati attribuiti con la stessa licenza. Si archiviano valori, coordinate, timestamp e SHA-256 del raster, non il raster integrale. I valori NoData (es. -9999) sono mancanti, non zero.
- La somma riguarda ore intere consecutive con intervalli non sovrapposti, secondo Europe/Rome (anche cambio ora legale); una giornata con ore mancanti non è classificata asciutta. Soglie solo indicative, restauro e attività protette valutazione specifica; antecedenti di due giorni segnalati separatamente, mai sommati al turno per ottenere una soglia.
- Campania: https://centrofunzionale.regione.campania.it/dati
- Lazio: https://www.regione.lazio.it/protezione-civile/centro-funzionale-regionale/rete-idrometeorologica
- Emilia-Romagna: https://dati.arpae.it/
- ANCE Campania: https://www.ancecampania.it/dati-pluviometrici/
  I portali territoriali sono link diretti e fonti documentali per la verifica, non connettori automatici alle singole stazioni. Il file allegato è conservato senza verifica della firma digitale. Non esiste qui una certificazione automatica INPS.
- Circolare INPS 139/2016 (soglie); messaggio 1856/2017 (bollettini); messaggio 2276/2017 (intranet); https://www.inps.it/it/it/dettaglio-scheda.it.schede-servizio-strumento.schede-servizi.50599.cassa-integrazione-guadagni-ordinaria.html. Scadenza indicativa per EONE: ultimo giorno del mese successivo all'evento; per eventi plurimi verificare decorrenza con consulente. Le schede Excel sono bozze di lavoro, non invio a OMNIA IS né documenti ufficiali.

## Test svolti
- API e GeoTIFF Radar-DPC reali, punto pubblico Roma (Colosseo), raster SRT1/18-12-2026-21-00.tif, 0 mm (solo test di connettività, non dati di un cantiere).
- Test automatici SQLite: ora legale, dati mancanti, rilevazione soglia, autorizzazioni, salvataggi idempotenti, conflitto due cantieri, conservazione presenze, documento PDF, esportazione Excel e formato ore, campionamento raster sintetico. 4 test passati.
- Backend main importato localmente, 61 route; compilazione React/Vite completata.
- NON testato su Supabase PostgreSQL reale, account reali o browser mobile in produzione. Nessuna migrazione o deploy effettuati.
- Esecuzione locale (ambiente test): nella cartella backend, python -m pip install -r requirements.txt pytest httpx; python -m pytest -q tests/test_cigo.py. Non usare DATABASE_URL di produzione. Frontend: npm install; npm run build.
- Ripristino: rollback Render a entrambi i commit precedenti, lasciando intatte le nuove tabelle; non ripristinare il backup sopra un DB in uso senza valutare la perdita delle timbrature successive.
