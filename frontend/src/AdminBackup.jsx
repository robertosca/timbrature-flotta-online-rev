import React,{useState} from 'react';
export default function AdminBackup({apiBase,authHeaders}){
 const [busy,setBusy]=useState(false),[msg,setMsg]=useState(''),[error,setError]=useState('');
 async function download(){
  setBusy(true);setMsg('');setError('');
  try{
   const r=await fetch(apiBase+'/admin/backup-gestionale',{headers:authHeaders(),cache:'no-store'});
   if(!r.ok)throw Error('Backup non riuscito (HTTP '+r.status+')');
   const url=URL.createObjectURL(await r.blob()),a=document.createElement('a');a.href=url;a.download='Backup-gestionale-'+new Date().toISOString().slice(0,10)+'.zip';a.click();setTimeout(()=>URL.revokeObjectURL(url),2000);
   setMsg('Archivio generato. Verifica il file scaricato e il manifest con i conteggi.');
  }catch(e){setError(e.message)}finally{setBusy(false)}
 }
 return <section className="panel"><h1>Backup dati gestionali</h1><p>Scarica un archivio ZIP con anagrafiche, cantieri, assegnazioni, timbrature, presenze, flotta, paghe, storico CIGO, meteo, documenti e registri. L'archivio non include password o credenziali tecniche e non è un dump ripristinabile automaticamente.</p><p>Contiene dati personali e GPS: conserva il file in una posizione protetta. Il manifest indica conteggi e tabelle mancanti.</p><button className="primary" disabled={busy} onClick={download}>{busy?'Generazione backup…':'Scarica backup ZIP'}</button>{msg&&<p role="status">{msg}</p>}{error&&<p role="alert" className="alert danger">{error}</p>}</section>
}
