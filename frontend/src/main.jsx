import React, { useEffect, useRef, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { MapContainer, TileLayer, Marker, Circle, Popup, useMapEvents, useMap, Polyline } from 'react-leaflet';
import 'leaflet/dist/leaflet.css';
import './style.css';
import MieOre from './MieOre.jsx';
import AdminCigo from './AdminCigo.jsx';
import AdminBackup from './AdminBackup.jsx';
import { hhmm, sommaOre } from './durate.mjs';
import L from 'leaflet';
delete L.Icon.Default.prototype._getIconUrl;

L.Icon.Default.mergeOptions({
  iconRetinaUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon-2x.png',
  iconUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-icon.png',
  shadowUrl: 'https://unpkg.com/leaflet@1.9.4/dist/images/marker-shadow.png',
});

const API = import.meta.env.VITE_API_URL || 'https://timbrature-flotta-online-rev.onrender.com';

const menu = [
  ['dash', '🏠', 'Dashboard'],
  ['cantieri', '📍', 'Cantieri'],
  ['operai', '👷', 'Operai'],
  ['flotta', '🚗', 'Autovetture'],
  ['report', '📊', 'Report paghe'],
  ['cigo', '🌧️', 'CIGO meteo'],
  ['backup', '💾', 'Backup'],
];

function authHeaders() {
  const token = localStorage.getItem('token');
  return token ? { Authorization: `Bearer ${token}` } : {};
}

async function api(path, opts = {}) {
  const response = await fetch(API + path, {
    ...opts,
    headers: {
      'Content-Type': 'application/json',
      ...authHeaders(),
      ...(opts.headers || {}),
    },
  });

  if (!response.ok) {
    let msg = '';
    try {
      msg = (await response.json()).detail;
    } catch {
      msg = await response.text();
    }
    throw new Error(msg || 'Errore richiesta');
  }

  return response.json();
}

function fmtDateTime(value) {
  return value
    ? new Date(value).toLocaleString('it-IT', { dateStyle: 'short', timeStyle: 'short' })
    : '—';
}

function fmtDate(value) {
  if (!value) return '—';
  const d = new Date(value);
  return Number.isNaN(d.getTime()) ? value : d.toLocaleDateString('it-IT');
}

function Badge({ children, tone = 'neutral' }) {
  return <span className={`badge ${tone}`}>{children}</span>;
}

function EmptyState({ icon = 'ℹ️', title, text }) {
  return (
    <div className="empty">
      <div>{icon}</div>
      <h3>{title}</h3>
      <p>{text}</p>
    </div>
  );
}

function Toast({ message, type = 'info', onClose }) {
  if (!message) return null;
  return (
    <div className={`toast ${type}`} onClick={onClose}>
      {message}
    </div>
  );
}

function MappaTragitto({ points }) {
  const positions = (points || [])
    .filter((p) => p.latitudine && p.longitudine)
    .map((p) => [Number(p.latitudine), Number(p.longitudine)]);

  if (positions.length < 1) return null;

  return (
    <div className="route-map-box">
      <MapContainer
        center={positions[0]}
        zoom={15}
        style={{ height: 320, width: '100%', borderRadius: 18 }}
      >
        <TileLayer
          attribution="&copy; OpenStreetMap contributors"
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        {positions.length > 1 && <Polyline positions={positions} />}

        <Marker position={positions[0]}>
          <Popup>Partenza</Popup>
        </Marker>

        {positions.length > 1 && (
          <Marker position={positions[positions.length - 1]}>
            <Popup>Arrivo / ultimo punto</Popup>
          </Marker>
        )}
      </MapContainer>
    </div>
  );
}

function Login({ setSession }) {
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [err, setErr] = useState('');
  const [loading, setLoading] = useState(false);

  async function submit(e) {
    e.preventDefault();
    setErr('');
    setLoading(true);

    try {
      const data = await api('/auth/login', {
        method: 'POST',
        body: JSON.stringify({ email, password }),
      });

      localStorage.setItem('token', data.access_token);
      setSession(data.user);
    } catch {
      setErr('Credenziali non valide o backend non raggiungibile.');
    }

    setLoading(false);
  }

  return (
    <div className="login-screen">
      <section className="login-hero">
        <div className="logo-mark">TC</div>
        <h1>Timbrature Cantiere Pro</h1>
        <p>Gestione presenze geolocalizzate, autovetture aziendali, QR code, tragitti e anomalie.</p>
        <div className="hero-points">
          <span>📍 GPS</span>
          <span>🚗 Flotta</span>
          <span>🧾 Report</span>
        </div>
      </section>

      <form onSubmit={submit} className="login-card">
        <h2>Accesso</h2>

        <label>Email</label>
        <input value={email} onChange={(e) => setEmail(e.target.value)} placeholder="Email" />

        <label>Password</label>
        <input
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="Password"
        />

        <button className="primary big" disabled={loading}>
          {loading ? 'Accesso...' : 'Accedi'}
        </button>

        {err && <div className="alert danger-soft">{err}</div>}

        
      </form>
    </div>
  );
}

function getGps() {
  return new Promise((resolve, reject) => {
    if (!navigator.geolocation) reject(new Error('GPS non supportato'));

    navigator.geolocation.getCurrentPosition(
      (p) => resolve(p.coords),
      reject,
      { enableHighAccuracy: true, timeout: 12000, maximumAge: 0 }
    );
  });
}

function parseVehicleId(text) {
  if (!text) return null;
  const raw = String(text).trim();
  const match = raw.match(/\/vehicle\/(\d+)/) || raw.match(/vehicle[:=](\d+)/) || raw.match(/^(\d+)$/);
  return match ? Number(match[1]) : null;
}

function QrScannerModal({ onClose, onVehicle }) {
  const [manual, setManual] = useState('');
  const [err, setErr] = useState('');
  const scannerRef = useRef(null);

  useEffect(() => {
    let mounted = true;

    import('html5-qrcode')
      .then(({ Html5Qrcode }) => {
        if (!mounted) return;

        const scanner = new Html5Qrcode('qr-reader');
        scannerRef.current = scanner;

        scanner
          .start(
            { facingMode: 'environment' },
            { fps: 10, qrbox: { width: 260, height: 260 } },
            (decoded) => {
              const id = parseVehicleId(decoded);
              if (id) {
                scanner.stop().catch(() => {});
                onVehicle(id);
              } else {
                setErr('QR non riconosciuto.');
              }
            }
          )
          .catch(() => setErr('Fotocamera non disponibile. Puoi incollare il codice/URL QR manualmente.'));
      })
      .catch(() => setErr('Lettore QR non installato. Usa inserimento manuale.'));

    return () => {
      mounted = false;
      if (scannerRef.current) scannerRef.current.stop().catch(() => {});
    };
  }, [onVehicle]);

  function submitManual() {
    const id = parseVehicleId(manual);
    if (id) onVehicle(id);
    else setErr('Inserisci ID auto o URL /vehicle/ID');
  }

  return (
    <div className="modal-backdrop">
      <div className="modal-card">
        <div className="modal-head">
          <h2>Scansiona QR autovettura</h2>
          <button className="ghost" onClick={onClose}>Chiudi</button>
        </div>

        <div id="qr-reader" className="qr-reader"></div>

        {err && <div className="alert danger">{err}</div>}

        <div className="manual-qr">
          <input
            value={manual}
            onChange={(e) => setManual(e.target.value)}
            placeholder="Incolla URL QR o ID auto"
          />
          <button className="primary" onClick={submitManual}>Usa codice</button>
        </div>
      </div>
    </div>
  );
}

function Operaio({ user }) {
  const [cantieri, setCantieri] = useState([]);
  const [cantiereId, setCantiereId] = useState('');
  const [msg, setMsg] = useState('');
  const [tone, setTone] = useState('info');
  const [dist, setDist] = useState(null);
  const [loading, setLoading] = useState(false);
  const [scannerOpen, setScannerOpen] = useState(false);
  const [vehicleTrip, setVehicleTrip] = useState(null);
  const [vehicleMsg, setVehicleMsg] = useState('');
  const [mieOreAperte, setMieOreAperte] = useState(false);
  const [revisioneOre, setRevisioneOre] = useState(0);
  const watchRef = useRef(null);

  const selected = cantieri.find((c) => String(c.id) === String(cantiereId));

  useEffect(() => {
    api('/operaio/cantieri')
      .then((data) => {
        setCantieri(data);
        if (data.length === 1) setCantiereId(String(data[0].id));
      })
      .catch(() => {
        setTone('danger');
        setMsg('Nessun cantiere assegnato o sessione scaduta.');
      });

    api('/operaio/active-vehicle-trip').then(setVehicleTrip).catch(() => {});
  }, []);

  async function timbra(tipo) {
    setLoading(true);
    setTone('info');
    setMsg('Sto rilevando la posizione GPS...');

    try {
      const c = await getGps();
      const data = await api('/timbrature/timbra', {
        method: 'POST',
        body: JSON.stringify({
          cantiere_id: Number(cantiereId),
          tipo,
          latitudine: c.latitude,
          longitudine: c.longitude,
          accuratezza_gps: c.accuracy,
        }),
      });

      setDist(Number.isFinite(data.distanza) ? data.distanza : null);
      setTone(data.valida ? 'success' : 'danger');
      setMsg(data.messaggio);
      if(data.valida) setRevisioneOre(v=>v+1);
    } catch {
      setTone('danger');
      setMsg('GPS non disponibile. Attiva la posizione ad alta precisione e riprova.');
    }

    setLoading(false);
  }

  async function startVehicleTracking(tripId) {
    if (watchRef.current) navigator.geolocation.clearWatch(watchRef.current);

    watchRef.current = navigator.geolocation.watchPosition(
      (p) => {
        api('/operaio/vehicle-point', {
          method: 'POST',
          body: JSON.stringify({
            trip_id: tripId,
            latitudine: p.coords.latitude,
            longitudine: p.coords.longitude,
            accuratezza_gps: p.coords.accuracy,
          }),
        }).catch(() => {});
      },
      () => {},
      { enableHighAccuracy: true, maximumAge: 5000, timeout: 10000 }
    );

    localStorage.setItem('activeVehicleTripId', String(tripId));
  }

  async function doVehicleCheckin(vehicleId) {
    setScannerOpen(false);
    setVehicleMsg('Sto rilevando GPS e avvio utilizzo autovettura...');

    try {
      const c = await getGps();

      const trip = await api('/operaio/vehicle-checkin', {
        method: 'POST',
        body: JSON.stringify({
          vehicle_id: Number(vehicleId),
          cantiere_id: cantiereId ? Number(cantiereId) : null,
          latitudine: c.latitude,
          longitudine: c.longitude,
          accuratezza_gps: c.accuracy,
        }),
      });

      setVehicleTrip(trip);
      setVehicleMsg(`Check-in autovettura registrato: ${trip.targa}`);
      startVehicleTracking(trip.id);
    } catch (e) {
      setVehicleMsg(e.message || 'Errore check-in autovettura');
    }
  }

  async function doVehicleCheckout() {
    setVehicleMsg('Sto chiudendo utilizzo autovettura...');

    try {
      const c = await getGps();
      const tripId = vehicleTrip?.id || Number(localStorage.getItem('activeVehicleTripId'));

      const trip = await api('/operaio/vehicle-checkout', {
        method: 'POST',
        body: JSON.stringify({
          trip_id: tripId,
          latitudine: c.latitude,
          longitudine: c.longitude,
          accuratezza_gps: c.accuracy,
        }),
      });

      if (watchRef.current) navigator.geolocation.clearWatch(watchRef.current);
      localStorage.removeItem('activeVehicleTripId');
      setVehicleTrip(null);
      setVehicleMsg(`Check-out autovettura registrato. Km stimati: ${trip.km_stimati}`);
    } catch (e) {
      setVehicleMsg(e.message || 'Errore check-out autovettura');
    }
  }

  async function quickFuel() {
    if (!vehicleTrip) {
      setVehicleMsg('Nessun viaggio auto attivo.');
      return;
    }

    try {
      await api('/operaio/fuel', {
        method: 'POST',
        body: JSON.stringify({
          vehicle_id: vehicleTrip.vehicle_id,
          trip_id: vehicleTrip.id,
          amount_euro: 50,
          note: 'Rifornimento rapido operaio',
        }),
      });

      setVehicleMsg('Rifornimento 50 € registrato.');
    } catch (e) {
      setVehicleMsg(e.message || 'Errore rifornimento');
    }
  }

  return (
    <main className="worker-shell">
      <section className="worker-card">
        <div className="worker-top">
          <div>
            <p className="eyebrow">App operatore</p>
            <h1>Ciao {user.nome}</h1>
            <p className="muted">
              Timbra il cantiere e, se prendi un mezzo, scansiona il QR dentro l’autovettura.
            </p>
          </div>

          <button className="ghost" onClick={() => { localStorage.clear(); location.reload(); }}>
            Esci
          </button>
        </div>

        <div className="site-selector">
          <label>Cantiere</label>
          <select value={cantiereId} onChange={(e) => setCantiereId(e.target.value)}>
            <option value="">Seleziona cantiere</option>
            {cantieri.map((c) => (
              <option key={c.id} value={c.id}>{c.nome}</option>
            ))}
          </select>

          {selected && (
            <p className="site-info">
              📍 {selected.indirizzo || 'Indirizzo non indicato'} · raggio {selected.raggio_metri} m
            </p>
          )}
        </div>

        <div className="clock-actions">
          <button className="clock-in" disabled={!cantiereId || loading} onClick={() => timbra('ingresso')}>
            ENTRA<br /><small>Timbra ingresso</small>
          </button>

          <button className="clock-out" disabled={!cantiereId || loading} onClick={() => timbra('uscita')}>
            ESCI<br /><small>Timbra uscita</small>
          </button>
        </div>

        {Number.isFinite(dist) && (
          <div className="distance-card">
            <span>Distanza dal cantiere</span>
            <strong>{Math.round(dist)} m</strong>
          </div>
        )}

        {msg && <div className={`alert ${tone}`}>{msg}</div>}

        <button type="button" className="secondary mie-ore-toggle" aria-expanded={mieOreAperte} aria-controls={mieOreAperte?'mie-ore-panel':undefined} onClick={()=>setMieOreAperte(v=>!v)}>
          <span>Le mie ore</span><span aria-hidden="true">{mieOreAperte?'−':'+'}</span>
        </button>
        <MieOre api={api} attiva={mieOreAperte} revisione={revisioneOre} />

        <div className="vehicle-worker-box">
          <h2>Autovettura aziendale</h2>
          <p className="muted">Scansiona il QR dell’autovettura per registrare l’utilizzo del mezzo aziendale.</p>

          {vehicleTrip ? (
            <div className="active-car">
              <strong>{vehicleTrip.targa}</strong>
              <span>In uso · avvio {fmtDateTime(vehicleTrip.start_time)}</span>
            </div>
          ) : (
            <p className="muted">Nessuna autovettura attiva.</p>
          )}

          <div className="vehicle-worker-actions">
            <button className="vehicle-checkin" disabled={!!vehicleTrip} onClick={() => setScannerOpen(true)}>
              CHECK-IN AUTOVETTURA
            </button>

            <button
              className="vehicle-checkout"
              disabled={!vehicleTrip && !localStorage.getItem('activeVehicleTripId')}
              onClick={doVehicleCheckout}
            >
              CHECK-OUT AUTOVETTURA
            </button>

            <button className="fuel-quick" disabled={!vehicleTrip} onClick={quickFuel}>
              Rifornimento 50 €
            </button>
          </div>

          {vehicleMsg && <div className="alert info">{vehicleMsg}</div>}
        </div>

        <p className="privacy">
          🔒 Il GPS cantiere viene acquisito alla timbratura; il GPS auto resta attivo solo durante l’utilizzo del mezzo.
        </p>

        {scannerOpen && <QrScannerModal onClose={() => setScannerOpen(false)} onVehicle={doVehicleCheckin} />}
      </section>
    </main>
  );
}

function Sidebar({ tab, setTab, user, setSession }) {
  return (
    <aside className="sidebar">
      <div className="brand">
        <div className="brand-icon">TC</div>
        <div>
          <strong>Timbrature</strong>
          <span>Cantiere Pro</span>
        </div>
      </div>

      <nav className="side-menu">
        {menu.map(([key, icon, label]) => (
          <button key={key} className={tab === key ? 'active' : ''} onClick={() => setTab(key)}>
            <span>{icon}</span>
            {label}
          </button>
        ))}
      </nav>

      <div className="side-user">
        <div className="avatar">{user.nome?.[0] || 'A'}</div>
        <div>
          <strong>{user.nome} {user.cognome}</strong>
          <span>Amministratore</span>
        </div>
        <button className="logout" onClick={() => { localStorage.clear(); setSession(null); }}>
          Esci
        </button>
      </div>
    </aside>
  );
}

function Topbar({ title, subtitle }) {
  return (
    <header className="topbar">
      <div>
        <h1>{title}</h1>
        <p>{subtitle}</p>
      </div>
      <div className="status-pill">● Sistema attivo</div>
    </header>
  );
}

function StatCard({ icon, label, value, tone = 'blue' }) {
  return (
    <div className={`stat ${tone}`}>
      <div className="stat-icon">{icon}</div>
      <span>{label}</span>
      <strong>{value ?? '—'}</strong>
    </div>
  );
}

function Table({ rows, cols, empty = 'Nessun dato disponibile' }) {
  if (!rows || rows.length === 0) {
    return <EmptyState title={empty} text="Appena ci saranno dati, li vedrai qui." />;
  }

  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            {cols.map((c) => <th key={c.key || c}>{c.label || c}</th>)}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={r.id || i}>
              {cols.map((c) => {
                const key = c.key || c;
                const v = c.render ? c.render(r) : r[key];

                return (
                  <td key={key}>
                    {typeof v === 'boolean'
                      ? (v ? <Badge tone="success">Sì</Badge> : <Badge tone="danger">No</Badge>)
                      : (v ?? '—')}
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Dashboard() {
  const [d, setD] = useState(null);
  const [logs, setLogs] = useState([]);
  const [pres, setPres] = useState([]);
  const [fleet, setFleet] = useState(null);
  const [presentiMappa, setPresentiMappa] = useState([]);

  useEffect(() => {
    api('/admin/dashboard').then(setD).catch(() => {});
    api('/admin/log-sicurezza').then(setLogs).catch(() => {});
    api('/admin/presenze').then(setPres).catch(() => {});
    api('/admin/fleet-report').then(setFleet).catch(() => {});
    api('/admin/presenti-mappa').then(setPresentiMappa).catch(() => {});
  }, []);

  return (
    <>
      <Topbar title="Dashboard" subtitle="Situazione generale di cantieri, operai, timbrature e autovetture." />

      <section className="stats-grid">
        <StatCard icon="📍" label="Cantieri attivi" value={d?.cantieri_attivi} />
        <StatCard icon="👷" label="Operai" value={d?.operai_attivi ?? d?.operai} tone="green" />
        <StatCard icon="🚗" label="Auto" value={fleet?.vehicles} tone="purple" />
        <StatCard icon="⚠️" label="Anomalie oggi" value={d?.anomalie_oggi} tone="red" />
      </section>

      <section className="stats-grid">
        <StatCard icon="🛻" label="Utilizzi auto" value={fleet?.trips} />
        <StatCard icon="⏱️" label="Auto in uso" value={fleet?.open_trips} tone="green" />
        <StatCard icon="🧭" label="Km flotta" value={fleet?.km_total} />
        <StatCard icon="⛽" label="Anom. carburante" value={fleet?.fuel_anomalies} tone="red" />
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Mappa operai presenti ora</h2>
          <p>Ultima posizione GPS registrata alla timbratura di ingresso.</p>
        </div>
      
        {presentiMappa.length > 0 ? (
          <MapContainer
            center={[
              presentiMappa[0].latitudine || 41.9028,
              presentiMappa[0].longitudine || 12.4964
            ]}
            zoom={14}
            style={{ height: 420, borderRadius: 18 }}
          >
            <TileLayer
              attribution="&copy; OpenStreetMap contributors"
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />
      
            {presentiMappa
              .filter((p) => p.latitudine && p.longitudine)
              .map((p) => (
                <Marker key={p.id} position={[p.latitudine, p.longitudine]}>
                  <Popup>
                    <strong>{p.operaio}</strong><br />
                    Cantiere: {p.cantiere}<br />
                    Ingresso: {fmtDateTime(p.ingresso)}<br />
                    Auto in uso: {p.auto_in_uso ? 'Sì' : 'No'}
                  </Popup>
                </Marker>
              ))}
          </MapContainer>
        ) : (
          <EmptyState
            icon="🗺️"
            title="Nessun operaio presente"
            text="Quando un operaio timbra ingresso, comparirà qui sulla mappa."
          />
        )}
      </section>
      <section className="split">
        <div className="panel">
          <div className="panel-head">
            <h2>Ultime presenze</h2>
            <p>Controllo rapido della giornata.</p>
          </div>

          <Table
            rows={pres.slice(0, 8)}
            cols={[
              { key: 'data', label: 'Data' },
              { key: 'operaio', label: 'Operatore' },
              { key: 'cantiere', label: 'Cantiere' },
              { key: 'ore_lavorate', label: 'Ore (h:mm)', render: r => r.valida && r.ingresso && r.uscita ? hhmm(r.ore_lavorate) : '—' },
              { key: 'note', label: 'Note' },
            ]}
          />
        </div>

        <div className="panel">
          <div className="panel-head">
            <h2>Anomalie GPS</h2>
            <p>Tentativi fuori area o GPS impreciso.</p>
          </div>

          <Table
            rows={logs.slice(0, 8)}
            cols={[
              { key: 'data_ora', label: 'Ora', render: (r) => fmtDateTime(r.data_ora) },
              { key: 'operatore', label: 'Operatore' },
              { key: 'cantiere', label: 'Cantiere' },
              { key: 'evento', label: 'Evento' },
              { key: 'distanza', label: 'Distanza m' },
              { key: 'accuratezza_gps', label: 'Precisione m' },
            ]}
          />
                  </div>
      </section>
    </>
  );
}

function MapClick({ setForm }) {
  useMapEvents({
    click(e) {
      setForm((f) => ({ ...f, latitudine: e.latlng.lat, longitudine: e.latlng.lng }));
    },
  });

  return null;
}

function AdminCantieri() {
  const [cantieri, setCantieri] = useState([]);
  const [saved, setSaved] = useState('');
  const [form, setForm] = useState({
    nome: '',
    indirizzo: '',
    latitudine: 41.9028,
    longitudine: 12.4964,
    raggio_metri: 200,
    attivo: true,
    ora_inizio_attivita: "07:00",
    ora_fine_attivita: "18:00",
  });

  const load = () => api('/admin/cantieri').then(setCantieri);

  useEffect(() => {
    load();
  }, []);

  async function save(e) {
    e.preventDefault();

    await api('/admin/cantieri', {
      method: 'POST',
      body: JSON.stringify(form),
    });

    setSaved('Cantiere salvato correttamente.');
    setForm((f) => ({ ...f, nome: '', indirizzo: '' }));
    load();
  }

  return (
    <>
      <Topbar title="Cantieri" subtitle="Crea l’area GPS autorizzata per ogni cantiere." />

      <section className="split wide-right">
        <form onSubmit={save} className="panel form-panel">
          <h2>Nuovo cantiere</h2>
          <p className="muted">Clicca sulla mappa oppure inserisci le coordinate manualmente.</p>

          <label>Nome cantiere</label>
          <input value={form.nome} onChange={(e) => setForm({ ...form, nome: e.target.value })} required />

          <label>Indirizzo</label>
          <input value={form.indirizzo} onChange={(e) => setForm({ ...form, indirizzo: e.target.value })} />

          <div className="two">
            <div>
              <label>Latitudine</label>
              <input
                type="number"
                step="0.000001"
                value={form.latitudine}
                onChange={(e) => setForm({ ...form, latitudine: parseFloat(e.target.value) })}
              />
            </div>

            <div>
              <label>Longitudine</label>
              <input
                type="number"
                step="0.000001"
                value={form.longitudine}
                onChange={(e) => setForm({ ...form, longitudine: parseFloat(e.target.value) })}
              />
            </div>
          </div>

          <label>Raggio autorizzato</label>
          <input
            type="number"
            value={form.raggio_metri}
            onChange={(e) => setForm({ ...form, raggio_metri: parseInt(e.target.value) })}
          />

          <div className="two">
            <div>
              <label>Ora inizio attività</label>
              <input
                type="time"
                value={form.ora_inizio_attivita || "07:00"}
                onChange={(e) => setForm({ ...form, ora_inizio_attivita: e.target.value })}
              />
            </div>
          
            <div>
              <label>Ora fine attività</label>
              <input
                type="time"
                value={form.ora_fine_attivita || "18:00"}
                onChange={(e) => setForm({ ...form, ora_fine_attivita: e.target.value })}
              />
            </div>
          </div>
          
          <button className="primary">Salva cantiere</button>

          {saved && <div className="alert success">{saved}</div>}
        </form>

        <div className="panel map-panel">
          <MapContainer
            center={[form.latitudine, form.longitudine]}
            zoom={14}
            style={{ height: 470, borderRadius: 18 }}
          >
            <TileLayer
              attribution="&copy; OpenStreetMap contributors"
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />

            <MapClick setForm={setForm} />

            {cantieri.map((c) => (
              <React.Fragment key={c.id}>
                <Marker position={[c.latitudine, c.longitudine]}>
                  <Popup>{c.nome}</Popup>
                </Marker>
                <Circle center={[c.latitudine, c.longitudine]} radius={c.raggio_metri} />
              </React.Fragment>
            ))}

            <Marker position={[form.latitudine, form.longitudine]} />
            <Circle center={[form.latitudine, form.longitudine]} radius={form.raggio_metri} />
          </MapContainer>
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Cantieri registrati</h2>
          <p>Elenco aree abilitate alla timbratura.</p>
        </div>

        <Table
          rows={cantieri}
          cols={[
            { key: 'nome', label: 'Cantiere' },
            { key: 'indirizzo', label: 'Indirizzo' },
            { key: 'raggio_metri', label: 'Raggio m' },
            { key: 'attivo', label: 'Attivo' },
            { key: 'ora_inizio_attivita', label: 'Inizio' },
            { key: 'ora_fine_attivita', label: 'Fine' },
            {
              key: 'azioni',
              label: 'Azioni',
              render: (r) => (
                <div style={{ display: 'flex', gap: 8 }}>
                  <button
                    className="secondary"
                    onClick={() => {
                      const nuovoInizio = prompt("Nuova ora inizio (HH:MM)", r.ora_inizio_attivita || "07:00");
                      const nuovaFine = prompt("Nuova ora fine (HH:MM)", r.ora_fine_attivita || "18:00");
        
                      if (!nuovoInizio || !nuovaFine) return;
        
                      api(`/admin/cantieri/${r.id}`, {
                        method: 'PUT',
                        body: JSON.stringify({
                          nome: r.nome,
                          indirizzo: r.indirizzo,
                          latitudine: r.latitudine,
                          longitudine: r.longitudine,
                          raggio_metri: r.raggio_metri,
                          attivo: r.attivo,
                          ora_inizio_attivita: nuovoInizio,
                          ora_fine_attivita: nuovaFine,
                        })
                      }).then(() => {
                        alert("Orari aggiornati");
                        load();
                      });
                    }}
                  >
                    ✏️ Modifica
                  </button>
        
                  <button
                    className="secondary"
                    onClick={async () => {
                      if (!confirm(`Eliminare il cantiere "${r.nome}"?`)) return;
        
                      await api(`/admin/cantieri/${r.id}`, {
                        method: 'DELETE'
                      });
        
                      load();
                    }}
                  >
                    🗑️ Elimina
                  </button>
                </div>
              )
            }
          ]}
        />
        </section>
        </>
        );
        }
        
function AdminOperai() {
  const [assegnazioni, setAssegnazioni] = useState([]);
  const [operai, setOperai] = useState([]);
  const [cantieri, setCantieri] = useState([]);
  const [toast, setToast] = useState('');
  const [edit, setEdit] = useState(null);
  const [editError, setEditError] = useState('');
  const [editBusy, setEditBusy] = useState(false);
  const [editMessage, setEditMessage] = useState('');
  const editRef = useRef(null);
  useEffect(() => {
    if (edit?.id) editRef.current?.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }, [edit?.id]);

  function apriAnagrafica(r) {
    setEditError('');
    setEditMessage('');
    setEdit({ id: r.id, nome: r.nome, cognome: r.cognome, email: r.email, codice_fiscale: r.codice_fiscale || '' });
  }

  async function salvaAnagrafica(e) {
    e.preventDefault();
    setEditError('');
    setEditBusy(true);
    try {
      const { id, ...dati } = edit;
      const updated = await api('/admin/operai/' + id, { method: 'PUT', body: JSON.stringify(dati) });
      setOperai(list => list.map(u => u.id === id ? updated : u));
      setEdit(null);
      setEditMessage('Anagrafica aggiornata. Lo storico e le assegnazioni restano invariati.');
      load();
    } catch (e) {
      setEditError(e.message || 'Anagrafica non aggiornata');
    } finally { setEditBusy(false); }
  }

  const [form, setForm] = useState({
    nome: '',
    cognome: '',
    email: '',
    password: '123456',
    codice_fiscale: '',
    ruolo: 'operaio',
  });

  const [ass, setAss] = useState({
    operaio_id: '',
    cantiere_id: '',
    data_inizio: new Date().toISOString().slice(0, 10),
    data_fine: null,
  });

  const load = () => {
    api('/admin/operai').then(setOperai);
    api('/admin/cantieri').then(setCantieri);
    api('/admin/assegnazioni').then(setAssegnazioni);
  };

  useEffect(() => {
    load();
  }, []);

  async function crea(e) {
    e.preventDefault();

    await api('/admin/operai', {
      method: 'POST',
      body: JSON.stringify(form),
    });

    setToast('Operaio creato.');
    setForm((f) => ({
      ...f,
      nome: '',
      cognome: '',
      email: '',
      codice_fiscale: '',
    }));
    load();
  }

  async function assegna() {
    try {
      await api('/admin/assegnazioni', {
        method: 'POST',
        body: JSON.stringify({
          ...ass,
          operaio_id: Number(ass.operaio_id),
          cantiere_id: Number(ass.cantiere_id),
          data_fine: ass.data_fine || null,
        }),
      });

      setToast('Assegnazione completata.');
      load();
    } catch (e) {
      setToast(e.message || 'Errore assegnazione');
    }
  }

  async function eliminaAssegnazione(id) {
    if (!confirm("Rimuovere questa assegnazione?")) return;

    await api(`/admin/assegnazioni/${id}`, {
      method: 'DELETE',
    });

    setToast("Assegnazione rimossa");
    load();
  }

  return (
    <>
      <Topbar title="Operai" subtitle="Crea e correggi gli operatori, gestisci le assegnazioni ai cantieri." />

      <section className="split">
        <form onSubmit={crea} className="panel form-panel">
          <h2>Nuovo operatore</h2>

          <div className="two">
            <div>
              <label>Nome</label>
              <input value={form.nome} onChange={(e) => setForm({ ...form, nome: e.target.value })} />
            </div>

            <div>
              <label>Cognome</label>
              <input value={form.cognome} onChange={(e) => setForm({ ...form, cognome: e.target.value })} />
            </div>
          </div>

          <label>Email</label>
          <input value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />

          <label>Codice fiscale</label>
          <input value={form.codice_fiscale} onChange={(e) => setForm({ ...form, codice_fiscale: e.target.value })} />

          <label>Password iniziale</label>
          <input value={form.password} onChange={(e) => setForm({ ...form, password: e.target.value })} />

          <button className="primary">Crea operaio</button>
        </form>

        <div className="panel form-panel">
          <h2>Assegna cantiere</h2>

          <label>Operaio</label>
          <select value={ass.operaio_id} onChange={(e) => setAss({ ...ass, operaio_id: e.target.value })}>
            <option value="">Seleziona operaio</option>
            <option value="tutti">Tutti gli operai</option>
            {operai.filter((o) => o.ruolo === 'operaio').map((o) => (
              <option key={o.id} value={o.id}>{o.cognome} {o.nome}</option>
            ))}
          </select>

          <label>Cantiere</label>
          <select value={ass.cantiere_id} onChange={(e) => setAss({ ...ass, cantiere_id: e.target.value })}>
            <option value="">Seleziona cantiere</option>
            {cantieri.map((c) => (
              <option key={c.id} value={c.id}>{c.nome}</option>
            ))}
          </select>

          <label>Data inizio</label>
          <input
            type="date"
            value={ass.data_inizio}
            onChange={(e) => setAss({ ...ass, data_inizio: e.target.value })}
          />

          <button className="primary" onClick={assegna}>Assegna</button>

          {toast && <div className="alert success">{toast}</div>}
        </div>
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Utenti registrati</h2>
          <p>Amministratori e operai abilitati.</p>
        </div>

        {editMessage && <div className="alert success" role="status">{editMessage}</div>}
        {edit && <form ref={editRef} className="form-panel" onSubmit={salvaAnagrafica}>
          <h3>Modifica anagrafica operatore</h3>
          <div className="two">
            <label>Nome<input required maxLength={150} value={edit.nome} onChange={e => setEdit({...edit, nome:e.target.value})}/></label>
            <label>Cognome<input required maxLength={150} value={edit.cognome} onChange={e => setEdit({...edit, cognome:e.target.value})}/></label>
          </div>
          <div className="two">
            <label>Email di accesso<input required maxLength={254} value={edit.email} onChange={e => setEdit({...edit, email:e.target.value})}/></label>
            <label>Codice fiscale<input maxLength={50} value={edit.codice_fiscale} onChange={e => setEdit({...edit, codice_fiscale:e.target.value.toUpperCase()})}/></label>
          </div>
          <p>Se cambi l'email, l'operatore dovrà utilizzare quella nuova per accedere. Password, timbrature e assegnazioni non cambiano.</p>
          {editError && <div className="alert danger" role="alert">{editError}</div>}
          <div style={{display:'flex', gap:8}}>
            <button type="submit" className="primary" disabled={editBusy}>{editBusy?'Salvataggio…':'Salva modifiche'}</button>
            <button type="button" className="secondary" disabled={editBusy} onClick={() => setEdit(null)}>Annulla</button>
          </div>
        </form>}
        <Table
          rows={operai}
          cols={[
            { key: 'nome', label: 'Nome' },
            { key: 'cognome', label: 'Cognome' },
            { key: 'email', label: 'Email' },
            { key: 'codice_fiscale', label: 'Codice fiscale' },
            { key: 'ruolo', label: 'Ruolo' },
            { key: 'attivo', label: 'Attivo' },
            { key: 'azioni', label: 'Azioni', render: r => r.ruolo === 'operaio' ? <button className="secondary" disabled={editBusy} onClick={() => apriAnagrafica(r)}>✏️ Modifica</button> : '—' },
          ]}
        />
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Assegnazioni cantieri</h2>
          <p>Elenco dei cantieri assegnati agli operai.</p>
        </div>

        <Table
          rows={assegnazioni}
          cols={[
            { key: 'operaio', label: 'Operaio' },
            { key: 'cantiere', label: 'Cantiere' },
            { key: 'data_inizio', label: 'Inizio' },
            { key: 'data_fine', label: 'Fine' },
            { key: 'attiva', label: 'Attiva' },
            {
              key: 'azioni',
              label: 'Azioni',
              render: (r) => (
                <button
                  className="secondary"
                  onClick={() => eliminaAssegnazione(r.id)}
                >
                  Rimuovi
                </button>
              )
            }
          ]}
        />
      </section>
    </>
  );
}

function coloreAuto(id){return ['#2563eb','#dc2626','#059669','#9333ea','#d97706','#0891b2'][Number(id||0)%6];}
function MappaFlotta({trips}) {
  const routes = trips.map(t => ({...t, positions: (t.points || []).filter(p => p.latitudine != null && p.longitudine != null).map(p => [Number(p.latitudine), Number(p.longitudine)])})).filter(t => t.positions.length);
  const all = routes.flatMap(t => t.positions);
  function Fit() { const map = useMap(); useEffect(() => {if(all.length) map.fitBounds(all, {padding:[24,24], maxZoom:15});}, [map]); return null; }
  return <MapContainer center={all[0] || [41.9,12.5]} zoom={all.length ? 13 : 5} style={{height:360,width:'100%',borderRadius:16,marginTop:12}}><TileLayer attribution="&copy; OpenStreetMap contributors" url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"/><Fit/>{routes.map(t => <React.Fragment key={t.id}><Polyline positions={t.positions} pathOptions={{color:coloreAuto(t.vehicle_id)}}/><Marker position={t.positions[0]}><Popup>{t.targa} · {fmtDateTime(t.start_time)}</Popup></Marker>{t.positions.length > 1 && <Marker position={t.positions[t.positions.length-1]}><Popup>{t.targa} · Arrivo / ultimo punto</Popup></Marker>}</React.Fragment>)}</MapContainer>;
}

function AdminFlotta() {
  const [vehicles, setVehicles] = useState([]);
  const [trips, setTrips] = useState([]);
  const [fuel, setFuel] = useState([]);
  const [settings, setSettings] = useState(null);
  const [report, setReport] = useState(null);
  const [reportTrip, setReportTrip] = useState(null);
  const [msg, setMsg] = useState('');
  const [err, setErr] = useState('');
  const [form, setForm] = useState({ targa: '', modello: '', descrizione: '' });
  const [autoSelezionata, setAutoSelezionata] = useState(null);
  const [filtroAuto, setFiltroAuto] = useState('');
  const [filtroCantiere, setFiltroCantiere] = useState('');
  const [filtroOperaio, setFiltroOperaio] = useState('');
  const [filtroData, setFiltroData] = useState('');
  const [filtroAl, setFiltroAl] = useState('');
  const [cantieriAuto, setCantieriAuto] = useState([]);
  const mapRef = useRef(null);
  const [tripSelezionato, setTripSelezionato] = useState(null);
  const [tripLoading,setTripLoading] = useState(false);
  const [moreTrips,setMoreTrips] = useState(true);
  const requestId = useRef(0);
  async function loadTrips(append=false) {
    const id=++requestId.current; setTripLoading(true);
    const q=new URLSearchParams({offset:append?trips.length:0,limite:30,targa:filtroAuto,cantiere:filtroCantiere,operaio:filtroOperaio});
    if(filtroData) q.set('dal',filtroData); if(filtroAl) q.set('al',filtroAl);
    try {const r=await api('/admin/vehicle-trips?'+q); if(id===requestId.current){setTrips(old=>append?[...old,...r]:r);setMoreTrips(r.length===30);}}
    catch(e){if(id===requestId.current)setErr(e.message);} finally {if(id===requestId.current)setTripLoading(false);}
  }
  useEffect(()=>{const timer=setTimeout(()=>loadTrips(),250);return ()=>{clearTimeout(timer);requestId.current++;};},[filtroAuto,filtroCantiere,filtroOperaio,filtroData,filtroAl]);
  const load = () => {
    api('/admin/cantieri').then(setCantieriAuto).catch(e => setErr(e.message));
    api('/admin/vehicles').then(setVehicles).catch((e) => setErr(e.message));
    loadTrips();
    api('/admin/fuel').then(setFuel).catch(() => {});
    api('/admin/fleet-settings').then(setSettings).catch(() => {});
    api('/admin/fleet-report').then(setReport).catch(() => {});
  };

  useEffect(() => {
    load();
  }, []);

  async function add(e) {
    e.preventDefault();
    setErr('');
    setMsg('');

    try {
      await api('/admin/vehicles', {
        method: 'POST',
        body: JSON.stringify(form),
      });

      setForm({ targa: '', modello: '', descrizione: '' });
      setMsg('Autovettura creata con QR code.');
      load();
    } catch (e) {
      setErr(e.message);
    }
  }

  async function saveSettings() {
    try {
      await api('/admin/fleet-settings', {
        method: 'PUT',
        body: JSON.stringify(settings),
      });

      setMsg('Parametri salvati.');
      load();
    } catch (e) {
      setErr(e.message);
    }
  }
  const tripsFiltrati = trips.filter((t) => {
    const matchAuto = !filtroAuto || (t.targa || '').toLowerCase().includes(filtroAuto.toLowerCase());
    const matchCantiere = !filtroCantiere || (t.cantiere || '').toLowerCase().includes(filtroCantiere.toLowerCase());
    const matchOperaio = !filtroOperaio || (t.operaio || '').toLowerCase().includes(filtroOperaio.toLowerCase());
    const giorno = (t.start_time || '').slice(0, 10);
    const matchData = (!filtroData || giorno >= filtroData) && (!filtroAl || giorno <= filtroAl);
  
    return matchAuto && matchCantiere && matchOperaio && matchData;
  });
  const tripsAuto = tripsFiltrati.filter(t => t.targa === autoSelezionata);
  const pointsAuto = tripsAuto.flatMap(t => t.points || []);
  return (
    <>
      <Topbar
        title="Autovetture"
        subtitle="Cruscotto amministratore: QR, utilizzi, GPS, km, rifornimenti e anomalie."
      />

      {report && (
        <section className="stats-grid">
          <StatCard icon="🚗" label="Autovetture" value={report.vehicles} />
          <StatCard icon="🛻" label="Utilizzi" value={report.trips} />
          <StatCard icon="🧭" label="Km totali" value={report.km_total} />
          <StatCard icon="⚠️" label="Anomalie carburante" value={report.fuel_anomalies} tone="red" />
        </section>
      )}

      {msg && <div className="alert success">{msg}</div>}
      {err && <div className="alert danger">{err}</div>}

      <section className="panel">
        <h2>Nuova autovettura</h2>

        <form className="fleet-form" onSubmit={add}>
          <input
            placeholder="Targa"
            value={form.targa}
            onChange={(e) => setForm({ ...form, targa: e.target.value })}
          />
          <input
            placeholder="Modello"
            value={form.modello}
            onChange={(e) => setForm({ ...form, modello: e.target.value })}
          />
          <input
            placeholder="Descrizione"
            value={form.descrizione}
            onChange={(e) => setForm({ ...form, descrizione: e.target.value })}
          />
          <button className="primary">Genera QR</button>
        </form>
      </section>

      <section className="vehicle-grid-admin">
        {vehicles.map((v) => (
          <article className="vehicle-card-admin" key={v.id}>
            <div className="panel-head">
              <div>
                <h3>{v.targa}</h3>
                <p>{v.modello || '—'} · {v.descrizione || ''}</p>
              </div>

              <Badge tone={v.status === 'in_uso' ? 'danger' : 'success'}>
                {v.status}
              </Badge>
            </div>

            {v.qr_code && <img src={v.qr_code} className="qr-img" />}
            <div className="qr-url">{v.qr_url}</div>
          </article>
        ))}
      </section>

      {settings && (
        <section className="panel">
          <h2>Parametri controllo consumi</h2>

          <div className="settings-grid">
            <label>
              Importo fisso €
              <input
                type="number"
                value={settings.default_fuel_amount_euro}
                onChange={(e) => setSettings({ ...settings, default_fuel_amount_euro: Number(e.target.value) })}
              />
            </label>

            <label>
              Prezzo €/L
              <input
                type="number"
                step="0.01"
                value={settings.fuel_price_euro_per_liter}
                onChange={(e) => setSettings({ ...settings, fuel_price_euro_per_liter: Number(e.target.value) })}
              />
            </label>

            <label>
              Km/L attesi
              <input
                type="number"
                value={settings.expected_km_per_liter}
                onChange={(e) => setSettings({ ...settings, expected_km_per_liter: Number(e.target.value) })}
              />
            </label>

            <label>
              Tolleranza %
              <input
                type="number"
                value={settings.anomaly_tolerance_percent}
                onChange={(e) => setSettings({ ...settings, anomaly_tolerance_percent: Number(e.target.value) })}
              />
            </label>

            <label>
              Ora inizio
              <input
                type="number"
                value={settings.working_start_hour}
                onChange={(e) => setSettings({ ...settings, working_start_hour: Number(e.target.value) })}
              />
            </label>

            <label>
              Ora fine
              <input
                type="number"
                value={settings.working_end_hour}
                onChange={(e) => setSettings({ ...settings, working_end_hour: Number(e.target.value) })}
              />
            </label>
          </div>

          <button className="primary" onClick={saveSettings}>Salva parametri</button>
        </section>
      )}

      <section className="panel" ref={mapRef} style={{scrollMarginTop: 16}}>
        <div className="panel-head"><h2>Mappa autovetture</h2><p>{tripSelezionato ? tripSelezionato.targa : autoSelezionata || 'Tutti i viaggi filtrati'}</p></div>
        <button className="secondary" onClick={() => {setTripSelezionato(null); setAutoSelezionata(null);}}>Mostra tutti</button>
        <div style={{display:"flex",gap:12,flexWrap:"wrap"}}>{vehicles.map(v=><span key={v.id} style={{color:coloreAuto(v.id),fontWeight:700}}>● {v.targa}</span>)}</div>
        <MappaFlotta trips={tripSelezionato ? tripsFiltrati.filter(t => t.id === tripSelezionato.id) : autoSelezionata ? tripsAuto : tripsFiltrati} />
      </section>

      <section className="panel">
        <div className="panel-head">
          <h2>Storico utilizzi autovetture</h2>
          <p>Visibile solo all’amministratore.</p>
        </div>
         {/* 👇 QUI INCOLLA */}
        <div className="fleet-form" style={{ marginBottom: 14 }}>
          <input
            placeholder="Cerca targa auto"
            value={filtroAuto}
            onChange={(e) => setFiltroAuto(e.target.value)}
          />
      
          <input
            placeholder="Cerca cantiere"
            value={filtroCantiere}
            onChange={(e) => setFiltroCantiere(e.target.value)}
          />
      
          <input
            placeholder="Cerca operaio"
            value={filtroOperaio}
            onChange={(e) => setFiltroOperaio(e.target.value)}
          />
      
          <label>Dal<input type="date" value={filtroData} onChange={e => setFiltroData(e.target.value)} /></label>
          <label>Al<input type="date" value={filtroAl} onChange={e => setFiltroAl(e.target.value)} /></label>
          <button className="secondary" onClick={() => {setFiltroData(''); setFiltroAl(''); setFiltroAuto(''); setFiltroCantiere(''); setFiltroOperaio('');}}>Azzera filtri</button>
          <button className="secondary" onClick={async () => {if (!confirm('Ricalcolare solo i viaggi senza cantiere usando il raggio di 1 km?')) return; try {const r = await api('/admin/vehicle-trips/recupera-cantieri', {method:'POST'}); setMsg(`Viaggi aggiornati: ${r.aggiornati}`); load();} catch(e) {setErr(e.message);}}}>Recupera cantieri mancanti</button>
        </div>
      
               
        {tripLoading && <p role="status">Caricamento storico autovetture in corso…</p>}
        <p>{trips.length} viaggi caricati · la mappa mostra i viaggi caricati</p>
        <button className="secondary" disabled={tripLoading||!moreTrips} onClick={()=>loadTrips(true)}>Carica altri viaggi</button>
        <Table
          rows={tripsFiltrati}
          cols={[
            { key: 'targa', label: 'Auto' },
            {
              key: 'auto_view',
              label: 'Storico auto',
              render: (r) => (
                <button
                  className="secondary"
                  onClick={() => {
                    setAutoSelezionata(r.targa);
                    setTripSelezionato(null);
                    mapRef.current?.scrollIntoView({behavior:"smooth"});
                  }}
                >
                  🚗 Storico
                </button>
              )
            },
            { key: 'operaio', label: 'Operaio' },
            { key: 'cantiere', label: 'Cantiere', render: r => <select aria-label="Correggi cantiere" value={r.cantiere_id || ''} onChange={async e => {const id = e.target.value; try {await api(`/admin/vehicle-trips/${r.id}/cantiere`, {method:'PUT', body:JSON.stringify({cantiere_id:id ? Number(id) : null})}); load();} catch(e) {setErr(e.message);}}}><option value="">Non associato</option>{cantieriAuto.map(c => <option key={c.id} value={c.id}>{c.nome}</option>)}</select> },
            { key: 'start_time', label: 'Check-in', render: (r) => fmtDateTime(r.start_time) },
            { key: 'end_time', label: 'Check-out', render: (r) => fmtDateTime(r.end_time) },
            { key: 'km_stimati', label: 'Km' },
            { key: 'points_count', label: 'Punti GPS' },
            { key: 'fuori_orario', label: 'Fuori orario' },
            { key: 'anomalia_carburante', label: 'Anom. carburante' },
            {
              key: 'anomalie',
              label: 'Anomalie',
              render: (r) => {
                if (!r.anomalie) return "—";
            
                return (
                  <button
                    className="secondary"
                    onClick={() => alert(r.anomalie)}
                  >
                    ⚠️ Vedi
                  </button>
                );
              }
            },
            {
              key: 'mappa',
              label: 'Mappa',
              render: (r) => (
                <button
                  className="secondary"
                  onClick={() => {
                    setTripSelezionato(r);
                    setAutoSelezionata(null);
                    mapRef.current?.scrollIntoView({behavior:"smooth"});
                  }}
                >
                  🗺️ Vedi
                </button>
              )
            },
            { key: 'status', label: 'Stato' },

            {
              key: 'rimuovi',
              label: 'Rimuovi',
              render: (r) => (
                <button
                  className="secondary"
                  onClick={async () => {
                    if (!confirm("Eliminare questo viaggio?")) return;
            
                    await api(`/admin/vehicle-trips/${r.id}`, {
                      method: 'DELETE'
                    });
            
                    load();
                  }}
                >
                  🗑️ Elimina
                </button>
              )
            },
            
            {
              key: 'report',
              label: 'Report',
              render: (r) => (
                <button
                  className="primary"
                  onClick={() => setReportTrip(r)}
                >
                  📄 Vedi
                </button>
              )
            },
          ]}
        />

      </section>

      <section className="panel">
        <h2>Rifornimenti</h2>

        <Table
          rows={fuel}
          cols={[
            { key: 'targa', label: 'Auto' },
            { key: 'operaio', label: 'Operaio rifornimento' },
            { key: 'amount_euro', label: 'Importo €' },
            { key: 'expected_km', label: 'Km attesi rifornimento' },
            { key: 'km_attesi_auto', label: 'Km attesi auto' },
            { key: 'km_realizzati_auto', label: 'Km realizzati auto' },
            { key: 'differenza_km', label: 'Differenza km' },
        
            {
              key: 'anomalia',
              label: 'Anomalia',
              render: (r) => {
                if (!r.anomalia) return "—";
        
                return (
                  <span style={{
                    color: '#b42318',
                    fontWeight: 'bold'
                  }}>
                    ⚠️ ANOMALIA
                  </span>
                );
              }
            },
        
            {
              key: 'delete',
              label: 'Rimuovi',
              render: (r) => (
                <button
                  className="secondary"
                  onClick={async () => {
                    if (!confirm("Eliminare questo rifornimento?")) return;
        
                    await api(`/admin/fuel/${r.id}`, {
                      method: 'DELETE'
                    });
        
                    load();
                  }}
                >
                  🗑️ Elimina
                </button>
              )
            },
        
            { key: 'created_at', label: 'Data', render: (r) => fmtDateTime(r.created_at) },
            { key: 'note', label: 'Nota' },
          ]}
        />
      </section>
      {/* 🔥 INCOLLA QUI */}
      {reportTrip && (
        <div className="modal-backdrop">
          <div className="modal-card">
            <div className="modal-head">
              <h2>Report utilizzo autovettura</h2>
              <button className="ghost" onClick={() => setReportTrip(null)}>
                Chiudi
              </button>
            </div>
      
            <p><strong>Auto:</strong> {reportTrip.targa}</p>
            <p><strong>Operaio:</strong> {reportTrip.operaio}</p>
            <p><strong>Cantiere:</strong> {reportTrip.cantiere || '—'}</p>
      
            <p><strong>Check-in:</strong> {fmtDateTime(reportTrip.start_time)}</p>
            <p><strong>Check-out:</strong> {fmtDateTime(reportTrip.end_time)}</p>
      
            <p><strong>Km stimati:</strong> {reportTrip.km_stimati}</p>
            <p><strong>Punti GPS:</strong> {reportTrip.points_count}</p>
      
            <p><strong>Fuori orario:</strong> {reportTrip.fuori_orario ? 'Sì' : 'No'}</p>
            <p><strong>Anomalia carburante:</strong> {reportTrip.anomalia_carburante ? 'Sì' : 'No'}</p>
      
            <p><strong>Altre anomalie:</strong> {reportTrip.anomalie || 'Nessuna'}</p>
          </div>
        </div>
      )}
    </>
  );
}

function AdminReport() {
  const today=new Date(); const iso=d=>`${d.getFullYear()}-${String(d.getMonth()+1).padStart(2,'0')}-${String(d.getDate()).padStart(2,'0')}`;
  const [dal,setDal]=useState(iso(new Date(today.getFullYear(),today.getMonth(),1)));
  const [al,setAl]=useState(iso(new Date(today.getFullYear(),today.getMonth()+1,0)));
  const [operai,setOperai]=useState([]),[cantieri,setCantieri]=useState([]),[operaio,setOperaio]=useState(''),[cantiere,setCantiere]=useState('');
  const [rows,setRows]=useState([]),[loading,setLoading]=useState(false),[err,setErr]=useState(''),[mode,setMode]=useState('calendario');
  const [config,setConfig]=useState({giorni:[],mesi:{},costi:[]}),[rev,setRev]=useState(0),[soglia,setSoglia]=useState(8);
  useEffect(()=>{api('/admin/paghe/config?'+new URLSearchParams({dal,al})).then(setConfig).catch(e=>setErr(e.message));},[dal,al,rev]);
  async function salva(path,data){try{await api(path,{method:'PUT',body:JSON.stringify(data)});setRev(v=>v+1);}catch(e){setErr(e.message);}}
  function rettifica(r){const uscita=prompt('Uscita effettiva (AAAA-MM-GGTHH:MM)',r.uscita?.slice(0,16)||r.data+'T17:00');if(!uscita)return;const motivo=prompt('Motivo della rettifica');if(motivo)salva('/admin/paghe/rettifica/'+r.id,{uscita,motivo});}
  function giorno(uid,d){const g=config.giorni.find(x=>x.operaio_id===Number(uid)&&x.data===d);const p=prompt('Pausa totale giornaliera in minuti',g?.pausa??60);if(p===null||p.trim()==='')return;const a=prompt('Causale: FERIE, MALATTIA, PERMESSO, FESTIVITA, ASSENZA oppure vuoto',g?.assenza||'');if(a===null)return;const h=a?prompt('Ore di assenza (decimali: 7.5 = 7h 30m)',g?.ore_assenza||0):'0';if(h===null)return;const motivo=prompt('Motivo della modifica');if(motivo)salva(`/admin/paghe/giorno/${uid}/${d}`,{pausa:Number(p),assenza:a.trim().toUpperCase()||null,ore_assenza:Number(h),motivo});}
  const query=new URLSearchParams({dal,al}); if(operaio)query.set('operaio_id',operaio);if(cantiere)query.set('cantiere_id',cantiere);
  useEffect(()=>{api('/admin/operai').then(setOperai).catch(e=>setErr(e.message));api('/admin/cantieri').then(setCantieri).catch(e=>setErr(e.message));},[]);
  useEffect(()=>{let active=true;setLoading(true);setErr('');setRows([]);api('/admin/registro-presenze?'+query).then(r=>{if(active)setRows(r);}).catch(e=>{if(active)setErr(e.message);}).finally(()=>{if(active)setLoading(false);});return()=>{active=false;};},[dal,al,operaio,cantiere,rev]);
  async function exp(){try{const r=await fetch(API+'/admin/registro-export?'+query+'&soglia='+encodeURIComponent(soglia),{headers:authHeaders()});if(!r.ok)throw Error('Esportazione non riuscita');const url=URL.createObjectURL(await r.blob());const a=document.createElement('a');a.href=url;a.download='registro_presenze.xlsx';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);}catch(e){setErr(e.message);}}
  const workers=[...new Map([...operai.filter(o=>o.ruolo==='operaio'&&(!operaio||String(o.id)===operaio)).map(o=>[o.id,o.cognome+' '+o.nome]),...rows.map(r=>[r.operaio_id,r.operaio])]).entries()]; const sites=[...new Set(rows.map(r=>r.cantiere))];
  const sum=rr=>hhmm(sommaOre(rr)); const days=[];for(let d=new Date(dal+'T12:00:00');d<=new Date(al+'T12:00:00')&&days.length<367;d.setDate(d.getDate()+1))days.push(iso(d));
  function move(n){const d=new Date(dal+'T12:00:00');setDal(iso(new Date(d.getFullYear(),d.getMonth()+n,1)));setAl(iso(new Date(d.getFullYear(),d.getMonth()+n+1,0)));}
  return <><Topbar title="Report paghe" subtitle="Registro presenze per periodo, operaio e cantiere"/><section className="panel"><div className="fleet-form"><button className="secondary" onClick={()=>move(-1)}>← Mese</button><label>Dal<input type="date" value={dal} onChange={e=>setDal(e.target.value)}/></label><label>Al<input type="date" value={al} onChange={e=>setAl(e.target.value)}/></label><button className="secondary" onClick={()=>move(1)}>Mese →</button><select value={operaio} onChange={e=>setOperaio(e.target.value)}><option value="">Tutti gli operai</option>{operai.filter(o=>o.ruolo==='operaio').map(o=><option key={o.id} value={o.id}>{o.cognome} {o.nome}</option>)}</select><select value={cantiere} onChange={e=>setCantiere(e.target.value)}><option value="">Tutti i cantieri</option>{cantieri.map(c=><option key={c.id} value={c.id}>{c.nome}</option>)}</select><label>Soglia straordinari indicativa (ore decimali)<input type="number" min="0" max="24" step="0.5" value={soglia} onChange={e=>setSoglia(Number(e.target.value))}/></label><button className="primary" disabled={loading||!!err} onClick={exp}>Esporta Excel</button><button className="secondary" onClick={()=>window.print()}>Stampa / PDF</button></div>{err&&<p className="alert danger">{err}</p>}{loading&&<p>Caricamento presenze…</p>}<h2>Ore nette (h:mm): {sum(rows)} · Anomalie: {rows.filter(r=>r.anomalia).length}</h2><p>Durate in ore e minuti; i totali sono calcolati prima dell’arrotondamento al minuto. I costi usano le ore decimali.</p><div className="fleet-form">{['calendario','cantieri','dettaglio','anomalie','amministrazione'].map(m=><button key={m} className={mode===m?'primary':'secondary'} onClick={()=>setMode(m)}>{m}</button>)}</div></section><section className="panel" style={{overflowX:'auto'}}>{mode==='amministrazione'?<><h2>Chiusura mese {dal.slice(0,7)}</h2><p>Stato: {config.mesi[dal.slice(0,7)]||'aperto'}</p>{['validato','chiuso','aperto'].map(stato=><button key={stato} className="secondary" onClick={()=>{const motivo=prompt('Motivo cambio stato');if(motivo&&confirm('Confermi '+stato+'?'))salva('/admin/paghe/mese/'+dal.slice(0,7),{stato,motivo});}}>{stato}</button>)}<h2>Assenze cumulative</h2><button className="secondary" disabled={!operaio} onClick={()=>{const assenza=prompt('Causale FERIE, MALATTIA, PERMESSO, FESTIVITA, ASSENZA');if(!assenza)return;const h=prompt('Ore al giorno (decimali: 7.5 = 7h 30m)','8');if(h===null||!h.trim())return;const motivo=prompt('Motivo');if(motivo&&confirm('Registrare nel periodo selezionato, dal lunedì al venerdì?'))salva('/admin/paghe/assenze/'+operaio,{dal,al,assenza:assenza.trim().toUpperCase(),ore_assenza:Number(h),motivo,solo_feriali:true});}}>Registra assenze nel periodo (seleziona operaio)</button><h2>Costi orari per mese</h2>{workers.map(([id,name])=><p key={id}>{name} — {config.costi.find(c=>c.operaio_id===id&&c.mese===dal.slice(0,7))?.costo??'Non impostato'} €/h <button className="secondary" onClick={()=>{const costo=prompt('Costo orario aziendale in euro');if(costo!==null&&costo.trim())salva(`/admin/paghe/costo/${id}/${dal.slice(0,7)}`,{costo:Number(costo)});}}>Modifica</button></p>)}</>:mode==='calendario'?<table><thead><tr><th>Operaio</th>{days.map(d=><th key={d}>{d.slice(8)}</th>)}<th>Totale</th></tr></thead><tbody>{workers.map(([id,name])=><tr key={id}><th>{name}</th>{days.map(d=>{const rr=rows.filter(r=>r.operaio_id===id&&r.data===d);const g=config.giorni.find(x=>x.operaio_id===id&&x.data===d);return <td key={d} style={{background:rr.some(r=>r.anomalia)?'#fee2e2':undefined}}>{rr.length?<button className="secondary" title={rr.map(r=>r.cantiere+': '+(r.anomalia?'Anomalia':hhmm(r.ore))).join(' | ')} onClick={()=>{setOperaio(String(id));setDal(d);setAl(d);setMode('dettaglio');}}>{sum(rr)}{rr.some(r=>r.anomalia)?' !':''}</button>:'—'}{g?.assenza&&<small>{g.assenza} {hhmm(g.ore_assenza)}</small>}<button className="secondary" title="Pausa e assenze" onClick={()=>giorno(id,d)}>✎</button></td>})}<td>{sum(rows.filter(r=>r.operaio_id===id))}</td></tr>)}</tbody></table>:mode==='cantieri'?<table><thead><tr><th>Operaio</th>{sites.map(c=><th key={c}>{c}</th>)}<th>Totale</th></tr></thead><tbody>{workers.map(([id,name])=><tr key={id}><th>{name}</th>{sites.map(c=><td key={c}>{sum(rows.filter(r=>r.operaio_id===id&&r.cantiere===c))}</td>)}<td>{sum(rows.filter(r=>r.operaio_id===id))}</td></tr>)}</tbody></table>:<Table rows={mode==='anomalie'?rows.filter(r=>r.anomalia):rows} cols={[{key:'operaio',label:'Operaio'},{key:'cantiere',label:'Cantiere'},{key:'data',label:'Data'},{key:'ingresso',label:'Ingresso',render:r=>fmtDateTime(r.ingresso)},{key:'uscita',label:'Uscita',render:r=>fmtDateTime(r.uscita)},{key:'ore',label:'Ore nette (h:mm)',render:r=>r.anomalia?'—':hhmm(r.ore)},{key:'note',label:'Note'},{key:'id',label:'Rettifica',render:r=><button className="secondary" onClick={()=>rettifica(r)}>Correggi uscita</button>}]} empty="Nessuna presenza"/>}</section></>;
}

function Admin({ user, setSession }) {
  const [tab, setTab] = useState('dash');

  return (
    <div className="app-shell">
      <Sidebar tab={tab} setTab={setTab} user={user} setSession={setSession} />
      <main className="content">
        {tab === 'dash' && <Dashboard />}
        {tab === 'cantieri' && <AdminCantieri />}
        {tab === 'operai' && <AdminOperai />}
        {tab === 'flotta' && <AdminFlotta />}
        {tab === 'report' && <AdminReport />}
        {tab === 'cigo' && <AdminCigo api={api} apiBase={API} authHeaders={authHeaders} />}
        {tab === 'backup' && <AdminBackup apiBase={API} authHeaders={authHeaders} />}
      </main>
    </div>
  );
}

function App() {
  const [session, setSession] = useState(null);

  useEffect(() => {
    api('/me').then(setSession).catch(() => {});
  }, []);

  if (!session) return <Login setSession={setSession} />;

  return session.ruolo === 'admin'
    ? <Admin user={session} setSession={setSession} />
    : <Operaio user={session} />;
}

createRoot(document.getElementById('root')).render(<App />);

if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => navigator.serviceWorker.register('/sw.js').catch(() => {}));
}



