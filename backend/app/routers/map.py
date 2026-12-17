"""
Map router — real city infrastructure data.

Data strategy (this revision)
------------------------------
* /api/map/db-markers  — instant DB-only (<30 ms). Returns complaint,
                         emergency and traffic markers from the local DB.
* /api/map/markers     — DB markers + OSM facility markers.

OSM facility source: Nominatim search (replaces Overpass)
---------------------------------------------------------
Overpass API is unreliable from Render's server IPs (all 3 public mirrors
either timeout or return HTML). Nominatim is fast (< 1 s), stable, and
returns name + coordinates for hospitals, police stations, fire stations etc.

Strategy per layer:
  "emergency" → hospital, clinic, pharmacy, police, fire_station
  "traffic"   → fuel station, bus station, parking
  "sensors"   → bank, school, supermarket, post_office, atm
  "all"       → all of the above, run in parallel

Each amenity type is a single Nominatim query:
  /search?q=<type>+<city>&format=json&limit=15&addressdetails=1

Results cached 10 min per (city, layer) key.
Default radius increased from 6 km → 15 km so DB markers in the outer
suburbs of the searched city are always included.
"""
import math
import time
import asyncio
from typing import Optional, List, Dict, Tuple, Any, Set

import httpx
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import MapResponse, MapMarker
from ..dependencies import get_current_active_user
from ..models import Complaint, EmergencyRequest, TrafficIncident

router = APIRouter(prefix="/api/map", tags=["map"])

HEADERS = {"User-Agent": "SmartCityDashboard/1.0 (educational project; contact: admin@smartcity.local)"}

# ── TTL cache ─────────────────────────────────────────────────────────────────
_map_cache: Dict[str, Tuple[Any, float]] = {}
MAP_CACHE_TTL = 600          # 10 min
_in_progress: Set[str] = set()

# ── Default radius — 15 km (was 6 km; outer-suburb complaints now included) ──
DEFAULT_RADIUS_M = 15_000


# ── Geometry helpers ──────────────────────────────────────────────────────────

def _bbox(lat: float, lng: float, radius_m: int) -> Tuple[float, float, float, float]:
    dlat = radius_m / 111_320.0
    dlng = radius_m / (111_320.0 * math.cos(math.radians(lat)) + 1e-9)
    return lat - dlat, lat + dlat, lng - dlng, lng + dlng


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6_371.0
    dl = math.radians(lat2 - lat1)
    dn = math.radians(lng2 - lng1)
    a  = (math.sin(dl / 2) ** 2
          + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
          * math.sin(dn / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


# ── Nominatim facility queries ────────────────────────────────────────────────
# Maps a human search keyword → marker type used in the frontend.
NOMINATIM_QUERIES: Dict[str, List[Tuple[str, str]]] = {
    "emergency": [
        ("hospital",      "hospital"),
        ("clinic",        "clinic"),
        ("pharmacy",      "pharmacy"),
        ("police station","police"),
        ("fire station",  "fire"),
    ],
    "traffic": [
        ("petrol pump",   "fuel"),
        ("bus station",   "bus_stop"),
        ("parking",       "parking"),
    ],
    "sensors": [
        ("bank",          "bank"),
        ("atm",           "atm"),
        ("school",        "school"),
        ("supermarket",   "supermarket"),
        ("post office",   "post_office"),
    ],
}
# "all" = every group combined
NOMINATIM_QUERIES["all"] = (
    NOMINATIM_QUERIES["emergency"]
    + NOMINATIM_QUERIES["traffic"]
    + NOMINATIM_QUERIES["sensors"]
)

NOMINATIM_BASE = "https://nominatim.openstreetmap.org/search"


async def _fetch_nominatim_one(
    keyword: str, marker_type: str,
    city: str, lat: float, lng: float, radius_m: int
) -> List[MapMarker]:
    """
    One Nominatim query for `keyword` near `city`.
    Returns up to 15 markers within radius_m.
    """
    params = {
        "q":            f"{keyword} {city}",
        "format":       "json",
        "limit":        "15",
        "addressdetails": "1",
    }
    markers: List[MapMarker] = []
    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=5.0, read=8.0, write=3.0, pool=3.0),
            headers=HEADERS,
        ) as client:
            resp = await client.get(NOMINATIM_BASE, params=params)
            if resp.status_code != 200:
                return markers
            for el in resp.json():
                try:
                    el_lat = float(el["lat"])
                    el_lng = float(el["lon"])
                except (KeyError, ValueError):
                    continue
                dist_km = _haversine_km(lat, lng, el_lat, el_lng)
                if dist_km > radius_m / 1000:
                    continue
                name = (
                    el.get("display_name", "").split(",")[0].strip()
                    or keyword.title()
                )
                markers.append(MapMarker(
                    id=f"nom-{el.get('place_id', 0)}-{marker_type[:6]}",
                    type=marker_type,
                    lat=round(el_lat, 6),
                    lng=round(el_lng, 6),
                    name=name,
                    status=f"{round(dist_km, 2)} km away",
                ))
    except Exception:
        pass
    return markers


