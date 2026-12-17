/**
 * LocationContext
 * ---------------
 * Shared city/location state for all citizen pages.
 * When a citizen searches a city, every subscribed page updates automatically.
 */
import React, { createContext, useContext, useState, useCallback, useRef, useEffect, ReactNode } from 'react';
import { useAuth } from './AuthContext';

export interface LocationInfo {
  city: string;
  state: string;
  country: string;
  lat: number;
  lng: number;
  display_name: string;
}

export interface CurrentWeather {
  temp: number;
  feels_like: number;
  humidity: number;
  wind_speed: number;
  precipitation: number;
  condition: string;
  condition_code: number;
  last_updated: string;
}

export interface ForecastDay {
  date: string;
  day_name: string;
  high: number;
  low: number;
  condition: string;
  condition_code: number;
  precipitation_sum: number;
  wind_max: number;
}

export interface AQIData {
  aqi_us: number | null;
  aqi_category: string;
  pm25: number | null;
  pm10: number | null;
  no2: number | null;
  o3: number | null;
  co: number | null;
  so2: number | null;
  last_updated: string;
}

export interface CitizenData {
  location: LocationInfo;
  weather: CurrentWeather;
  forecast: ForecastDay[];
  aqi: AQIData;
  traffic_status: string;
  water_status: string;
  last_updated: string;
}

interface LocationContextType {
  data: CitizenData | null;
  loading: boolean;
  error: string;
  locationMode: 'auto' | 'manual';
  searchLocation: (query: string) => Promise<void>;
  searchLocationAuto: (query: string) => Promise<void>; // only sets if still in auto mode
  setManualMode: () => void;
  setAutoMode: () => void;
  clearError: () => void;
}

const LocationContext = createContext<LocationContextType | undefined>(undefined);

// ── WMO weather code → description (matches backend) ─────────────────────────
const WMO_CODES: Record<number, string> = {
  0: 'Clear Sky', 1: 'Mainly Clear', 2: 'Partly Cloudy', 3: 'Overcast',
  45: 'Foggy', 48: 'Icy Fog', 51: 'Light Drizzle', 53: 'Moderate Drizzle',
  61: 'Slight Rain', 63: 'Moderate Rain', 65: 'Heavy Rain',
  80: 'Slight Showers', 81: 'Moderate Showers', 82: 'Heavy Showers',
  95: 'Thunderstorm',
};
const wmoDesc = (code: number) => WMO_CODES[code] ?? 'Partly Cloudy';

// ── Derive water/flood status from precipitation + weather code ───────────────
function deriveWaterStatus(precip: number, condCode: number, precipSum7d: number): string {
  // condCode: 65/82 = heavy rain, 95-99 = thunderstorm
  const heavyRain = [65, 82, 86, 95, 96, 99];
  const modRain   = [61, 63, 80, 81];
  if (heavyRain.includes(condCode) || precip >= 10 || precipSum7d >= 50) return 'Flood Risk';
  if (modRain.includes(condCode)   || precip >= 3  || precipSum7d >= 20) return 'High Level';
  if (precip > 0 || precipSum7d >= 5) return 'Moderate';
  return 'Normal';
}

// ── Fetch AQI directly from Open-Meteo AQ (browser → API, CORS enabled) ──────
async function fetchAQIDirect(lat: number, lng: number): Promise<Partial<AQIData> | null> {
  try {
    const params = new URLSearchParams({
      latitude: String(lat), longitude: String(lng),
      current: 'pm2_5,pm10,nitrogen_dioxide,ozone,carbon_monoxide,sulphur_dioxide',
      timezone: 'auto',
    });
    const r = await fetch(
      `https://air-quality-api.open-meteo.com/v1/air-quality?${params}`,
      { signal: AbortSignal.timeout(15000) }
    );
    if (!r.ok) return null;
    const d = await r.json();
    const cur = d.current ?? {};

    const pm25 = cur.pm2_5   != null ? Math.round(cur.pm2_5   * 100) / 100 : null;
    const pm10 = cur.pm10    != null ? Math.round(cur.pm10    * 100) / 100 : null;
    const no2  = cur.nitrogen_dioxide != null ? Math.round(cur.nitrogen_dioxide * 100) / 100 : null;
    const o3   = cur.ozone   != null ? Math.round(cur.ozone   * 100) / 100 : null;
    const so2  = cur.sulphur_dioxide  != null ? Math.round(cur.sulphur_dioxide  * 100) / 100 : null;
    const co   = cur.carbon_monoxide  != null ? Math.round((cur.carbon_monoxide / 1.145) * 100) / 100 : null;

    // EPA PM2.5 → US AQI
    let aqi_us: number | null = null;
    if (pm25 != null) {
      const bp: [number, number, number, number][] = [
        [0,    12.0,    0,  50], [12.1,  35.4,  51, 100],
        [35.5,  55.4, 101, 150], [55.5, 150.4, 151, 200],
        [150.5,250.4, 201, 300], [250.5,350.4, 301, 400],
        [350.5,500.4, 401, 500],
      ];
      for (const [blo, bhi, ilo, ihi] of bp) {
        if (pm25 >= blo && pm25 <= bhi) {
          aqi_us = Math.round((ihi - ilo) / (bhi - blo) * (pm25 - blo) + ilo);
          break;
        }
      }
      if (aqi_us == null) aqi_us = 500;
    }

    const categories = [
      [50,  'Good'], [100, 'Moderate'], [150, 'Unhealthy for Sensitive Groups'],
      [200, 'Unhealthy'], [300, 'Very Unhealthy'], [Infinity, 'Hazardous'],
    ] as [number, string][];
    const aqi_category = aqi_us != null
      ? (categories.find(([limit]) => aqi_us! <= limit)?.[1] ?? 'Hazardous')
      : 'N/A';

    return { aqi_us, aqi_category, pm25, pm10, no2, o3, co, so2, last_updated: new Date().toISOString() };
  } catch { return null; }
}

