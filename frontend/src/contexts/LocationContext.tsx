/**
 * LocationContext
 * ---------------
 * Shared city/location state for all citizen pages.
 * When a citizen searches a city, every subscribed page updates automatically.
 */
import React, { createContext, useContext, useState, useCallback, useRef, ReactNode } from 'react';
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

  // Ref mirrors locationMode so callbacks can read it without stale closures
  const locationModeRef = useRef<'auto' | 'manual'>('auto');
  const updateMode = (m: 'auto' | 'manual') => {
    locationModeRef.current = m;
    setLocationMode(m);
  };

  const _doFetch = useCallback(async (query: string) => {
    if (!query.trim() || query.trim().length < 2) return;

    // ── Frontend cache: restore from localStorage if data is <10 min old ──
    const cacheKey = `city_data_${query.trim().toLowerCase()}`;
    try {
      const raw = localStorage.getItem(cacheKey);
      if (raw) {
        const { data: cached, ts } = JSON.parse(raw);
        if (Date.now() - ts < 10 * 60 * 1000) {   // 10 min TTL
          setData(cached);
          return;
        }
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

      // If backend returned placeholder weather (Open-Meteo timed out server-side),
      // fetch weather directly from browser → Open-Meteo has CORS enabled.
      let finalData = json;
      if (!json.weather || json.weather.condition === 'Data unavailable' || json.weather.temp === 0 && json.weather.humidity === 0) {
        const direct = await fetchWeatherDirect(json.location.lat, json.location.lng);
        if (direct) {
          finalData = { ...json, weather: direct.weather, forecast: direct.forecast };
        }
      }

      setData(finalData);
      try {
        localStorage.setItem('last_city', query.trim());
        localStorage.setItem(cacheKey, JSON.stringify({ data: finalData, ts: Date.now() }));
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
