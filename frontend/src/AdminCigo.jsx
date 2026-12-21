import React,{useEffect,useRef,useState} from 'react';
import './cigo.css';
import AdminCigoDomanda from './AdminCigoDomanda.jsx';
const localDay=()=>new Intl.DateTimeFormat('sv-SE',{timeZone:'Europe/Rome',year:'numeric',month:'2-digit',day:'2-digit'}).format(new Date());
const labels={meteo_pioggia:['🌦','Pioggia rilevata · CIGO non configurata'],storico:['∅','Storico non disponibile via radar recente'],in_attesa:['◷','In attesa delle prossime ore'],potenziale:['🌧','Potenziale CIGO'],residuo:['🌦','Possibile impraticabilità residua'],incompleto:['?','Dati incompleti'],valutazione:['🌧','Valutazione specifica'],pioggia:['🌦','Pioggia sotto soglia'],asciutto:['☀','Nessuna pioggia nella fascia'],disattivo:['—','Monitoraggio non attivo'],futuro:['—','Giorno futuro']};
const coverageLabels={completo:'Archivio giornaliero completo',parziale:'Archivio parziale',assente:'Dati non acquisiti',storico:'Storico non recuperabile automaticamente',in_attesa:'Giornata in corso',futuro:'Giorno futuro'};
const categories={costruzione:'Costruzioni generali (2–3 mm)',scavi:'Scavi / movimento terra (1,5 mm)',finiture:'Finiture esterne (1 mm)',restauro:'Restauro specialistico – valutazione',protetto:'Lavorazione protetta – valutazione'};
const sources={'radar-dpc':'Radar Protezione Civile (SRT1)',campania:'Centro Funzionale Campania',lazio:'Centro Funzionale Lazio','emilia-romagna':'ARPAE Emilia-Romagna','ance-campania':'ANCE Campania – bollettini',altro:'Altro ente istituzionale'};
const stages={da_verificare:'Da verificare',esclusa:'Esclusa',confermata:'Confermata internamente',presentata:'Presentata',autorizzata:'Autorizzata INPS',respinta:'Respinta'};
const mm=v=>v==null?'—':Number(v).toLocaleString('it-IT',{maximumFractionDigits:2})+' mm';
const hh=n=>Math.floor(n/60)+':'+String(n%60).padStart(2,'0');
const hm=t=>t?.slice(11,16);
const err=e=>e?.message||String(e);
const fmtDate=d=>d.split('-').reverse().join('/');
const defaults={costruzione:2,scavi:1.5,finiture:1,restauro:null,protetto:null};
const blank={stato:'da_verificare',motivazione:'',lavorazione:'',fonte:'altro',riferimento:'',operai:[],updated:null};
function Settings({site,save,close,busy}){
 const [form,setForm]=useState({...site});
 const set=(k,v)=>setForm(f=>({...f,[k]:v}));
 return <form className="cigo-panel" onSubmit={e=>{e.preventDefault();save(form)}}>
  <header><h3>Monitoraggio · {site.nome}</h3><button type="button" onClick={close}>Chiudi</button></header>
  <div className="cigo-fields">
   <label><input type="checkbox" checked={form.enabled} onChange={e=>set('enabled',e.target.checked)}/> Attiva valutazione CIGO</label>
   <label>Tipologia<select value={form.categoria} onChange={e=>setForm(f=>({...f,categoria:e.target.value,soglia_mm:defaults[e.target.value]}))}>{Object.entries(categories).map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>
   <label>Inizio fascia<input type="time" step="3600" required value={form.inizio} onChange={e=>set('inizio',e.target.value)}/></label>
   <label>Fine fascia<input type="time" step="3600" required value={form.fine} onChange={e=>set('fine',e.target.value)}/></label>
   {defaults[form.categoria]!=null&&<label>Soglia indicativa (mm)<input type="number" step=".1" min=".1" max="500" required value={form.soglia_mm??defaults[form.categoria]} onChange={e=>set('soglia_mm',e.target.value===''?null:Number(e.target.value))}/></label>}
   <label>Fonte regionale per verifica<select value={form.fonte_regionale} onChange={e=>set('fonte_regionale',e.target.value)}>{Object.entries(sources).map(([v,n])=><option key={v} value={v}>{n}</option>)}</select></label>
  </div>
  <p className="cigo-muted">Coordinate GPS esistenti: {site.lat?.toFixed(5)}, {site.lon?.toFixed(5)}. Il meteo è acquisito per tutti i cantieri attivi; questa impostazione abilita la valutazione CIGO. Radar-DPC SRT1 non è una certificazione della stazione.</p>
  <button className="cigo-primary" disabled={busy}>Salva impostazioni</button>
 </form>
}
function DurationInput({value,onChange,label,optional=false}){
 const [draft,setDraft]=useState(value==null?'':hh(value));
 const editing=useRef(false);
 useEffect(()=>{if(!editing.current)setDraft(value==null?'':hh(value))},[value]);
 const parse=s=>{if(!s.trim())return null;const m=s.trim().match(/^(\d{1,2})(?::([0-5]\d))?$/);if(!m)return undefined;const n=Number(m[1])*60+Number(m[2]||0);return n<=1440?n:undefined};
 return <input type="text" inputMode="text" aria-label={label} placeholder={optional?'Da timbrature':'0:00'} style={{width:95}} value={draft} required={!optional} pattern="(?:(?:[01]?[0-9]|2[0-3])(?::[0-5][0-9])?|24(?::00)?)" title="Ore e minuti, per esempio 6:40 oppure 6" onChange={e=>{const s=e.target.value;setDraft(s);const v=parse(s);if(v!==undefined&&(v!==null||optional))onChange(v)}} onFocus={()=>{editing.current=true}} onBlur={()=>{editing.current=false;const v=parse(draft);if(v!==undefined)setDraft(v==null?'':hh(v))}}/>
}
function Detail({data,site,day,save,close,busy,upload,downloadDoc}){
 const [form,setForm]=useState(()=>{const initial=data.pratica||{...blank,fonte:data.config.fonte_regionale};return !initial.riferimento&&data.riferimento_radar?{...initial,fonte:'radar-dpc',riferimento:data.riferimento_radar}:initial});
 const set=(key,value)=>setForm(f=>({...f,[key]:value}));
 const radar=()=>setForm(f=>({...f,fonte:'radar-dpc',riferimento:data.riferimento_radar||''}));
 const assigned=new Map(form.operai.map(w=>[w.id,w]));
 const [extraIds,setExtraIds]=useState([]);
 const [extraId,setExtraId]=useState('');
 const extraCandidates=data.operai_aggiungibili||[];
 const visibleWorkers=[...data.operai,...extraCandidates.filter(w=>extraIds.includes(w.id))];
 const availableWorkers=extraCandidates.filter(w=>!extraIds.includes(w.id));
 const punchCount=data.operai.filter(w=>w.ha_timbrato!==false).length;
 const nameKey=w=>w.nome.trim().toLocaleUpperCase('it-IT');
 const allCandidates=[...data.operai,...extraCandidates];
 const duplicateName=w=>allCandidates.filter(c=>nameKey(c)===nameKey(w)).length>1;
 const alter=(id,key,val)=>setForm(f=>{let old=f.operai.find(w=>w.id===id)||{id,minuti:0,previsti:480};return {...f,operai:[...f.operai.filter(w=>w.id!==id),{...old,[key]:val}]}});
 const met=data.meteo, status=labels[met.stato_meteo]||labels.incompleto;
 const source=data.fonti_regionali[form.fonte];
 return <section className="cigo-panel cigo-detail">
  <header><div><h3>{site.nome} · {fmtDate(day)}</h3><p className="cigo-muted">{data.fonte_radar} · <a href={data.url_radar} target="_blank" rel="noreferrer">Apri fonte nazionale</a></p></div><button onClick={close}>Chiudi</button></header>
  <div className="cigo-metrics">
   <div><small>Fascia {data.config.inizio}–{data.config.fine}</small><strong>{mm(met.mm_turno)}</strong><small>{met.ore_disponibili}/{met.ore_attese} ore rilevate</small></div>
   <div><small>Giornata</small><strong>{mm(met.mm_giorno)}</strong><small>{met.ore_giorno_disponibili}/{met.ore_giorno_attese} ore rilevate</small></div>
   <div><small>Valutazione meteo</small><strong>{status[0]} {status[1]}</strong><small>Non equivale ad autorizzazione INPS</small></div>
  </div>
  {met.precipitazioni_precedenti&&<p>🌦 Precipitazioni rilevate nei due giorni precedenti: verificare condizioni del fondo e delle superfici.</p>}
  {met.ore_giorno_disponibili<met.ore_giorno_attese&&<p className="cigo-warning">Dati parziali: le cumulate sono somme delle sole ore disponibili. Le ore mancanti non valgono zero.</p>}
  <div className="cigo-hourly" aria-label="Precipitazioni orarie">
   {data.ore.map(h=><div key={h.end_utc} title={hm(h.inizio)+'–'+hm(h.fine)+': '+mm(h.mm)+' '+(h.raster||'')}><span>{mm(h.mm)}</span><div className={'cigo-bar '+(h.mm==null?'missing':'')} style={{height:h.mm==null?8:Math.max(3,Math.min(75,h.mm*14))}}/><small>{hm(h.inizio)}</small></div>)}
  </div>
  <div className="cigo-documents"><h4>Bollettini e documenti ufficiali</h4>
    <p className="cigo-muted">Allega il documento ricevuto dall'ente; l'app conserva il file originale e l'impronta SHA-256, non ne verifica la firma digitale.</p>
    <input type="file" accept=".pdf,.p7m,.csv" disabled={busy} onChange={e=>{if(e.target.files[0]){upload(e.target.files[0]);e.target.value=''}}}/>
    {(data.documenti||[]).map(d=><p key={d.id}><button disabled={busy} onClick={()=>downloadDoc(d)}>{d.nome} ↓</button></p>)}
  </div>
  <form onSubmit={e=>{e.preventDefault();save(form)}}>
   <h4>Registrazione della sospensione</h4>
   <p className="cigo-muted">Scadenza indicativa EONE: <b>{fmtDate(data.scadenza_indicativa)}</b>. Verificare con il consulente. Le timbrature rimangono inalterate.</p>
   <div className="cigo-fields">
   <label>Stato pratica<select value={form.stato} onChange={e=>set('stato',e.target.value)}>{Object.entries(stages).map(([v,n])=><option value={v} key={v}>{n}</option>)}</select></label>
   <label>Lavorazione interrotta<input value={form.lavorazione} onChange={e=>set('lavorazione',e.target.value)} maxLength={500}/></label>
   <label>Fonte della verifica<select value={form.fonte} onChange={e=>{if(e.target.value==='radar-dpc')radar();else setForm(f=>({...f,fonte:e.target.value,riferimento:''}))}}>{Object.entries(sources).map(([v,n])=><option key={v} value={v}>{n}</option>)}</select>{source?.[1]&&<a href={source[1]} target="_blank" rel="noreferrer">Apri portale ufficiale</a>}</label>
   <label>Riferimento meteo / bollettino<textarea rows={3} value={form.fonte==='radar-dpc'?(data.riferimento_radar||'Nessun dato radar disponibile'):form.riferimento} readOnly={form.fonte==='radar-dpc'} onChange={e=>set('riferimento',e.target.value)} maxLength={1000}/><button type="button" disabled={!data.riferimento_radar} onClick={radar}>Usa automaticamente i dati radar</button></label>
   <label className="cigo-wide">Motivazione, orari di sospensione effettiva e condizioni del cantiere<textarea rows={3} value={form.motivazione} onChange={e=>set('motivazione',e.target.value)} maxLength={4000}/></label>
   </div>
   <h4>Operai che hanno timbrato nel cantiere ({punchCount})</h4>
   <p className="cigo-muted">Elenco del {fmtDate(day)}. Gli operai senza timbratura già registrati nella scheda rimangono visibili e contrassegnati.</p><p className="cigo-muted">Inserisci ore in formato H:MM (es. 6:40). Le timbrature sono un riscontro di presenza: se non coincidono con il lavoro effettivo, indica le ore realmente lavorate nell’intera giornata (anche in altri cantieri) e motivale. La verifica non modifica le timbrature né le paghe: riconciliare il prospetto prima dell’invio.</p>
   <div className="cigo-scroll"><table><thead><tr><th>Operaio</th><th>Timbrature cantiere</th><th>Timbrature giornata</th><th>CIGO altri cantieri</th><th>Turno previsto (h:mm)</th><th>Ore effettive verificate (h:mm)</th><th>Motivo verifica</th><th>CIGO (h:mm)</th></tr></thead><tbody>
   {visibleWorkers.map(w=>{const a=assigned.get(w.id);return <tr key={w.id}><td>{w.nome}{duplicateName(w)&&<small> · ID {w.id}</small>}{w.ha_timbrato===false&&<small className="cigo-warning"> · Senza timbratura (verificare)</small>}{w.presenza_incompleta&&<small className="cigo-warning"> · Presenza incompleta</small>}</td><td>{hh(Math.round(w.ore_cantiere*60))}</td><td>{hh(Math.round(w.ore_giornata*60))}</td><td>{hh(w.minuti_altre_cigo)}</td><td><DurationInput label={'Turno previsto '+w.nome} value={a?.previsti??480} onChange={v=>alter(w.id,'previsti',v)}/></td><td><DurationInput optional label={'Ore effettive '+w.nome} value={a?.minuti_effettivi??null} onChange={v=>alter(w.id,'minuti_effettivi',v)}/></td><td><input aria-label={'Motivo verifica '+w.nome} value={a?.nota_effettivi||''} onChange={e=>alter(w.id,'nota_effettivi',e.target.value)} maxLength={1000} placeholder="Motivo verificato" style={{minWidth:140}}/></td><td><DurationInput label={'Ore CIGO '+w.nome} value={a?.minuti??0} onChange={v=>alter(w.id,'minuti',v)}/></td></tr>})}
   {!visibleWorkers.length&&<tr><td colSpan="8">Nessuna timbratura registrata in questo cantiere per la data selezionata.</td></tr>}
   </tbody></table></div>
   {availableWorkers.length>0&&<details style={{marginTop:12}}>
     <summary>Aggiungi operaio senza timbratura (solo se necessario)</summary>
     <p className="cigo-muted">Utilizzare per una sospensione verificata prima dell'ingresso o altre situazioni documentate; non assegnare ore automaticamente.</p>
     <div style={{display:'flex',gap:8,flexWrap:'wrap'}}>
       <select aria-label="Operaio senza timbratura" value={extraId} onChange={e=>setExtraId(e.target.value)}>
         <option value="">Seleziona operaio assegnato</option>
         {availableWorkers.map(w=><option key={w.id} value={w.id}>{w.nome} · ID {w.id}</option>)}
       </select>
       <button type="button" disabled={busy||!extraId} onClick={()=>{setExtraIds(ids=>[...ids,Number(extraId)]);setExtraId('')}}>Aggiungi</button>
     </div>
   </details>}
   <p>Totale CIGO registrato: <strong>{hh(form.operai.reduce((n,w)=>n+w.minuti,0))}</strong></p>
   <button className="cigo-primary" disabled={busy||day>localDay()}>Salva scheda CIGO</button>
  </form>
 </section>
}
export default function AdminCigo({api,apiBase,authHeaders}){
 const [archive,setArchive]=useState(null);
 const [month,setMonth]=useState(localDay().slice(0,7)),[syncDay,setSyncDay]=useState(localDay()),[sites,setSites]=useState([]),[rows,setRows]=useState([]),[filter,setFilter]=useState(''),[statusFilter,setStatusFilter]=useState(false),[setting,setSetting]=useState(null),[selected,setSelected]=useState(null),[detail,setDetail]=useState(null),[busy,setBusy]=useState(false),[message,setMessage]=useState(''),[error,setError]=useState('');
 const refreshArchive=()=>api('/admin/cigo/archivio/stato').then(setArchive).catch(()=>setArchive(null));
 const reload=async()=>{const [s,r]=await Promise.all([api('/admin/cigo/cantieri'),api('/admin/cigo/calendario?mese='+month)]);setSites(s);setRows(r);await refreshArchive()};
 useEffect(()=>{refreshArchive();const timer=setInterval(refreshArchive,60000);return()=>clearInterval(timer)},[]);
 useEffect(()=>{let active=true,inFlight=false;setError('');setRows([]);const load=async(initial=false)=>{if(inFlight)return;inFlight=true;try{const [s,r]=await Promise.all([api('/admin/cigo/cantieri'),api('/admin/cigo/calendario?mese='+month)]);if(active){setSites(s);setRows(r)}}catch(e){if(active&&initial)setError(err(e))}finally{inFlight=false}};load(true);const timer=setInterval(()=>load(),60000);return()=>{active=false;clearInterval(timer)}},[month]);
 const run=async fn=>{setBusy(true);setError('');setMessage('');try{await fn()}catch(e){setError(err(e))}finally{setBusy(false)}};
 const sync=(whole=false)=>run(async()=>{
  const hours=whole?(await api('/admin/cigo/archivio/piano')).ore:await api('/admin/cigo/ore-da-sincronizzare?giorno='+syncDay);
  if(!hours.length){setMessage(whole?'Archivio disponibile già completo per i cantieri attivi.':'Nessuna ora completata disponibile');await reload();return}
  let saved=0,missing=0,failed=0,cached=0,consecutive=0,attempted=0;
  for(let i=0;i<hours.length;i++){setMessage('Acquisizione ora '+(i+1)+' di '+hours.length+'…');attempted++;try{let r=await api('/admin/cigo/sincronizza',{method:'POST',body:JSON.stringify({end_utc:hours[i]})});saved+=r.salvati;missing+=r.mancanti;cached+=r['già_archiviati'];consecutive=0}catch(e){failed++;if(++consecutive===3)break}}
  if(!whole&&syncDay.slice(0,7)!==month)setMonth(syncDay.slice(0,7));else await reload();await refreshArchive();
  setDetail(null);setSelected(null);setMessage('Acquisizione: '+saved+' nuovi, '+cached+' già archiviati, '+missing+' NoData, '+failed+' richieste non riuscite, '+(hours.length-attempted)+' ore non tentate. I buchi saranno ripresi automaticamente.');
 });
 const open=(site,day)=>run(async()=>{const d=await api('/admin/cigo/giornata/'+site.id+'/'+day);setSetting(null);setSelected({site,day});setDetail(d)});
 const download=()=>run(async()=>{const r=await fetch(apiBase+'/admin/cigo/export?mese='+month,{headers:authHeaders()});if(!r.ok)throw Error('Export non disponibile');const u=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=u;a.download='CIGO-'+month+'.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)});
 const visible=rows.filter(s=>!filter||String(s.id)===filter);
 const cells=visible.flatMap(s=>s.giorni);
 const events=cells.filter(c=>['potenziale','residuo','valutazione'].includes(c.stato_meteo)).length;
 const count=cells.reduce((n,c)=>n+c.minuti_cigo,0);
 return <div className="cigo-admin">
 <div className="cigo-title"><div><h1>CIGO · Eventi meteorologici</h1><p>Monitoraggio cantieri, sospensioni e pratiche di cassa integrazione</p></div><button onClick={download} disabled={busy}>Esporta Excel</button></div>
 <div className="cigo-metrics"><div><small>Cantieri attivi (meteo)</small><strong>{sites.filter(s=>s.attivo).length}</strong><small>{sites.filter(s=>s.enabled&&s.attivo).length} con valutazione CIGO</small></div><div><small>Eventi da valutare nel periodo</small><strong>{events}</strong></div><div><small>Ore CIGO confermate / presentate / autorizzate</small><strong>{hh(count)}</strong></div></div>
 <section className="cigo-panel">
  <div className="cigo-toolbar"><label>Mese<input disabled={busy} type="month" value={month} onChange={e=>{if(e.target.value){setMonth(e.target.value);setDetail(null);setSelected(null)}}}/></label><label>Cantiere<select value={filter} onChange={e=>setFilter(e.target.value)}><option value="">Tutti</option>{sites.map(s=><option value={s.id} key={s.id}>{s.nome}</option>)}</select></label><label><input type="checkbox" checked={statusFilter} onChange={e=>setStatusFilter(e.target.checked)}/> Solo cantieri con eventi</label></div>
  <div className="cigo-toolbar"><label>Data da acquisire<input type="date" disabled={busy} max={localDay()} value={syncDay} onChange={e=>setSyncDay(e.target.value)}/></label><button className="cigo-primary" onClick={()=>sync(false)} disabled={busy||!sites.some(s=>s.attivo)}>Acquisisci giornata</button><button className="cigo-primary" onClick={()=>sync(true)} disabled={busy||!sites.some(s=>s.attivo)}>Recupera ultimi 14 giorni</button><a href="https://radar.protezionecivile.it/" target="_blank" rel="noreferrer">Radar-DPC (CC-BY-SA)</a></div>
  <p className="cigo-muted">Archivio automatico per tutti i cantieri attivi, indipendentemente dalla configurazione CIGO. Recupero progressivo delle ore mancanti fino a 14 giorni; i dati già acquisiti restano archiviati. Il simbolo CIGO è una valutazione preliminare.</p>
  {archive&&<div className="cigo-archive"><strong>Copertura archivio recente: {archive.valori_validi}/{archive.valori_attesi} valori</strong><progress max={archive.valori_attesi||1} value={archive.valori_validi}/><span>{archive.ore_mancanti} ore da completare (comprese eventuali ore in attesa di pubblicazione)</span><span>Ultimo dato archiviato: {archive.ultimo_dato?new Date(archive.ultimo_dato).toLocaleString('it-IT',{timeZone:'Europe/Rome'}):'nessuno'}</span>{archive.cantieri_attivi!==archive.cantieri_geolocalizzati&&<span className="cigo-warning">{archive.cantieri_attivi-archive.cantieri_geolocalizzati} cantieri con coordinate non valide</span>}</div>}
  {message&&<div role="status" className="cigo-message">{message}</div>}{error&&<div role="alert" className="cigo-warning">{error}</div>}
  <div className="cigo-scroll"><table className="cigo-calendar"><thead><tr><th>Cantiere</th>{rows[0]?.giorni.map(c=><th key={c.giorno}>{Number(c.giorno.slice(-2))}</th>)}</tr></thead><tbody>
  {visible.filter(s=>!statusFilter||s.giorni.some(c=>['potenziale','residuo','valutazione'].includes(c.stato_meteo)||c.stato_pratica)).map(s=><tr key={s.id}><th>{s.nome}<button disabled={busy} className="cigo-gear" title="Configura" onClick={()=>{setSetting(sites.find(x=>x.id===s.id));setDetail(null)}}>⚙</button></th>{s.giorni.map(c=>{const item=labels[c.stato_meteo]||labels.incompleto;return <td key={c.giorno}><button disabled={busy||c.stato_meteo==='futuro'} className={'cigo-cell '+c.stato_meteo+(c.archivio&&c.archivio!=='completo'&&c.archivio!=='futuro'?' cigo-partial':'')} title={item[1]+' · '+mm(c.mm_turno)+' · '+c.ore_disponibili+'/'+c.ore_attese+' ore fascia · '+(coverageLabels[c.archivio]||'')+' '+c.ore_giorno_disponibili+'/'+c.ore_giorno_attese+' ore giornata'+(c.stato_pratica?' · '+stages[c.stato_pratica]:'')} onClick={()=>open(s,c.giorno)}><span>{item[0]}</span><small>{c.mm_turno==null?'':Number(c.mm_turno.toFixed(1))}</small>{c.stato_pratica&&<b className="cigo-dot" aria-label={stages[c.stato_pratica]}>●</b>}</button></td>})}</tr>)}
  </tbody></table></div>
  <div className="cigo-legend">{Object.entries(labels).filter(([k])=>k!=='futuro').map(([k,[i,l]])=><span key={k}>{i} {l}</span>)}<span>◩ Bordo tratteggiato: archivio non completo</span><span>● Scheda amministrativa</span></div>
 </section>
 <AdminCigoDomanda key={month} api={api} apiBase={apiBase} authHeaders={authHeaders} rows={rows} month={month}/>
 {setting&&<Settings key={setting.id} site={setting} busy={busy} close={()=>setSetting(null)} save={form=>run(async()=>{await api('/admin/cigo/cantieri/'+setting.id,{method:'PUT',body:JSON.stringify(form)});setSetting(null);await reload();setMessage('Configurazione salvata')})}/>}
 {detail&&selected&&<Detail key={selected.site.id+selected.day+(detail.pratica?.updated||'')} data={detail} site={selected.site} day={selected.day} upload={file=>run(async()=>{let body=new FormData();body.append('file',file);let r=await fetch(apiBase+'/admin/cigo/documenti/'+selected.site.id+'/'+selected.day,{method:'POST',headers:authHeaders(),body});if(!r.ok)throw Error((await r.json()).detail||'Caricamento non riuscito');setDetail(await api('/admin/cigo/giornata/'+selected.site.id+'/'+selected.day));setMessage('Documento archiviato')})} downloadDoc={doc=>run(async()=>{let r=await fetch(apiBase+'/admin/cigo/documenti/'+doc.id,{headers:authHeaders()});if(!r.ok)throw Error('Documento non disponibile');let u=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=u;a.download=doc.nome;a.click();setTimeout(()=>URL.revokeObjectURL(u),1000)})} busy={busy} close={()=>{setDetail(null);setSelected(null)}} save={form=>run(async()=>{await api('/admin/cigo/giornata/'+selected.site.id+'/'+selected.day,{method:'PUT',body:JSON.stringify(form)});setDetail(await api('/admin/cigo/giornata/'+selected.site.id+'/'+selected.day));await reload();setMessage('Scheda salvata')})}/>}
 </div>
}