// ── Fetch weather directly from Open-Meteo (browser → API, no backend) ───────
async function fetchWeatherDirect(lat: number, lng: number): Promise<{ weather: CurrentWeather; forecast: ForecastDay[] } | null> {
  try {
    const params = new URLSearchParams({
      latitude: String(lat), longitude: String(lng),
      current: 'temperature_2m,apparent_temperature,relative_humidity_2m,wind_speed_10m,precipitation,weather_code',
      daily: 'weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max',
      timezone: 'auto', forecast_days: '7',
    });
    const r = await fetch(`https://api.open-meteo.com/v1/forecast?${params}`, { signal: AbortSignal.timeout(15000) });
    if (!r.ok) return null;
    const d = await r.json();
    const cur = d.current ?? {};
    const daily = d.daily ?? {};
    const now = new Date().toISOString();
    const DAY_NAMES = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'];
    const weather: CurrentWeather = {
      temp: Math.round((cur.temperature_2m ?? 0) * 10) / 10,
      feels_like: Math.round((cur.apparent_temperature ?? 0) * 10) / 10,
      humidity: Math.round(cur.relative_humidity_2m ?? 0),
      wind_speed: Math.round((cur.wind_speed_10m ?? 0) * 10) / 10,
      precipitation: Math.round((cur.precipitation ?? 0) * 10) / 10,
      condition: wmoDesc(cur.weather_code ?? 0),
      condition_code: cur.weather_code ?? 0,
      last_updated: now,
    };
    const dates: string[] = daily.time ?? [];
    const forecast: ForecastDay[] = dates.map((date, i) => ({
      date,
      day_name: i === 0 ? 'Today' : DAY_NAMES[new Date(date).getDay()],
      high: Math.round((daily.temperature_2m_max?.[i] ?? 0) * 10) / 10,
      low: Math.round((daily.temperature_2m_min?.[i] ?? 0) * 10) / 10,
      condition: wmoDesc(daily.weather_code?.[i] ?? 0),
      condition_code: daily.weather_code?.[i] ?? 0,
      precipitation_sum: Math.round((daily.precipitation_sum?.[i] ?? 0) * 10) / 10,
      wind_max: Math.round((daily.wind_speed_10m_max?.[i] ?? 0) * 10) / 10,
    }));
    return { weather, forecast };
  } catch { return null; }
}

