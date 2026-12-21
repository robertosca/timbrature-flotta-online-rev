"""Radar-DPC (CC-BY-SA): cumulate orarie SRT1, non certificazione INPS."""
import json
import math
from datetime import datetime, date, time, timedelta, timezone
from urllib.request import Request, urlopen
from urllib.parse import urlparse
from zoneinfo import ZoneInfo
from hashlib import sha256

ROME = ZoneInfo("Europe/Rome")
UTC = timezone.utc
API = "https://radar-api.protezionecivile.it/"
ORIGIN = "https://radar.protezionecivile.it"
DOC = "https://dpc-radar.readthedocs.io/it/radar_v2/"
SOURCE = "Radar-DPC SRT1 (CC-BY-SA)"
REGIONAL = {
    "radar-dpc": (SOURCE, ORIGIN),
    "campania": ("Centro Funzionale Campania", "https://centrofunzionale.regione.campania.it/dati"),
    "lazio": ("Centro Funzionale Lazio", "https://www.regione.lazio.it/protezione-civile/centro-funzionale-regionale/rete-idrometeorologica"),
    "emilia-romagna": ("ARPAE", "https://dati.arpae.it/"),
    "ance-campania": ("ANCE Campania – bollettini", "https://www.ancecampania.it/dati-pluviometrici/"),
    "altro": ("Altro ente meteorologico istituzionale", ""),
}
THRESHOLDS = {"costruzione": 2.0, "scavi": 1.5, "finiture": 1.0, "restauro": None, "protetto": None}

def day_hours(day: date):
    """UTC epoch seconds of *end* of disjoint local hours; 23/25 on DST."""
    start = datetime.combine(day, time.min, ROME).astimezone(UTC)
    end = datetime.combine(day + timedelta(days=1), time.min, ROME).astimezone(UTC)
    return list(range(int(start.timestamp())+3600, int(end.timestamp())+1, 3600))

def local_interval(end):
    a = datetime.fromtimestamp(end-3600, UTC).astimezone(ROME)
    b = datetime.fromtimestamp(end, UTC).astimezone(ROME)
    return a, b

def is_work_hour(end, start, finish):
    a,b=local_interval(end)
    # Compare via absolute time, including midnight and DST.
    d=a.date()
    lo=datetime.combine(d,time.fromisoformat(start),ROME).timestamp()
    hi=datetime.combine(d,time.fromisoformat(finish),ROME).timestamp()
    return end>lo and end-3600<hi

def fetch_json(path, body=None):
    req=Request(API+path, data=json.dumps(body).encode() if body is not None else None,
                headers={"Origin":ORIGIN,"Content-Type":"application/json","User-Agent":"Timbrature-Cantiere-CIGO/1"})
    with urlopen(req, timeout=15) as result:
        return json.loads(result.read(128_000))

def last_hour():
    return int(fetch_json("findLastProductByType?type=SRT1")["lastProducts"][0]["time"])//3_600_000*3600

def sample_radar(end, sites):
    """Download only once per hour for all sites. Reject unexpected URL/content."""
    from rasterio.io import MemoryFile
    from rasterio.warp import transform
    if end % 3600: raise ValueError("Ora UTC non allineata")
    item=fetch_json("downloadProduct", {"productType":"SRT1","productDate":end*1000})
    expected=datetime.fromtimestamp(end,UTC).strftime("SRT1/%d-%m-%Y-%H-%M.tif")
    if item.get("key") != expected: raise ValueError("Raster con timestamp inatteso")
    url=item["url"]; parsed=urlparse(url)
    if parsed.scheme!="https" or not parsed.hostname or not parsed.hostname.endswith(".amazonaws.com") or not parsed.hostname.startswith(("s3-prod-dpc-radar.","dpc-radar.")):
        raise ValueError("Origine raster inattesa")
    with urlopen(url, timeout=25) as result:
        raw=result.read(20_000_001)
    if len(raw)>20_000_000: raise ValueError("Raster troppo grande")
    values={}
    with MemoryFile(raw) as mem, mem.open() as ds:
        if not ds.crs or ds.count!=1 or ds.dtypes[0] not in ("float32","float64") or ds.width*ds.height>10_000_000: raise ValueError("Formato raster inatteso")
        for site in sites:
            x,y=transform("EPSG:4326",ds.crs,[site.longitudine],[site.latitudine])
            row,col=ds.index(x[0],y[0])
            value=None
            if 0<=row<ds.height and 0<=col<ds.width:
                v=next(ds.sample([(x[0],y[0])],masked=True))[0]
                if not getattr(v,"mask",False):
                    mm=float(v)*ds.scales[0]+ds.offsets[0]
                    if math.isfinite(mm) and 0<=mm<=1000: value=mm
            values[site.id]=value
    return values, expected, sha256(raw).hexdigest()

def assess(day, observations, config, preceding=()):
    hours=day_hours(day)
    by={o.end_utc:o.mm for o in observations if o.mm is not None}
    relevant=[h for h in hours if is_work_hour(h,config["inizio"],config["fine"])]
    seen=[by[h] for h in relevant if h in by]
    rain=sum(seen) if seen else None
    daily=sum(by[h] for h in hours if h in by) if any(h in by for h in hours) else None
    threshold=config["soglia_mm"]
    previous_rain=any(v>0 for v in preceding if v is not None)
    if threshold is not None and rain is not None and rain>=threshold: status="potenziale"
    elif config["categoria"] in ("scavi","finiture","restauro") and previous_rain: status="residuo"
    elif len(seen)<len(relevant): status="incompleto"
    elif rain and threshold is None: status="valutazione"
    elif rain: status="pioggia"
    else: status="asciutto"
    return {"stato_meteo":status,"mm_turno":rain,"mm_giorno":daily,"ore_disponibili":len(seen),"ore_attese":len(relevant),"ore_giorno_disponibili":sum(h in by for h in hours),"ore_giorno_attese":len(hours),"precipitazioni_precedenti":previous_rain}
