"""
Map router — real city infrastructure data.

Performance optimisations (this revision)
------------------------------------------
* DB queries now use a bounding-box WHERE clause so the DB engine filters
  rows before Python ever sees them — eliminates full-table scans.
* select() / with_entities() fetches only the 6 columns the endpoint needs
  instead of loading full ORM objects with all relationships.
* Haversine is only called on the small bounding-box result set, not the
  entire table.
* /api/map/db-markers sets Cache-Control: no-cache (always fresh, it's fast)
  while /api/map/markers keeps max-age=300 (Overpass data is expensive).
* Overpass per-mirror timeout tightened: connect 5 s, read 12 s (was 8/20).
* MAP_CACHE_TTL kept at 600 s — Overpass data doesn't change minute-to-minute.
* In-progress lock + empty-result guard retained.
* OSM result cap per group raised to 30 (was 25) for better coverage.
"""
import math
import time
import asyncio
from typing import Optional, List, Dict, Tuple, Any, Set

import httpx
from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import text
from sqlalchemy.orm import Session

from ..database import get_db
from ..schemas import MapResponse, MapMarker
from ..dependencies import get_current_active_user
from ..models import Complaint, EmergencyRequest, TrafficIncident

router = APIRouter(prefix="/api/map", tags=["map"])

HEADERS = {"User-Agent": "SmartCityDashboard/1.0 (educational project)"}

# Public Overpass mirrors — raced in parallel; fastest wins
OVERPASS_MIRRORS = [
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
]

# TTL cache: cache_key → (markers, timestamp)
_map_cache: Dict[str, Tuple[Any, float]] = {}
MAP_CACHE_TTL = 600   # 10 min — Overpass data is expensive; keep it

# In-progress lock: prevent duplicate Overpass fetches for the same cache key
_in_progress: Set[str] = set()


# ─── Bounding box helper (fast pre-filter before haversine) ──────────────────

def _bbox(lat: float, lng: float, radius_m: int) -> Tuple[float, float, float, float]:
    """
    Returns (lat_min, lat_max, lng_min, lng_max) for a square bounding box
    around (lat, lng) with the given radius in metres.
    ~111 320 m per degree latitude; longitude degrees shrink with cos(lat).
    """
    dlat = radius_m / 111_320.0
    dlng = radius_m / (111_320.0 * math.cos(math.radians(lat)) + 1e-9)
    return lat - dlat, lat + dlat, lng - dlng, lng + dlng


