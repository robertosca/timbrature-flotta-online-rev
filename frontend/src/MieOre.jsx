import React, { useEffect, useState } from 'react';
import { hhmm } from './durate.mjs';

export function meseItaliano(now = new Date()) {
  const parti = new Intl.DateTimeFormat('it-IT', {timeZone:'Europe/Rome', year:'numeric', month:'2-digit'}).formatToParts(now);
  return parti.find(p=>p.type==='year').value + '-' + parti.find(p=>p.type==='month').value;
}

function titoloMese(periodo) {
  return new Date(periodo+'-01T12:00:00').toLocaleDateString('it-IT', {month:'long',year:'numeric'});
}

function titoloGiorno(data) {
  return new Date(data+'T12:00:00').toLocaleDateString('it-IT', {weekday:'long',day:'numeric',month:'long'});
}

function orario(value) {
  // Il backend registra l'ora locale italiana, non convertire in altri fusi.
  return value ? value.slice(11,16) : '—';
}

export default function MieOre({ api, revisione, attiva }) {
  const [periodo, setPeriodo] = useState(meseItaliano);
  const [dati, setDati] = useState(null);
  const [loading, setLoading] = useState(false);
  const [errore, setErrore] = useState('');
  const [ricarica, setRicarica] = useState(0);
  const [soloTimbrature, setSoloTimbrature] = useState(false);
  const meseCorrente = meseItaliano();

  useEffect(() => {
    if (!attiva) return;
    let active = true;
    const controller = new AbortController();
    setLoading(true); setErrore(''); setDati(null);
    api('/operaio/mie-ore?'+new URLSearchParams({periodo}), {signal:controller.signal,cache:'no-store'})
      .then(data => { if(active) setDati(data); })
      .catch(error => { if(active) setErrore(error.message || 'Impossibile caricare le ore'); })
      .finally(() => { if(active) setLoading(false); });
    return () => {active=false;controller.abort();};
  }, [api, periodo, revisione, ricarica, attiva]);

  function sposta(delta) {
    const [y,m] = periodo.split('-').map(Number);
    const d=new Date(y,m-1+delta,1,12);
    const next=d.getFullYear()+'-'+String(d.getMonth()+1).padStart(2,'0');
    if(next>= '1900-01' && next<=meseCorrente) setPeriodo(next);
  }
  if(!attiva) return null;
  const visibili=dati && dati.periodo===periodo && !loading && !errore;
  const giorni=visibili ? [...dati.giorni].reverse().filter(g=>!soloTimbrature || g.turni.length) : [];
  return (
    <section className="mie-ore" id="mie-ore-panel" aria-label="Le mie ore">
      <div className="mie-ore-toolbar">
        <button type="button" className="secondary" aria-label="Mese precedente" onClick={()=>sposta(-1)} disabled={periodo==='1900-01'}>‹</button>
        <strong className="mie-ore-mese" aria-live="polite">{titoloMese(periodo)}</strong>
        <button type="button" className="secondary" aria-label="Mese successivo" onClick={()=>sposta(1)} disabled={periodo>=meseCorrente}>›</button>
      </div>
      <div className="mie-ore-controls">
        <label>Mese <input type="month" value={periodo} min="1900-01" max={meseCorrente} onChange={e=>{if(/^\d{4}-\d{2}$/.test(e.target.value)&&e.target.value>='1900-01'&&e.target.value<=meseCorrente)setPeriodo(e.target.value);}} /></label>
        <button type="button" className="secondary" onClick={()=>setRicarica(x=>x+1)} disabled={loading}>Aggiorna</button>
      </div>
      {loading && <p role="status">Caricamento ore…</p>}
      {errore && <p role="alert" className="alert danger">{errore}. Premi Aggiorna per riprovare.</p>}
      {visibili && <>
        <div className="mie-ore-total">
          <span>Ore nette del mese</span>
          <strong>{hhmm(dati.totale_ore)}</strong>
          <span>{dati.giorni_lavorati} {dati.giorni_lavorati===1?'giorno con turni conclusi':'giorni con turni conclusi'}</span>
        </div>
        <p className="muted mie-ore-note">Le ore sono al netto delle pause. I turni aperti o anomali non sono conteggiati finché non vengono completati o corretti.</p>
        {dati.giorni_anomalia>0 && <p className="alert danger">Giornate da verificare: {dati.giorni_anomalia}. Contatta l'amministratore.</p>}
        <label className="mie-ore-filter"><input type="checkbox" checked={soloTimbrature} onChange={e=>setSoloTimbrature(e.target.checked)} /> Solo giorni con timbrature</label>
        {giorni.length===0 && <p className="muted">Nessuna timbratura nel periodo.</p>}
        <div className="mie-ore-days">
          {giorni.map(g=><article className={'mie-ore-day'+(g.anomalia?' has-anomaly':'')} key={g.data}>
            <div className="mie-ore-day-head"><strong>{titoloGiorno(g.data)}</strong><strong>{g.turni.some(t=>t.stato==='completo')?hhmm(g.ore):'—'}</strong></div>
            {g.turni.length===0 ? <span className="muted">Nessuna timbratura</span> : <>
              {g.turni.map(t=><div className="mie-ore-turn" key={t.id}>
                <div><strong>{t.cantiere}</strong><span>{orario(t.ingresso)} – {orario(t.uscita)}</span></div>
                {t.stato==='completo' ? <b>{hhmm(t.ore)}</b> : <span className={'mie-ore-status '+(t.stato==='in_corso'?'ongoing':'warning')}>{t.stato==='in_corso'?'In corso':'Da verificare'}</span>}
              </div>)}
            </>}
          </article>)}
        </div>
      </>}
    </section>
  );
}