async def _fetch_nominatim_parallel(
    lat: float, lng: float, layer: str, radius_m: int, city: str
) -> List[MapMarker]:
    """
    Run all Nominatim queries for the layer in parallel.
    Uses a city-level cache (10 min TTL) to avoid hammering Nominatim.
    """
    cache_key = f"nom:{layer}:{city.lower().strip()}:{radius_m}"
    cached = _map_cache.get(cache_key)
    if cached and (time.time() - cached[1]) < MAP_CACHE_TTL:
        return cached[0]

    if cache_key in _in_progress:
        for _ in range(40):
            await asyncio.sleep(0.1)
            cached = _map_cache.get(cache_key)
            if cached:
                return cached[0]
        return []

    _in_progress.add(cache_key)
    try:
        pairs = NOMINATIM_QUERIES.get(layer, NOMINATIM_QUERIES["all"])
        tasks = [
            _fetch_nominatim_one(kw, mtype, city, lat, lng, radius_m)
            for kw, mtype in pairs
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        seen: set = set()
        markers: List[MapMarker] = []
        for result in results:
            if isinstance(result, Exception):
                continue
            for m in result:
                key = f"{m.name[:30]}_{round(m.lat, 4)}_{round(m.lng, 4)}"
                if key not in seen:
                    seen.add(key)
                    markers.append(m)

        markers.sort(key=lambda m: _haversine_km(lat, lng, m.lat, m.lng))

        if markers:
            _map_cache[cache_key] = (markers, time.time())
        return markers
    finally:
        _in_progress.discard(cache_key)


# ── City name from lat/lng (reverse geocode, cached) ─────────────────────────
_city_cache: Dict[str, Tuple[str, float]] = {}
CITY_CACHE_TTL = 86_400   # 24 h — city coords don't change

# Built-in fallback for the most common Indian cities
_CITY_FALLBACKS: Dict[str, str] = {
    "22.57:88.36": "Kolkata",
    "28.61:77.21": "Delhi",
    "19.08:72.88": "Mumbai",
    "12.97:77.59": "Bengaluru",
    "13.08:80.27": "Chennai",
    "17.39:78.49": "Hyderabad",
    "18.52:73.86": "Pune",
    "23.02:72.57": "Ahmedabad",
    "26.91:75.79": "Jaipur",
}


async def _city_name(lat: float, lng: float) -> str:
    """Fast city name lookup — built-in table first, then Nominatim reverse."""
    key = f"{round(lat, 2)}:{round(lng, 2)}"
    fallback = _CITY_FALLBACKS.get(key)
    if fallback:
        return fallback

    cache_key = f"city:{key}"
    cached = _city_cache.get(cache_key)
    if cached and (time.time() - cached[1]) < CITY_CACHE_TTL:
        return cached[0]

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(connect=4.0, read=6.0, write=2.0, pool=2.0),
            headers=HEADERS,
        ) as client:
            r = await client.get(
                "https://nominatim.openstreetmap.org/reverse",
                params={"lat": lat, "lon": lng, "format": "json"},
            )
            if r.status_code == 200:
                addr = r.json().get("address", {})
                city = (
                    addr.get("city") or addr.get("town") or addr.get("village")
                    or addr.get("state_district") or addr.get("state")
                    or "unknown"
                )
                _city_cache[cache_key] = (city, time.time())
                return city
    except Exception:
        pass
    return "unknown"


