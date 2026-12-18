-- CIGO: solo nuove tabelle, nessuna modifica alle presenze.

BEGIN;

CREATE TABLE IF NOT EXISTS cigo_config (
	cantiere_id INTEGER NOT NULL, 
	enabled BOOLEAN NOT NULL, 
	categoria VARCHAR(24) NOT NULL, 
	inizio VARCHAR(5) NOT NULL, 
	fine VARCHAR(5) NOT NULL, 
	soglia_mm FLOAT, 
	fonte_regionale VARCHAR(24) NOT NULL, 
	PRIMARY KEY (cantiere_id), 
	FOREIGN KEY(cantiere_id) REFERENCES cantieri (id)
);

ALTER TABLE cigo_config ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE cigo_config FROM anon, authenticated;

CREATE TABLE IF NOT EXISTS cigo_meteo_ore (
	id SERIAL NOT NULL, 
	cantiere_id INTEGER NOT NULL, 
	end_utc BIGINT NOT NULL, 
	mm FLOAT, 
	lat FLOAT NOT NULL, 
	lon FLOAT NOT NULL, 
	raster VARCHAR(150) NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	acquired VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (cantiere_id, end_utc), 
	FOREIGN KEY(cantiere_id) REFERENCES cantieri (id)
);

ALTER TABLE cigo_meteo_ore ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE cigo_meteo_ore FROM anon, authenticated;

CREATE TABLE IF NOT EXISTS cigo_giornate (
	id SERIAL NOT NULL, 
	cantiere_id INTEGER NOT NULL, 
	giorno DATE NOT NULL, 
	stato VARCHAR(24) NOT NULL, 
	motivazione TEXT NOT NULL, 
	fonte VARCHAR(24) NOT NULL, 
	riferimento TEXT NOT NULL, 
	lavorazione TEXT NOT NULL, 
	operai_json TEXT NOT NULL, 
	meteo_json TEXT NOT NULL, 
	updated VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (cantiere_id, giorno), 
	FOREIGN KEY(cantiere_id) REFERENCES cantieri (id)
);

ALTER TABLE cigo_giornate ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE cigo_giornate FROM anon, authenticated;

CREATE TABLE IF NOT EXISTS cigo_audit (
	id SERIAL NOT NULL, 
	admin_id INTEGER NOT NULL, 
	cantiere_id INTEGER NOT NULL, 
	giorno DATE, 
	azione VARCHAR(30) NOT NULL, 
	payload TEXT NOT NULL, 
	created VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(admin_id) REFERENCES users (id), 
	FOREIGN KEY(cantiere_id) REFERENCES cantieri (id)
);

ALTER TABLE cigo_audit ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE cigo_audit FROM anon, authenticated;

CREATE TABLE IF NOT EXISTS cigo_documenti (
	id SERIAL NOT NULL, 
	cantiere_id INTEGER NOT NULL, 
	giorno DATE NOT NULL, 
	filename VARCHAR(200) NOT NULL, 
	content BYTEA NOT NULL, 
	digest VARCHAR(64) NOT NULL, 
	admin_id INTEGER NOT NULL, 
	created VARCHAR(40) NOT NULL, 
	PRIMARY KEY (id), 
	UNIQUE (cantiere_id, giorno, digest), 
	FOREIGN KEY(cantiere_id) REFERENCES cantieri (id), 
	FOREIGN KEY(admin_id) REFERENCES users (id)
);

ALTER TABLE cigo_documenti ENABLE ROW LEVEL SECURITY;

REVOKE ALL ON TABLE cigo_documenti FROM anon, authenticated;

COMMIT;
