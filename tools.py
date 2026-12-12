import json
import math
import os
import sqlite3
from datetime import datetime, timezone
from typing import Any, Dict, List
import requests

DB_PATH = os.path.join(os.path.dirname(__file__), "aerqon.db")

# حالة عقدة الهاردوير الحية (تتحدث تلقائياً من الـ ESP32 أو من وضع المحاكاة)
LATEST_HARDWARE_STATE: Dict[str, Any] = {
    "node": "AERQON_TUNNEL_01",
    "water_cm": 0.0,
    "dh_dt": 0.0,
    "flow_ms": 0.0,
    "trapped": False,
    "bus_v": 5.0,
    "curr_ma": 120.0,
    "hum": 50.0,
    "status": "NORMAL",
    "source": "SIMULATION_STANDBY",
    "updated_at": None,
}

# حالة الفرق الميدانية (بروتوكول الدفاع المدني: فريق 1 مستمر + فريق 2 للمستجد)
CREWS_STATE: List[Dict[str, Any]] = [
    {"crew_id": "CD-CREW-1", "station": "مركز دفاع مدني المدينة", "status": "AVAILABLE", "assigned_incident": None},
    {"crew_id": "CD-CREW-2", "station": "مركز دفاع مدني الشمال", "status": "AVAILABLE", "assigned_incident": None},
    {"crew_id": "CD-CREW-3", "station": "مركز دفاع مدني الجنوب", "status": "AVAILABLE", "assigned_incident": None},
]


def init_db() -> None:
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute("""
        CREATE TABLE IF NOT EXISTS incidents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            created_at TEXT NOT NULL,
            report_type TEXT NOT NULL,
            location_text TEXT NOT NULL,
            lat REAL,
            lon REAL,
            priority_score REAL NOT NULL,
            priority_level TEXT NOT NULL,
            assigned_crew TEXT,
            dispatch_note TEXT,
            weather_summary TEXT,
            hardware_summary TEXT,
            drift_zone_json TEXT,
            waypoints_json TEXT,
            first_aid_category TEXT,
            agent_reasoning TEXT,
            status TEXT NOT NULL,
            human_decision TEXT,
            human_decided_at TEXT,
            trace_json TEXT
        )
    """)
    # ترقية آمنة لقاعدة البيانات القديمة بإضافة عمود trace_json إن لم يكن موجوداً
    try:
        cur.execute("ALTER TABLE incidents ADD COLUMN trace_json TEXT")
    except sqlite3.OperationalError:
        pass
    conn.commit()
    conn.close()


init_db()


def save_incident_trace(incident_id: int, trace: List[Dict[str, Any]]) -> None:
    """Persists the agent's real tool-call trace in SQLite so it survives restarts."""
    try:
        conn = sqlite3.connect(DB_PATH)
        conn.execute(
            "UPDATE incidents SET trace_json = ? WHERE id = ?",
            (json.dumps(trace, ensure_ascii=False), incident_id),
        )
        conn.commit()
        conn.close()
    except Exception:
        pass