# ── DB helpers ────────────────────────────────────────────────────────────────

def _db_markers(
    center_lat: float, center_lng: float, layer: str, r_m: int, db: Session
) -> List[MapMarker]:
    """
    Instant DB-only markers with bounding-box pre-filter.
    Only fetches the columns actually needed — no full ORM load.
    """
    markers: List[MapMarker] = []
    lat_min, lat_max, lng_min, lng_max = _bbox(center_lat, center_lng, r_m)

    # Active emergency SOS
    if layer in ("all", "emergency"):
        rows = (
            db.query(
                EmergencyRequest.id,
                EmergencyRequest.title,
                EmergencyRequest.priority,
                EmergencyRequest.status,
                EmergencyRequest.location_lat,
                EmergencyRequest.location_lng,
            )
            .filter(
                EmergencyRequest.is_resolved == False,          # noqa: E712
                EmergencyRequest.location_lat.isnot(None),
                EmergencyRequest.location_lat.between(lat_min, lat_max),
                EmergencyRequest.location_lng.between(lng_min, lng_max),
            )
            .order_by(EmergencyRequest.created_at.desc())
            .limit(20)
            .all()
        )
        for r in rows:
            d = _haversine_km(center_lat, center_lng, r.location_lat, r.location_lng)
            if d <= r_m / 1000:
                markers.append(MapMarker(
                    id=f"em-{r.id[:8]}",
                    type="emergency_sos",
                    lat=round(r.location_lat, 6),
                    lng=round(r.location_lng, 6),
                    name=f"🆘 {r.title}",
                    status=(
                        f"{r.priority.upper()} · "
                        f"{r.status.replace('_', ' ').title()} · "
                        f"{round(d, 2)} km"
                    ),
                ))

    # Complaints
    if layer in ("all", "emergency", "sensors", "traffic"):
        crime_kw   = ["theft", "robbery", "assault", "criminal", "police", "murder"]
        fire_kw    = ["fire", "gas leak", "explosion"]
        medical_kw = ["medical", "accident", "ambulance"]
        traffic_kw = ["traffic", "road", "pothole", "signal", "parking"]

        rows = (
            db.query(
                Complaint.id,
                Complaint.type,
                Complaint.title,
                Complaint.tracking_id,
                Complaint.status,
                Complaint.location_lat,
                Complaint.location_lng,
            )
            .filter(
                Complaint.location_lat.isnot(None),
                Complaint.status.notin_(["resolved", "rejected"]),
                Complaint.location_lat.between(lat_min, lat_max),
                Complaint.location_lng.between(lng_min, lng_max),
            )
            .order_by(Complaint.created_at.desc())
            .limit(50)
            .all()
        )
        for c in rows:
            d = _haversine_km(center_lat, center_lng, c.location_lat, c.location_lng)
            if d > r_m / 1000:
                continue
            t = c.type.lower()
            if   any(k in t for k in crime_kw)   and layer in ("all", "emergency"): m_type = "complaint_crime"
            elif any(k in t for k in fire_kw)    and layer in ("all", "emergency"): m_type = "complaint_fire"
            elif any(k in t for k in medical_kw) and layer in ("all", "emergency"): m_type = "complaint_medical"
            elif any(k in t for k in traffic_kw) and layer in ("all", "traffic"):   m_type = "complaint_traffic"
            elif layer in ("all", "sensors"):                                        m_type = "complaint_general"
            else:
                continue
            markers.append(MapMarker(
                id=f"cmp-{c.id[:8]}",
                type=m_type,
                lat=round(c.location_lat, 6),
                lng=round(c.location_lng, 6),
                name=c.title,
                status=(
                    f"{c.tracking_id or 'No ID'} · "
                    f"{c.status.replace('_', ' ').title()} · "
                    f"{round(d, 2)} km"
                ),
            ))

    # Traffic incidents
    if layer in ("all", "traffic"):
        rows = (
            db.query(
                TrafficIncident.id,
                TrafficIncident.title,
                TrafficIncident.severity,
                TrafficIncident.location_lat,
                TrafficIncident.location_lng,
            )
            .filter(
                TrafficIncident.status.notin_(["resolved", "cancelled"]),
                TrafficIncident.location_lat.isnot(None),
                TrafficIncident.location_lat.between(lat_min, lat_max),
                TrafficIncident.location_lng.between(lng_min, lng_max),
            )
            .order_by(TrafficIncident.created_at.desc())
            .limit(15)
            .all()
        )
        for t in rows:
            d = _haversine_km(center_lat, center_lng, t.location_lat, t.location_lng)
            if d <= r_m / 1000:
                markers.append(MapMarker(
                    id=f"ti-{t.id[:8]}",
                    type="traffic_incident",
                    lat=round(t.location_lat, 6),
                    lng=round(t.location_lng, 6),
                    name=t.title,
                    status=f"Severity: {t.severity.title()} · {round(d, 2)} km",
                ))

    return markers