export const LocationProvider: React.FC<{ children: ReactNode }> = ({ children }) => {
  const { authFetch } = useAuth();
  const [data, setData]             = useState<CitizenData | null>(null);
  const [loading, setLoading]       = useState(false);
  const [error, setError]           = useState('');
  const [locationMode, setLocationMode] = useState<'auto' | 'manual'>('auto');

  // ── One-time cache purge on mount ─────────────────────────────────────────
  // Wipes any cached city_data entries that contain bad AQI or water status
  // so users on the deployed site don't keep seeing stale N/A data.
  useEffect(() => {
    try {
      const keysToRemove: string[] = [];
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (!key?.startsWith('city_data_')) continue;
        const raw = localStorage.getItem(key);
        if (!raw) continue;
        const { data: cached } = JSON.parse(raw);
        const badAqi = !cached?.aqi?.aqi_us ||
          cached?.aqi?.aqi_category?.toLowerCase().includes('unavailable');
        const badWater = !cached?.water_status ||
          cached.water_status.toLowerCase().includes('source not connected');
        if (badAqi || badWater) keysToRemove.push(key);
      }
      keysToRemove.forEach(k => localStorage.removeItem(k));
    } catch { /* ignore */ }
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // Ref mirrors locationMode so callbacks can read it without stale closures
  const locationModeRef = useRef<'auto' | 'manual'>('auto');
  const updateMode = (m: 'auto' | 'manual') => {
    locationModeRef.current = m;
    setLocationMode(m);
  };

  const _doFetch = useCallback(async (query: string) => {
    if (!query.trim() || query.trim().length < 2) return;

    // ── Frontend cache: restore from localStorage if data is <10 min old ──
    // Only use cache if it contains real AQI data (not stale N/A from old bug)
    const cacheKey = `city_data_${query.trim().toLowerCase()}`;
    try {
      const raw = localStorage.getItem(cacheKey);
      if (raw) {
        const { data: cached, ts } = JSON.parse(raw);
        const fresh = Date.now() - ts < 10 * 60 * 1000;
        const hasRealAqi = cached?.aqi?.aqi_us != null &&
          !cached?.aqi?.aqi_category?.toLowerCase().includes('unavailable');
        const hasRealWater = cached?.water_status &&
          !cached.water_status.toLowerCase().includes('source not connected');
        if (fresh && hasRealAqi && hasRealWater) {
          setData(cached);
          return;
        }
        // Cache is stale or has bad data — purge it so we fetch fresh
        localStorage.removeItem(cacheKey);
      }
    } catch { /* corrupt cache — ignore */ }

    setLoading(true);
    setError('');
    try {
      const res = await authFetch(
        `/api/citizen/dashboard?q=${encodeURIComponent(query.trim())}`
      );
      if (!res.ok) {
        let detail = 'Live data temporarily unavailable';
        try { const j = await res.json(); detail = j.detail || detail; } catch { /* skip */ }
        if (res.status === 429 || detail.includes('429') || detail.toLowerCase().includes('rate-limit')) {
          detail = 'Too many requests — please wait a moment and try again.';
        } else if (res.status === 502 || res.status === 503 || res.status === 504) {
          detail = 'Weather service temporarily unavailable — please try again in a moment.';
        }
        setError(detail);
        return;
      }
      const json: CitizenData = await res.json();

      // ── Fallback 1: Weather direct from browser if backend timed out ──────
      let finalData = json;
      if (!json.weather || json.weather.condition === 'Data unavailable' || json.weather.temp === 0 && json.weather.humidity === 0) {
        const direct = await fetchWeatherDirect(json.location.lat, json.location.lng);
        if (direct) {
          finalData = { ...finalData, weather: direct.weather, forecast: direct.forecast };
        }
      }

      // ── Fallback 2: AQI direct from browser if backend returned N/A ───────
      const aqiBad = !finalData.aqi?.aqi_us
        || finalData.aqi.aqi_category?.toLowerCase().includes('unavailable')
        || finalData.aqi.aqi_category?.toLowerCase().includes('temporarily');
      if (aqiBad) {
        const directAqi = await fetchAQIDirect(finalData.location.lat, finalData.location.lng);
        if (directAqi && directAqi.aqi_us != null) {
          finalData = { ...finalData, aqi: { ...finalData.aqi, ...directAqi } as CitizenData['aqi'] };
        }
      }

      // ── Fallback 3: Derive water status from precipitation if offline ──────
      const waterBad = !finalData.water_status
        || finalData.water_status.toLowerCase().includes('source not connected')
        || finalData.water_status.toLowerCase().includes('unavailable');
      if (waterBad && finalData.weather) {
        const precipSum7d = finalData.forecast?.reduce((s, d) => s + (d.precipitation_sum ?? 0), 0) ?? 0;
        finalData = {
          ...finalData,
          water_status: deriveWaterStatus(
            finalData.weather.precipitation,
            finalData.weather.condition_code,
            precipSum7d,
          ),
        };
      }

      setData(finalData);
      try {
        localStorage.setItem('last_city', query.trim());
        // Only cache if both AQI and water status have real data
        const aqiReady = finalData.aqi?.aqi_us != null &&
          !finalData.aqi?.aqi_category?.toLowerCase().includes('unavailable');
        const waterReady = finalData.water_status &&
          !finalData.water_status.toLowerCase().includes('source not connected');
        if (aqiReady && waterReady) {
          localStorage.setItem(cacheKey, JSON.stringify({ data: finalData, ts: Date.now() }));
        }
      } catch { /* storage full — ignore */ }
    } catch (e) {
      if (e instanceof TypeError && e.message.includes('fetch')) {
        setError('Network error — could not reach the server');
      } else {
        setError('Live data temporarily unavailable');
      }
    } finally {
      setLoading(false);
    }
  }, [authFetch]);

  // Manual search — always fetches AND switches to manual mode
  const searchLocation = useCallback(async (query: string) => {
    updateMode('manual');
    await _doFetch(query);
  }, [_doFetch]);

  // Auto search — only fetches if still in auto mode (won't overwrite manual selection)
  const searchLocationAuto = useCallback(async (query: string) => {
    if (locationModeRef.current === 'manual') return; // user selected manually — don't overwrite
    await _doFetch(query);
  }, [_doFetch]);

  const setManualMode = useCallback(() => updateMode('manual'), []);
  const setAutoMode   = useCallback(() => updateMode('auto'),   []);
  const clearError    = useCallback(() => setError(''), []);

  return (
    <LocationContext.Provider value={{
      data, loading, error, locationMode,
      searchLocation, searchLocationAuto,
      setManualMode, setAutoMode, clearError,
    }}>
      {children}
    </LocationContext.Provider>
  );
};

export const useLocation = (): LocationContextType => {
  const ctx = useContext(LocationContext);
  if (!ctx) throw new Error('useLocation must be inside <LocationProvider>');
  return ctx;
};