# --- أداة 1 حقيقية: تحويل الموقع الجغرافي عبر OpenStreetMap Nominatim ---
def geocode_jordan_location(place_name: str) -> Dict[str, Any]:
    """Converts a location name in Jordan to real GPS coordinates via OpenStreetMap Nominatim API."""
    query = place_name if "jordan" in place_name.lower() or "الأردن" in place_name else f"{place_name}, Jordan"
    url = "https://nominatim.openstreetmap.org/search"
    try:
        resp = requests.get(
            url,
            params={"q": query, "format": "json", "limit": 1},
            headers={"User-Agent": "AERQON-JO-RoboCraft2/1.0"},
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        if data:
            return {
                "found": True,
                "lat": float(data[0]["lat"]),
                "lon": float(data[0]["lon"]),
                "display_name": data[0].get("display_name", place_name),
                "source": "OpenStreetMap Nominatim (Live API)",
            }
    except Exception as e:
        return {
            "found": False,
            "lat": 31.9539,
            "lon": 35.9106,
            "display_name": f"{place_name} (Fallback: Amman Center — يتطلب تأكيد الموقع)",
            "source": f"Fallback due to network error: {e}",
        }
    return {
        "found": False,
        "lat": 31.9539,
        "lon": 35.9106,
        "display_name": f"{place_name} (موقع غير دقيق — يتطلب تأكيد هاتفي)",
        "source": "OpenStreetMap Nominatim (No exact match)",
    }


# --- أداة 2 حقيقية: الطقس والهطول الحي عبر Open-Meteo API ---
def get_live_weather(lat: float, lon: float) -> Dict[str, Any]:
    """Fetches real-time precipitation, rain, and wind speed from Open-Meteo API."""
    url = "https://api.open-meteo.com/v1/forecast"
    try:
        resp = requests.get(
            url,
            params={
                "latitude": lat,
                "longitude": lon,
                "current": "precipitation,rain,wind_speed_10m,temperature_2m",
                "hourly": "precipitation_probability,precipitation",
                "forecast_days": 1,
                "timezone": "Asia/Amman",
            },
            timeout=8,
        )
        resp.raise_for_status()
        data = resp.json()
        curr = data.get("current", {})
        hourly_prec = data.get("hourly", {}).get("precipitation", [0])[:6]
        next_6h_mm = round(sum(hourly_prec), 2)
        return {
            "precipitation_mm": curr.get("precipitation", 0.0),
            "rain_mm": curr.get("rain", 0.0),
            "wind_speed_kmh": curr.get("wind_speed_10m", 0.0),
            "temp_c": curr.get("temperature_2m", 0.0),
            "next_6h_rain_mm": next_6h_mm,
            "source": "Open-Meteo Live API",
        }
    except Exception as e:
        return {
            "precipitation_mm": 0.0,
            "rain_mm": 0.0,
            "wind_speed_kmh": 0.0,
            "next_6h_rain_mm": 0.0,
            "source": f"Open-Meteo unavailable: {e}",
        }


# --- أداة 3 حقيقية: قراءة عقدة الهاردوير الميدانية (ESP32 / Live State) ---
def get_hardware_node_status(node_id: str = "AERQON_TUNNEL_01") -> Dict[str, Any]:
    """Reads the latest telemetry from the ESP32 AERQON JO Field Node."""
    return dict(LATEST_HARDWARE_STATE)


# --- أداة 4: معادلة الأولوية الرقمية + حساب الانجراف + نقاط الملاحة + بروتوكول الدفاع المدني ---
def compute_priority_and_dispatch_plan(
    water_level_score_0_100: float,
    victim_and_corroboration_0_100: float,
    electrical_risk_0_100: float,
    weather_severity_0_100: float,
    drift_difficulty_0_100: float,
    lat: float,
    lon: float,
    flow_speed_ms: float = 1.5,
    elapsed_minutes: float = 5.0,
) -> Dict[str, Any]:
    """Computes AERQON JO Priority Score (0-100), downstream drift zone, 5 drone waypoints, and Civil Defense crew dispatch plan."""
    h = max(0.0, min(100.0, float(water_level_score_0_100)))
    c = max(0.0, min(100.0, float(victim_and_corroboration_0_100)))
    e = max(0.0, min(100.0, float(electrical_risk_0_100)))
    w = max(0.0, min(100.0, float(weather_severity_0_100)))
    d = max(0.0, min(100.0, float(drift_difficulty_0_100)))

    score = round(0.35 * h + 0.25 * c + 0.20 * e + 0.10 * w + 0.10 * d, 1)
    if score >= 80:
        level = "حرجة (P1 - CRITICAL)"
    elif score >= 60:
        level = "عالية (P2 - HIGH)"
    elif score >= 40:
        level = "متوسطة (P3 - MEDIUM)"
    else:
        level = "مراقبة (P4 - MONITOR)"

    drift_m = round(max(0.0, flow_speed_ms) * max(1.0, elapsed_minutes) * 60.0, 1)
    drift_deg_lat = (drift_m / 111320.0) * 0.7
    drift_deg_lon = (drift_m / (111320.0 * math.cos(math.radians(lat)))) * 0.7

    waypoints = [
        {"id": 1, "name": "نقطة الإقلاع الآمنة (Home/CD Station)", "lat": round(lat + 0.004, 6), "lon": round(lon - 0.004, 6), "alt_m": 40},
        {"id": 2, "name": "البؤرة الأساسية (Primary Incident)", "lat": round(lat, 6), "lon": round(lon, 6), "alt_m": 30},
        {"id": 3, "name": "مسح محيط النفق والمداخل (Perimeter)", "lat": round(lat + 0.0012, 6), "lon": round(lon + 0.0012, 6), "alt_m": 25},
        {"id": 4, "name": f"نطاق الانجراف المتوقع ({drift_m}م أسفل المجرى)", "lat": round(lat - drift_deg_lat, 6), "lon": round(lon + drift_deg_lon, 6), "alt_m": 25},
        {"id": 5, "name": "نقطة التحليق الآمن والترحيل (Safe Hover)", "lat": round(lat + 0.0005, 6), "lon": round(lon - 0.0008, 6), "alt_m": 50},
    ]

    available = [cr for cr in CREWS_STATE if cr["status"] == "AVAILABLE"]
    busy = [cr for cr in CREWS_STATE if cr["status"] == "BUSY"]
    if available:
        chosen = available[0]["crew_id"]
        if busy:
            dispatch_note = f"بروتوكول الدفاع المدني: استمرار {busy[0]['crew_id']} في مهمته الأصلية دون إلغاء، وتوصية بتحريك {chosen} فوراً للبؤرة المستجدة."
        else:
            dispatch_note = f"توصية بتحريك {chosen} مباشرة نحو البؤرة مع تفعيل المسح الجوي المسبق."
    else:
        chosen = "CD-CREW-RESERVE"
        dispatch_note = "جميع الفرق الأساسية مشغولة؛ يوصى بتفعيل فريق إسناد إقليمي وعدم سحب أي فريق إلا عند انتفاء الحاجة بموقعه."

    return {
        "priority_score": score,
        "priority_level": level,
        "recommended_crew": chosen,
        "dispatch_note": dispatch_note,
        "drift_distance_m": drift_m,
        "drone_required": score >= 60,
        "waypoints": waypoints,
        "thermal_physics_note": "الكاميرا الحرارية ترصد الأجسام فوق السطح/الحواف فقط؛ للغمر الكامل يُعتمد نطاق الانجراف لتوجيه الغطاسين.",
    }


# --- أداة 5 حقيقية: حفظ التذكرة في SQLite والتوقف عند بوابة Human OK ---
def create_incident_awaiting_human_ok(
    report_type: str,
    location_text: str,
    lat: float,
    lon: float,
    priority_score: float,
    priority_level: str,
    recommended_crew: str,
    dispatch_note: str,
    weather_summary: str,
    hardware_summary: str,
    drift_distance_m: float,
    waypoints_json: str,
    first_aid_category: str,
    agent_reasoning: str,
) -> Dict[str, Any]:
    """Saves the incident to the real SQLite DB in AWAITING_HUMAN_OK status without executing critical actions."""
    now_iso = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(DB_PATH)
    cur = conn.cursor()
    cur.execute(
        """
        INSERT INTO incidents (
            created_at, report_type, location_text, lat, lon,
            priority_score, priority_level, assigned_crew, dispatch_note,
            weather_summary, hardware_summary, drift_zone_json, waypoints_json,
            first_aid_category, agent_reasoning, status
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'AWAITING_HUMAN_OK')
        """,
        (
            now_iso, report_type, location_text, lat, lon,
            priority_score, priority_level, recommended_crew, dispatch_note,
            weather_summary, hardware_summary,
            json.dumps({"drift_distance_m": drift_distance_m}, ensure_ascii=False),
            waypoints_json, first_aid_category, agent_reasoning,
        ),
    )
    incident_id = cur.lastrowid
    conn.commit()
    conn.close()

    return {
        "incident_id": incident_id,
        "status": "AWAITING_HUMAN_OK",
        "message": f"تم تسجيل التذكرة #{incident_id} بانتظار موافقة ضابط العمليات (Human OK) قبل عزل الكهرباء أو إغلاق النفق أو بث تنبيه 10 كم.",
    }