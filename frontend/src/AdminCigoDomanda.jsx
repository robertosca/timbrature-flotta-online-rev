import React,{useState} from 'react';
const hh=n=>Math.floor(n/60)+':'+String(n%60).padStart(2,'0');
export default function AdminCigoDomanda({api,apiBase,authHeaders,rows,month}){
 const [cid,setCid]=useState(''),[selected,setSelected]=useState([]),[form,setForm]=useState({azienda:'',matricola:'',unita_produttiva:'',ripresa:'',pagamento:'Anticipo aziendale e conguaglio'}),[preview,setPreview]=useState(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
 const site=rows.find(s=>String(s.id)===cid);
 const available=site?.giorni.filter(d=>d.stato_pratica==='confermata'&&d.minuti_cigo>0)||[];
 const days=selected.filter(d=>available.some(a=>a.giorno===d));
 const request={...form,cantiere_id:Number(cid),giorni:days};
 const change=(name,value)=>{setForm(f=>({...f,[name]:value}));setPreview(null)};
 const run=async fn=>{setBusy(true);setError('');try{await fn()}catch(e){setError(e.message||String(e))}finally{setBusy(false)}};
 const eligible=days.length>0&&form.azienda.trim()&&/^\d{10}$/.test(form.matricola)&&form.unita_produttiva.trim()&&form.ripresa.trim()&&form.pagamento.trim();
 const prepare=()=>run(async()=>{setPreview(await api('/admin/cigo/domanda/anteprima',{method:'POST',body:JSON.stringify(request)}))});
 const download=()=>run(async()=>{
  const r=await fetch(apiBase+'/admin/cigo/domanda/scarica',{method:'POST',headers:{...authHeaders(),'Content-Type':'application/json'},body:JSON.stringify(request)});
  if(!r.ok){const e=await r.json().catch(()=>({}));throw Error(typeof e.detail==='string'?e.detail:'Generazione non riuscita; verificare i campi e le giornate')}
  const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download='CIGO-'+cid+'-'+month+'.zip';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
 });
 return <section className="cigo-panel">
  <h3>Predisponi domanda CIGO INPS</h3>
  <p className="cigo-muted">Solo giornate confermate, stesso cantiere e mese. L'invio e la conferma finale su OMNIA IS rimangono manuali. Nessuno stato viene modificato dall'esportazione.</p>
  <div className="cigo-fields">
   <label>Cantiere<select disabled={busy} value={cid} onChange={e=>{setCid(e.target.value);setSelected([]);setPreview(null);change('unita_produttiva','')}}><option value="">Seleziona</option>{rows.map(s=><option key={s.id} value={s.id}>{s.nome}</option>)}</select></label>
   <label>Ragione sociale<input disabled={busy} value={form.azienda} onChange={e=>change('azienda',e.target.value)} maxLength={200}/></label>
   <label>Matricola INPS (10 cifre)<input disabled={busy} inputMode="numeric" value={form.matricola} onChange={e=>change('matricola',e.target.value)} maxLength={10}/></label>
   <label>Unità produttiva INPS<input disabled={busy} value={form.unita_produttiva} onChange={e=>change('unita_produttiva',e.target.value)} maxLength={100}/></label>
   <label>Modalità pagamento<select disabled={busy} value={form.pagamento} onChange={e=>change('pagamento',e.target.value)}><option>Anticipo aziendale e conguaglio</option><option>Pagamento diretto INPS (da verificare)</option></select></label>
   <label>Ripresa prevista/effettiva e condizioni<textarea disabled={busy} rows={2} value={form.ripresa} onChange={e=>change('ripresa',e.target.value)} maxLength={1000}/></label>
  </div>
  {cid&&<><h4>Giornate confermate</h4>{!available.length?<p>Nessuna giornata confermata in questo mese.</p>:<><button disabled={busy} onClick={()=>{setSelected(available.map(a=>a.giorno));setPreview(null)}}>Seleziona tutte</button><div className="cigo-fields">{available.map(a=><label key={a.giorno}><input disabled={busy} type="checkbox" checked={days.includes(a.giorno)} onChange={e=>{setSelected(s=>e.target.checked?[...s,a.giorno]:s.filter(d=>d!==a.giorno));setPreview(null)}}/> {a.giorno.split('-').reverse().join('/')} · {hh(a.minuti_cigo)} ore</label>)}</div></>}</>}
  <button className="cigo-primary" disabled={busy||!eligible} onClick={prepare}>Verifica e prepara</button>
  {busy&&<p role="status">Elaborazione in corso…</p>}{error&&<p role="alert" className="cigo-warning">{error}</p>}
  {preview&&<div><h4>Anteprima pratica</h4><p>{preview.beneficiari} beneficiari · {hh(preview.minuti)} ore richieste · scadenza indicativa {preview.scadenza}</p>
   <div className="cigo-scroll"><table><thead><tr><th>Operaio</th><th>Codice fiscale</th><th>Ore CIGO</th></tr></thead><tbody>{preview.workers.map(w=><tr key={w.nome+w.cf}><td>{w.nome}</td><td>{w.cf||'Mancante'}</td><td>{hh(w.minuti)}</td></tr>)}</tbody></table></div>
   {preview.errors.map((e,i)=><p key={i} className="cigo-warning">{e}</p>)}
   <p className="cigo-muted">Il CSV contiene solo i codici fiscali, senza intestazione, secondo il manuale INPS v1.1. Confrontare con il tracciato attuale di OMNIA IS. Le ore sono nel prospetto Excel; la relazione PDF è una bozza da verificare e sottoscrivere.</p>
   <button className="cigo-primary" disabled={busy||!eligible||preview.errors.length>0} onClick={download}>Scarica domanda e allegati ZIP</button> <a href="https://www.inps.it/it/it/dettaglio-scheda.it.schede-servizio-strumento.schede-servizi.50599.cassa-integrazione-guadagni-ordinaria.html" target="_blank" rel="noreferrer">Apri OMNIA IS</a>
  </div>}
 </section>
}
