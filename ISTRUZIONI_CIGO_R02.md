# CIGO Meteo — revisione R02
Base GitHub: robertosca/timbrature-flotta-online-rev, main a0c398016cc24d2fdef0bca5ffcb7ea9ebf9fbfa.
Non è una reinstallazione. Il pacchetto contiene solo la patch del modulo CIGO.

## Cosa cambia
- Tutti i cantieri attivi con coordinate valide ricevono i dati Radar-DPC SRT1, anche senza configurazione CIGO. Per quelli non abilitati alla valutazione CIGO si mostrano soltanto condizioni meteo nella fascia di lavoro, senza attribuzione automatica di ammissibilità.
- La configurazione e le pratiche R01 restano inalterate. I cantieri inattivi sono esclusi dall'acquisizione. Nessuna modifica a timbrature, paghe, auto, login, ruoli e viste operaio. Nessuna migrazione SQL.
- Il workflow ogni ora consulta il piano delle ore mancanti, limitato a 14 date locali e alla finestra mobile di 14 giorni; non scarica ore già acquisite per tutti i cantieri. Dà precedenza alle quattro ore più recenti disponibili e a otto buchi più vecchi, poi ruota sulle restanti. Fino a 40 ore per ciclo, con budget di circa 10 minuti; eventuale residuo viene ripreso nei cicli successivi. Non promette un completamento simultaneo, né il recupero dei raster non pubblicati, scaduti o contenenti NoData.
- Un singolo raster viene scaricato per tutti i cantieri mancanti di quell'ora. Il database esistente riutilizza le osservazioni valide (zero incluso); NoData resta nullo e viene riprovato. Si conserva l'archivio già salvato.
- Pulsante Recupera ultimi 14 giorni: avvia il recupero delle ore mancanti disponibili, in sequenza, senza dover scegliere ogni data. Può durare diversi minuti; lo si può lasciare all'automatismo. Dopo tre richieste consecutive non riuscite, la procedura manuale si ferma e segnala le ore non tentate.
- Copertura degli ultimi 14 giorni, ultimo dato archiviato, aggiornamento calendario e stato ogni 60 secondi mentre la pagina è aperta. Bordo tratteggiato sulle giornate non complete. Simboli separati per storico oltre finestra, giornata in corso e pioggia senza valutazione CIGO. Valore 0 e dato non presente non sono equivalenti.
- La fonte nazionale è la stessa della R01: stima radar ufficiale, non certificazione pluviometrica INPS. Restano valide le verifiche di lavorazione sospesa, documentazione territoriale e conferma manuale amministrativa.

## Installazione guidata
1. Verificare che main sia ancora il commit di base; se è cambiato, confrontare i file prima di sovrascriverli. Annotare i commit live di Render. Mantenere Auto-Deploy Off. Fare un backup aggiornato del codice e del database, conservandolo privatamente.
2. Creare un ramo GitHub da main chiamato aggiornamento-cigo-r02.
3. Estrarre lo ZIP; caricare **nella radice del nuovo ramo** le cartelle backend e frontend del pacchetto e il presente README, mantenendo i percorsi. Non cancellare nessun altro file.
4. Aggiornare anche il file esistente .github/workflows/cigo-meteo.yml sullo stesso ramo. L'upload web può ignorare la cartella nascosta .github: in tal caso aprire il file nel ramo in modalità Edit, selezionare tutto e sostituire col contenuto completo del nuovo cigo-meteo.yml. Non creare un secondo workflow con lo stesso scopo.
5. Confrontare il ramo con main: attesi sei file modificati/aggiunti (cigo.py, test_cigo.py, AdminCigo.jsx, cigo.css, workflow, istruzioni R02). Nessun file main.jsx, security.py, database.py o paghe deve essere modificato. Unire il ramo solo dopo il confronto.
6. Render: Manual Deploy > Deploy latest commit per il **backend**; attendere Live. In /docs verificare /admin/cigo/archivio/stato e /admin/cigo/archivio/piano. Non cambiare DATABASE_URL, JWT_SECRET_KEY o CIGO_SYNC_TOKEN, né eseguire SQL.
7. Deploy manuale del **frontend**; ricaricare l'app con Ctrl+F5. Nella sezione amministratore CIGO meteo controllare che tutti i cantieri attivi appaiano e che la copertura sia visibile.
8. GitHub Actions > Archivio CIGO Radar-DPC > Run workflow sul ramo main. Controllare i log (Piano, Riepilogo, ore incomplete). Eseguire il primo recupero manuale soltanto se utile per accelerare; si può altrimenti attendere i cicli programmati. Confrontare le coperture prima/dopo. Un'esecuzione verde non implica archivio completo se ci sono NoData o ore rimaste in coda.
9. Verificare dopo alcune ore che i run automatici (evento schedule) siano presenti e che la copertura aumenti. Se GitHub salta un ciclo, il successivo riprende i buchi ancora recuperabili. I servizi gratuiti possono ritardare o interrompere l'esecuzione: un periodo di indisponibilità superiore alla finestra radar non è recuperabile con questo solo provider.
10. Verificare accesso amministratore e operaio, Mie ore, report paghe, flotta, senza scrivere timbrature di prova nel DB reale.
11. In caso di problemi: rollback Render a backend e frontend precedenti e ripristino del file workflow R01 tramite revert del commit R02. Non ripristinare il database sopra quello in uso.

## Collaudo locale
- 7 test pytest su database SQLite separato e risposte radar simulate; comprendono i test R01, tutti i cantieri attivi, esclusione dei chiusi, NoData, zero valido, idempotenza, coordinate mutate, protezione admin e token, intervallo storico, conservazione presenze, pratiche e PDF/Excel. Non è stato eseguito alcun test con dati reali di dipendenti.
- Compilazione frontend Vite dell'app completa (98 moduli); main.jsx e interfaccia operaio non modificati.
- Script Python nel workflow compilato e verificato per priorità, limite batch e rotazione su 336 ore sintetiche.
- Non ancora collaudato con Render/Supabase di produzione; non sono state modificate credenziali, repository o database. Test locali con versioni librerie installate nell'ambiente; Render mantiene i requirements esistenti.