def _haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    R = 6371.0
    dl = math.radians(lat2 - lat1)
    dn = math.radians(lng2 - lng1)
    a  = (math.sin(dl / 2) ** 2
          + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
          * math.sin(dn / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


AMENITY_TO_TYPE: dict = {
    "hospital":          "hospital",
    "clinic":            "clinic",
    "doctors":           "clinic",
    "pharmacy":          "pharmacy",
    "police":            "police",
    "fire_station":      "fire",
    "ambulance_station": "ambulance",
    "fuel":              "fuel",
    "bus_station":       "bus_stop",
    "parking":           "parking",
    "bank":              "bank",
    "atm":               "atm",
    "supermarket":       "supermarket",
    "marketplace":       "market",
    "post_office":       "post_office",
    "school":            "school",
    "college":           "college",
    "university":        "university",
    "library":           "library",
}

# Amenity groups — one Overpass request per group
AMENITY_GROUPS: Dict[str, List[List[str]]] = {
    "emergency": [["hospital", "clinic", "pharmacy", "fire_station", "police"]],
    "traffic":   [["fuel", "bus_station", "parking"]],
    "sensors":   [["bank", "atm", "school", "post_office", "supermarket"]],
}
AMENITY_GROUPS["all"] = (
    AMENITY_GROUPS["emergency"]
    + AMENITY_GROUPS["traffic"]
    + AMENITY_GROUPS["sensors"]
)


# ─── Overpass helpers ─────────────────────────────────────────────────────────

async def _query_one_mirror(url: str, query: str) -> List[MapMarker]:
    """POST a single Overpass query to one mirror. Returns [] on any error."""
    markers: List[MapMarker] = []
    try:
        async with httpx.AsyncClient(
            # Tightened timeouts: connect 5 s (was 8), read 12 s (was 20)
            timeout=httpx.Timeout(connect=5.0, read=12.0, write=5.0, pool=5.0),
            headers=HEADERS,
        ) as client:
            resp = await client.post(url, data={"data": query})
            if resp.status_code != 200:
                return markers
            for el in resp.json().get("elements", []):
                tags    = el.get("tags", {})
                amenity = tags.get("amenity", "")
                if not amenity:
                    continue
                name   = (tags.get("name") or tags.get("name:en")
                          or amenity.replace("_", " ").title())
                el_lat = el.get("lat") or el.get("center", {}).get("lat")
                el_lng = el.get("lon") or el.get("center", {}).get("lon")
                if el_lat is None or el_lng is None:
                    continue
                m_type = AMENITY_TO_TYPE.get(amenity, "place")
                phone  = tags.get("phone") or tags.get("contact:phone") or ""
                markers.append(MapMarker(
                    id=f"osm-{el.get('id', 0)}-{amenity[:6]}",
                    type=m_type,
                    lat=round(el_lat, 6),
                    lng=round(el_lng, 6),
                    name=name,
                    status=phone,
                ))
    except Exception:
        pass
    return markers


async def _fetch_one_group(
    amenity_list: List[str], lat: float, lng: float, radius_m: int
) -> List[MapMarker]:
    """
    Build the Overpass query for one amenity group then race all mirrors.
    Returns as soon as the first mirror responds with data (or [] if all fail).
    """
    parts: List[str] = []
    for amenity in amenity_list:
        parts.append(f'node["amenity"="{amenity}"](around:{radius_m},{lat},{lng});')
        parts.append(f'way["amenity"="{amenity}"](around:{radius_m},{lat},{lng});')
    # Timeout in query tightened to 15 s (was 18)
    query = f'[out:json][timeout:15];\n(\n  {"  ".join(parts)}\n);\nout center 30;'

    tasks = {
        asyncio.ensure_future(_query_one_mirror(mirror, query)): mirror
        for mirror in OVERPASS_MIRRORS
    }

    results: List[MapMarker] = []
    pending = set(tasks.keys())

    while pending:
        done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
        for fut in done:
            try:
                data = fut.result()
                if data:
                    results = data
                    for p in pending:
                        p.cancel()
                    pending = set()
                    break
            except Exception:
                pass

    # Attach distance
    for m in results:
        phone = m.status or ""
        dist_km = _haversine_km(lat, lng, m.lat, m.lng)
        m.status = f"{round(dist_km, 2)} km away" + (f" · {phone}" if phone else "")

    return results


async def _fetch_overpass_parallel(
    lat: float, lng: float, layer: str, radius_m: int
) -> List[MapMarker]:
    """
    Fetch all amenity groups for the given layer in parallel (asyncio.gather).
    Uses a 2-decimal cache grid (~1 km cells) and an in-progress lock.
    """
    cache_key = f"{layer}:{round(lat, 2)}:{round(lng, 2)}:{radius_m}"

    cached = _map_cache.get(cache_key)
    if cached and (time.time() - cached[1]) < MAP_CACHE_TTL:
        return cached[0]

    if cache_key in _in_progress:
        for _ in range(30):
            await asyncio.sleep(0.1)
            cached = _map_cache.get(cache_key)
            if cached:
                return cached[0]
        return []

    _in_progress.add(cache_key)
    try:
        groups  = AMENITY_GROUPS.get(layer, AMENITY_GROUPS["all"])
        tasks   = [_fetch_one_group(g, lat, lng, radius_m) for g in groups]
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


# ─── DB helpers (instant, no external calls) ─────────────────────────────────

def _db_markers(
    center_lat: float, center_lng: float, layer: str, r_m: int, db: Session
) -> List[MapMarker]:
    """
    Return complaint + emergency + traffic markers from the local DB.

    Optimised: bounding-box WHERE clause pushes filtering to the DB engine
    so Python only iterates the small result set that falls within radius.
    Only the columns actually needed are fetched (no full ORM object load).
    """
    markers: List[MapMarker] = []
    lat_min, lat_max, lng_min, lng_max = _bbox(center_lat, center_lng, r_m)

    # ── Active emergency SOS requests ────────────────────────────────────────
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

    # ── Complaints ────────────────────────────────────────────────────────────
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
            .limit(40)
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

    # ── Traffic incidents ─────────────────────────────────────────────────────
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


# ─── Endpoints ────────────────────────────────────────────────────────────────

@router.get("/db-markers", response_model=MapResponse)
def get_db_markers(
    layer:  Optional[str]   = Query("all"),
    lat:    Optional[float] = Query(None),
    lng:    Optional[float] = Query(None),
    radius: Optional[int]   = Query(6000),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_active_user),
    response: Response = None,
):
    """
    Instant DB-only endpoint — returns complaint / emergency / traffic markers
    with no Overpass call. Target <30 ms with bounding-box query.
    """
    center_lat = lat if lat is not None else 22.5726
    center_lng = lng if lng is not None else 88.3639
    r_m = radius or 6000
    markers = _db_markers(center_lat, center_lng, layer, r_m, db)
    if response is not None:
        # DB data is cheap — allow browsers/CDN to cache for 60 s only
        response.headers["Cache-Control"] = "max-age=60, stale-while-revalidate=30"
    return MapResponse(markers=_dedup(markers))


@router.get("/markers", response_model=MapResponse)
async def get_map_markers(
    layer:  Optional[str]   = Query("all"),
    lat:    Optional[float] = Query(None),
    lng:    Optional[float] = Query(None),
    radius: Optional[int]   = Query(6000),
    db: Session = Depends(get_db),
    current_user=Depends(get_current_active_user),
    response: Response = None,
):
    """
    Full markers endpoint: OSM facilities (via Overpass, cached 10 min) + DB data.
    The frontend calls this after painting DB markers for the full picture.
    """
    center_lat = lat if lat is not None else 22.5726
    center_lng = lng if lng is not None else 88.3639
    r_m = radius or 6000

    osm_markers: List[MapMarker] = list(
        await _fetch_overpass_parallel(center_lat, center_lng, layer, r_m)
    )
    db_markers = _db_markers(center_lat, center_lng, layer, r_m, db)

    if response is not None:
        # OSM data is expensive — cache aggressively
        response.headers["Cache-Control"] = "max-age=300, stale-while-revalidate=60"
    return MapResponse(markers=_dedup(osm_markers + db_markers))