def _dedup(markers: List[MapMarker]) -> List[MapMarker]:
    seen: set = set()
    out: List[MapMarker] = []
    for m in markers:
        if m.id not in seen:
            seen.add(m.id)
            out.append(m)
    return out


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/db-markers", response_model=MapResponse)
def get_db_markers(
    layer:  Optional[str]   = Query("all"),
    lat:    Optional[float] = Query(None),
    lng:    Optional[float] = Query(None),
    radius: Optional[int]   = Query(DEFAULT_RADIUS_M),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_active_user),
    response: Response = None,
):
    """
    Instant DB-only endpoint — no external calls.
    Default radius 15 km (up from 6 km) so outer-suburb markers show up.
    """
    center_lat = lat if lat is not None else 22.5726
    center_lng = lng if lng is not None else 88.3639
    r_m = radius or DEFAULT_RADIUS_M
    markers = _db_markers(center_lat, center_lng, layer, r_m, db)
    if response is not None:
        response.headers["Cache-Control"] = "max-age=30, stale-while-revalidate=15"
    return MapResponse(markers=_dedup(markers))


@router.get("/markers", response_model=MapResponse)
async def get_map_markers(
    layer:  Optional[str]   = Query("all"),
    lat:    Optional[float] = Query(None),
    lng:    Optional[float] = Query(None),
    radius: Optional[int]   = Query(DEFAULT_RADIUS_M),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_active_user),
    response: Response = None,
):
    """
    Full markers: DB data + OSM facilities via Nominatim (replaces Overpass).
    Nominatim is fast (< 1 s per query) and not blocked on Render.
    All queries run in parallel; results cached 10 min.
    """
    center_lat = lat if lat is not None else 22.5726
    center_lng = lng if lng is not None else 88.3639
    r_m = radius or DEFAULT_RADIUS_M

    # Resolve city name for Nominatim keyword search
    city = await _city_name(center_lat, center_lng)

    # Parallel: Nominatim OSM + DB (DB is sync but fast)
    osm_markers = await _fetch_nominatim_parallel(center_lat, center_lng, layer, r_m, city)
    db_markers  = _db_markers(center_lat, center_lng, layer, r_m, db)

    if response is not None:
        response.headers["Cache-Control"] = "max-age=300, stale-while-revalidate=60"
    return MapResponse(markers=_dedup(osm_markers + db_markers))
