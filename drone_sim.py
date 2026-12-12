import os
import time
import math
import json
import sqlite3
import urllib.request

import streamlit as st
import folium
import pydeck as pdk

# =========================================================
# AERQON JO | التوأم الرقمي للدرون والطقس والملاحة الذكية
# =========================================================
st.set_page_config(
    page_title="AERQON JO - محاكاة الدرون والطقس 3D",
    page_icon="🚁",
    layout="wide"
)

st.title("🚁 AERQON JO – التوأم الرقمي للدرون والطقس والملاحة الذكية")

DEFAULT_LAT, DEFAULT_LON = 32.540833, 35.857222  # مركز دفاع مدني إربد
RENDER_API_URL = os.getenv(
    "AERQON_API_URL",
    "https://aerqon-jo-agent.onrender.com/api/incidents"
)


# =========================================================
# جلب آخر بلاغ حي (محلياً من aerqon.db أو سحابياً من Render API)
# =========================================================
def load_latest_agent_incident(db_path="aerqon.db", api_url=RENDER_API_URL):
    # 1) المحاولة الأولى: قاعدة البيانات المحلية (عند التشغيل مع الـ ESP32)
    if os.path.exists(db_path):
        try:
            conn = sqlite3.connect(db_path)
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            tables = [
                r[0] for r in cur.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            ]
            target_table = next(
                (t for t in ("incidents", "reports", "alerts") if t in tables),
                tables[0] if tables else None
            )
            if target_table:
                row = cur.execute(
                    f"SELECT * FROM {target_table} ORDER BY rowid DESC LIMIT 1"
                ).fetchone()
                conn.close()
                if row:
                    data = dict(row)
                    lat = data.get("lat") if data.get("lat") is not None else data.get("latitude")
                    lon = data.get("lon") if data.get("lon") is not None else data.get("longitude")
                    if lat is not None and lon is not None:
                        return {
                            "id": data.get("id") or "LIVE",
                            "lat": float(lat),
                            "lon": float(lon),
                            "type": data.get("report_type") or data.get("type") or "بلاغ طارئ",
                            "score": data.get("priority_score") or data.get("score") or "—",
                            "location": data.get("location_text") or data.get("location_name") or f"{float(lat):.4f}, {float(lon):.4f}",
                            "status": data.get("status") or "PENDING",
                            "source_label": "قاعدة البيانات المحلية (aerqon.db)",
                        }
            else:
                conn.close()
        except Exception:
            pass

    # 2) المحاولة الثانية: الجلب الحي من سيرفر Render (عند التشغيل على Streamlit Cloud)
    try:
        req = urllib.request.Request(
            api_url,
            headers={"User-Agent": "AERQON-JO-3D-Twin/1.0"}
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        incidents = payload.get("incidents", [])
        valid = [i for i in incidents if i.get("lat") is not None and i.get("lon") is not None]
        if valid:
            latest = max(valid, key=lambda x: x.get("id", 0))
            return {
                "id": latest.get("id", "CLOUD"),
                "lat": float(latest["lat"]),
                "lon": float(latest["lon"]),
                "type": latest.get("report_type") or "بلاغ طارئ",
                "score": latest.get("priority_score", "—"),
                "location": latest.get("location_text") or f"{float(latest['lat']):.4f}, {float(latest['lon']):.4f}",
                "status": latest.get("status", "AWAITING_HUMAN_OK"),
                "source_label": "السحابة الحية (Render Live API)",
            }
    except Exception:
        pass

    return None


# =========================================================
# الطقس المباشر من Open-Meteo حسب الإحداثيات النشطة
# =========================================================
@st.cache_data(ttl=600)
def get_live_weather(lat, lon):
    try:
        url = (
            "https://api.open-meteo.com/v1/forecast"
            f"?latitude={lat}&longitude={lon}"
            "&current=temperature_2m,precipitation,rain,wind_speed_10m,weather_code"
            "&timezone=Asia%2FAmman"
        )
        request = urllib.request.urlopen(url, timeout=10)
        result = json.loads(request.read().decode("utf-8"))
        current = result["current"]

        return {
            "temp": current.get("temperature_2m", 12.0),
            "rain": current.get("rain", 0.0),
            "wind": current.get("wind_speed_10m", 15.0),
            "status": "بيانات مباشرة من Open-Meteo"
        }
    except Exception:
        return {
            "temp": 12.0,
            "rain": 0.0,
            "wind": 15.0,
            "status": "تعذر الاتصال - قيم احتياطية"
        }


# =========================================================
# حالة التطبيق
# =========================================================
if "auto_fly" not in st.session_state:
    st.session_state.auto_fly = False

if "fly_pct" not in st.session_state:
    st.session_state.fly_pct = 0


# =========================================================
# الشريط الجانبي
# =========================================================
st.sidebar.header("🎛️ لوحة تحكم AERQON JO")

live_incident = load_latest_agent_incident()

use_live_db = st.sidebar.checkbox(
    "🔗 ربط مع آخر بلاغ حي من الوكيل",
    value=bool(live_incident),
    disabled=not bool(live_incident)
)

if st.sidebar.button("🔄 تحديث آخر بلاغ من الوكيل", use_container_width=True):
    st.rerun()

if use_live_db and live_incident:
    REF_LAT, REF_LON = live_incident["lat"], live_incident["lon"]
    st.success(
        f"📡 **متصل بالوكيل الحي ({live_incident['source_label']})** — "
        f"بلاغ #{live_incident['id']} | الأولوية: `{live_incident['score']}/100` | "
        f"الموقع: **{live_incident['location']}** | الحالة: `{live_incident['status']}`"
    )
else:
    REF_LAT, REF_LON = DEFAULT_LAT, DEFAULT_LON
    if not live_incident:
        st.sidebar.caption("ℹ️ لا يوجد بلاغات نشطة حالياً (يعرض سيناريو إربد الافتراضي).")

weather = get_live_weather(REF_LAT, REF_LON)


# =========================================================
# تحويل الإحداثيات المحلية ENU إلى GPS
# =========================================================
def enu_to_gps(east, north):
    earth_radius = 6378137.0
    d_lat = north / earth_radius
    d_lon = east / (earth_radius * math.cos(math.radians(REF_LAT)))
    return (
        REF_LAT + math.degrees(d_lat),
        REF_LON + math.degrees(d_lon)
    )


view_type = st.sidebar.radio(
    "🌍 نمط عرض الخريطة",
    [
        "🛰️ خريطة أقمار صناعية (Satellite)",
        "🗺️ خريطة الشوارع (2D)",
        "🛸 مجسم ثلاثي الأبعاد (3D)"
    ]
)

mode = st.sidebar.radio(
    "📡 مصدر الدرون",
    ["🖥️ محاكاة افتراضية", "🚁 درون حقيقية (Live)"]
)

st.sidebar.markdown("---")
st.sidebar.subheader("🌦️ محاكاة الطقس والبيئة")

sim_weather = st.sidebar.checkbox("تفعيل محاكاة عاصفة مطرية", value=False)

if sim_weather:
    current_temp = 7.0
    current_rain = st.sidebar.slider("🌧️ شدة الهطول (ملم/ساعة)", 0.0, 50.0, 18.5, 0.5)
    current_wind = st.sidebar.slider("💨 سرعة الرياح (كم/ساعة)", 0.0, 75.0, 42.0, 1.0)
else:
    current_temp = weather["temp"]
    current_rain = weather["rain"]
    current_wind = weather["wind"]

st.sidebar.markdown("---")

spoofing_error = st.sidebar.slider("🚨 محاكاة تشويش GPS (متر)", 0, 50, 0)
radius = st.sidebar.slider("📐 نصف قطر المسح (متر)", 200, 1000, 500, step=50)
flight_speed = st.sidebar.slider("⚡ سرعة الدرون", 1, 10, 5)
drone_alt = st.sidebar.slider("📏 ارتفاع الدرون 3D (متر)", 40, 200, 100, step=10)

selected_streets = st.sidebar.multiselect(
    "🌊 الشوارع المغمورة (محاكاة إربد)",
    [
        "1. شارع الجامعة (شمال)",
        "2. شارع راتب البطاينة (شمال غرب)",
        "3. شارع بغداد (شمال شرق)",
        "4. شارع فوزي الملقي (شرق)",
        "5. دوار الثقافة (جنوب شرق)",
        "6. شارع فلسطين / النفق (جنوب)",
        "7. شارع الأمير حسن (جنوب غرب)",
        "8. طريق إربد الدائري (غرب)"
    ],
    default=[] if (use_live_db and live_incident) else ["1. شارع الجامعة (شمال)"]
)


# =========================================================
# قاعدة بيانات الشوارع - مواقع افتراضية للمحاكاة
# =========================================================
streets_db = {
    "1. شارع الجامعة (شمال)": {"gps": enu_to_gps(0, 340), "water": "85 سم (خطر غرق)"},
    "2. شارع راتب البطاينة (شمال غرب)": {"gps": enu_to_gps(-240, 280), "water": "70 سم (إغلاق تام)"},
    "3. شارع بغداد (شمال شرق)": {"gps": enu_to_gps(260, 290), "water": "60 سم (تجمع مياه)"},
    "4. شارع فوزي الملقي (شرق)": {"gps": enu_to_gps(380, 0), "water": "65 سم (إغلاق جزئي)"},
    "5. دوار الثقافة (جنوب شرق)": {"gps": enu_to_gps(310, -290), "water": "80 سم (فيضان دوار)"},
    "6. شارع فلسطين / النفق (جنوب)": {"gps": enu_to_gps(0, -350), "water": "95 سم (غمر النفق)"},
    "7. شارع الأمير حسن (جنوب غرب)": {"gps": enu_to_gps(-270, -260), "water": "55 سم (انجراف مياه)"},
    "8. طريق إربد الدائري (غرب)": {"gps": enu_to_gps(-380, 0), "water": "75 سم (سيول منقولة)"}
}

flood_zones = [{"name": name, **streets_db[name]} for name in selected_streets]

drift = float(spoofing_error)
incident_gps = (REF_LAT, REF_LON) if (use_live_db and live_incident) else enu_to_gps(0, 680)


# =========================================================
# مسار المسح الجوي ذو الـ 5 نقاط
# =========================================================
waypoints_enu = [
    (0, 0),
    (0, radius),
    (radius, 0),
    (0, -radius),
    (-radius, 0),
    (0, 0)
]

path = []
for i in range(len(waypoints_enu) - 1):
    e1, n1 = waypoints_enu[i]
    e2, n2 = waypoints_enu[i + 1]
    for step in range(25):
        fraction = step / 25
        path.append((e1 + fraction * (e2 - e1), n1 + fraction * (n2 - n1)))
path.append(waypoints_enu[-1])


# =========================================================
# المسار البديل التوضيحي
# =========================================================
if "1. شارع الجامعة (شمال)" in selected_streets:
    if "8. طريق إربد الدائري (غرب)" in selected_streets:
        safe_route = [
            [REF_LAT, REF_LON],
            list(enu_to_gps(320, 150)),
            list(enu_to_gps(320, 520)),
            list(incident_gps)
        ]
    else:
        safe_route = [
            [REF_LAT, REF_LON],
            list(enu_to_gps(-280, 150)),
            list(enu_to_gps(-280, 480)),
            list(incident_gps)
        ]
else:
    safe_route = [[REF_LAT, REF_LON], list(incident_gps)]


# =========================================================
# مؤشرات الحالة
# =========================================================
st.subheader("📊 مؤشرات الطقس والعمليات")

w1, w2, w3 = st.columns(3)
w1.metric("🌡️ الحرارة", f"{current_temp} °C")
w2.metric("🌧️ هطول الأمطار", f"{current_rain} mm/h")
w3.metric("💨 سرعة الرياح", f"{current_wind} km/h")

w4, w5 = st.columns(2)
w4.metric("📡 انحراف GPS", f"{drift:.1f} متر")
w5.metric("🚧 الشوارع المغلقة", f"{len(flood_zones)} من 8")

st.caption(
    f"مصدر الطقس: {weather['status']} | "
    f"حالة الرياح: {'تحذير للطيران' if current_wind > 35 else 'ضمن الحد المحدد'} | "
    f"حالة المطر: {'هطول غزير' if current_rain > 10 else 'هطول خفيف أو لا يوجد'}"
)

if current_wind > 35:
    st.error(f"🌪️ تحذير طقس: سرعة الرياح ({current_wind} كم/س) مرتفعة حسب حد التنبيه المحدد.")

if drift > 5:
    st.error(f"🚨 تنبيه GPS: انحراف محاكى بمقدار {drift:.1f} متر.")

if current_wind <= 35 and drift <= 5:
    st.success("✅ لا توجد حالياً تنبيهات ضمن حدود المحاكاة المحددة.")

left_col, right_col = st.columns(2)

with left_col:
    if flood_zones:
        for zone in flood_zones:
            st.error(f"🚧 تنبيه إغلاق طريق: {zone['name']} | {zone['water']}")
    else:
        st.info("🚧 لا توجد شوارع مغلقة في الاختيارات الحالية.")

with right_col:
    if "1. شارع الجامعة (شمال)" in selected_streets:
        st.warning("🚒 الدفاع المدني: شارع الجامعة محدد كمغلق؛ يظهر المسار البديل التوضيحي.")
    else:
        st.info("🚒 لا يوجد إغلاق لشارع الجامعة ضمن الاختيارات الحالية.")


# =========================================================
# أزرار التحليق
# =========================================================
button1, button2, button3 = st.columns([1, 1, 2])

if button1.button("▶️ تشغيل تحليق الدرون", use_container_width=True):
    st.session_state.auto_fly = True

if button2.button("⏸️ إيقاف التحليق", use_container_width=True):
    st.session_state.auto_fly = False

if st.session_state.auto_fly:
    button3.info("✈️ وضع التحليق التلقائي مفعّل")
else:
    manual_pct = button3.slider(
        "تحريك الدرون يدوياً (%)", 0, 100, int(st.session_state.fly_pct), step=2
    )
    st.session_state.fly_pct = manual_pct


# =========================================================
# حساب موقع الدرون الحالي
# =========================================================
drone_pct = int(st.session_state.fly_pct)
path_index = min(len(path) - 1, int((drone_pct / 100) * (len(path) - 1)))

east_now, north_now = path[path_index]
drone_lat, drone_lon = enu_to_gps(east_now, north_now)
gps_lat, gps_lon = enu_to_gps(east_now + spoofing_error, north_now)


# =========================================================
# نقاط المطر
# =========================================================
rain_points = []
if current_rain > 0:
    for east in range(-400, 401, 100):
        for north in range(-400, 401, 100):
            if math.sqrt(east**2 + north**2) <= radius:
                lat, lon = enu_to_gps(east, north)
                rain_points.append({"pos": [lon, lat], "lat": lat, "lon": lon})


# =========================================================
# خريطة 2D والأقمار الصناعية
# =========================================================
if "3D" not in view_type:
    map_object = folium.Map(
        location=[REF_LAT, REF_LON],
        zoom_start=15,
        tiles=None,
        control_scale=True
    )

    if "Satellite" in view_type:
        folium.TileLayer(
            tiles=(
                "https://server.arcgisonline.com/ArcGIS/rest/"
                "services/World_Imagery/MapServer/tile/{z}/{y}/{x}"
            ),
            attr="Esri World Imagery",
            name="صور الأقمار الصناعية",
            overlay=False,
            control=True
        ).add_to(map_object)
    else:
        folium.TileLayer(
            tiles="OpenStreetMap",
            name="خريطة الشوارع",
            overlay=False,
            control=True
        ).add_to(map_object)

    folium.Circle(
        [REF_LAT, REF_LON],
        radius=radius,
        color="#00bcd4",
        weight=2,
        fill=True,
        fill_opacity=0.06,
        tooltip="منطقة المسح الجوي"
    ).add_to(map_object)

    folium.Marker(
        [REF_LAT, REF_LON],
        tooltip="نقطة الارتكاز / مركز المسح",
        icon=folium.Icon(color="blue", icon="home")
    ).add_to(map_object)

    folium.Marker(
        incident_gps,
        tooltip=f"موقع البلاغ الحي (#{live_incident['id']})" if (use_live_db and live_incident) else "موقع البلاغ",
        icon=folium.Icon(color="orange", icon="warning-sign")
    ).add_to(map_object)

    for zone in flood_zones:
        folium.Circle(
            zone["gps"],
            radius=110,
            color="#e53935",
            fill=True,
            fill_color="#e53935",
            fill_opacity=0.45,
            tooltip=f"{zone['name']} | {zone['water']}"
        ).add_to(map_object)

    folium.PolyLine(
        [enu_to_gps(e, n) for e, n in waypoints_enu],
        color="#03a9f4",
        weight=3,
        dash_array="8",
        tooltip="مسار المسح الجوي (5 نقاط)"
    ).add_to(map_object)

    folium.PolyLine(
        safe_route,
        color="#00c853",
        weight=5,
        tooltip="المسار البديل التوضيحي"
    ).add_to(map_object)

    if current_rain > 0:
        for point in rain_points:
            folium.Circle(
                [point["lat"], point["lon"]],
                radius=55,
                color="#42a5f5",
                weight=1,
                fill=True,
                fill_color="#42a5f5",
                fill_opacity=0.13,
                tooltip=f"تمثيل محاكاة المطر: {current_rain} ملم/ساعة"
            ).add_to(map_object)

    if "محاكاة" in mode:
        quad_icon = folium.DivIcon(
            html="""
            <div style="
                position:relative;width:52px;height:52px;
                filter:drop-shadow(0 2px 3px rgba(0,0,0,.75));
            ">
              <div style="position:absolute;left:23px;top:23px;width:8px;height:8px;
                  border-radius:50%;background:#00e5ff;border:1px solid #fff;z-index:5;"></div>
              <div style="position:absolute;left:7px;top:7px;width:38px;height:38px;
                  border:3px solid #263238;border-radius:8px;transform:rotate(45deg);"></div>
              <div style="position:absolute;left:1px;top:1px;width:13px;height:13px;
                  border:3px solid #00e676;border-radius:50%;background:#263238;"></div>
              <div style="position:absolute;right:1px;top:1px;width:13px;height:13px;
                  border:3px solid #00e676;border-radius:50%;background:#263238;"></div>
              <div style="position:absolute;left:1px;bottom:1px;width:13px;height:13px;
                  border:3px solid #ff7043;border-radius:50%;background:#263238;"></div>
              <div style="position:absolute;right:1px;bottom:1px;width:13px;height:13px;
                  border:3px solid #ff7043;border-radius:50%;background:#263238;"></div>
            </div>
            """,
            icon_size=(52, 52),
            icon_anchor=(26, 26)
        )

        drone_marker = folium.Marker(
            [drone_lat, drone_lon],
            tooltip=f"الدرون الافتراضية - {drone_pct}% | الارتفاع المحاكى: {drone_alt} م",
            icon=quad_icon
        ).add_to(map_object)

        if drift > 0:
            gps_marker = folium.Marker(
                [gps_lat, gps_lon],
                tooltip=f"موقع GPS المتأثر بالتشويش: {drift:.0f} متر",
                icon=folium.Icon(color="red", icon="warning-sign")
            ).add_to(map_object)
    else:
        st.info("وضع الدرون الحقيقية غير متصل بجهاز فعلي. يلزم ربط بيانات الدرون لعرض موقعها الحقيقي.")

    folium.LayerControl(collapsed=True).add_to(map_object)

    st.subheader("🗺️ خريطة العمليات")
    if "محاكاة" in mode and st.session_state.auto_fly:
        path_for_js = [list(enu_to_gps(e, n)) for e, n in path]
        path_json = json.dumps(path_for_js)
        drone_js_name = drone_marker.get_name()
        map_js_name = map_object.get_name()
        speed_step = max(1, int(flight_speed))
        gps_js_name = gps_marker.get_name() if drift > 0 else None
        gps_path_json = json.dumps([
            list(enu_to_gps(e + spoofing_error, n)) for e, n in path
        ]) if drift > 0 else "[]"
        js = f"""
        <script>
        (function() {{
            const mapName = {json.dumps(map_js_name)};
            const droneName = {json.dumps(drone_js_name)};
            const gpsName = {json.dumps(gps_js_name)};
            const route = {path_json};
            const gpsRoute = {gps_path_json};
            const stepSize = {speed_step};

            if (window.aerqonFlightTimer) {{
                clearInterval(window.aerqonFlightTimer);
                window.aerqonFlightTimer = null;
            }}
            if (window.aerqonFlightBootTimer) {{
                clearInterval(window.aerqonFlightBootTimer);
                window.aerqonFlightBootTimer = null;
            }}

            let attempts = 0;
            window.aerqonFlightBootTimer = setInterval(function() {{
                const mapObj = window[mapName];
                const droneMarker = window[droneName];
                const gpsMarker = gpsName ? window[gpsName] : null;
                attempts += 1;

                if (!mapObj || !droneMarker) {{
                    if (attempts > 100) {{
                        clearInterval(window.aerqonFlightBootTimer);
                        window.aerqonFlightBootTimer = null;
                    }}
                    return;
                }}

                clearInterval(window.aerqonFlightBootTimer);
                window.aerqonFlightBootTimer = null;
                let index = 0;
                window.aerqonFlightTimer = setInterval(function() {{
                    if (!route.length) return;
                    index = (index + stepSize) % route.length;
                    droneMarker.setLatLng(route[index]);
                    if (gpsMarker && gpsRoute.length) {{
                        gpsMarker.setLatLng(gpsRoute[index]);
                    }}
                }}, 90);
            }}, 50);
        }})();
        </script>
        """
        map_object.get_root().html.add_child(folium.Element(js))

    st.components.v1.html(
        map_object.get_root().render(),
        height=570,
        scrolling=False
    )


# =========================================================
# العرض ثلاثي الأبعاد
# =========================================================
else:
    layers = []

    base_tile = pdk.Layer(
        "TileLayer",
        data="https://basemaps.cartocdn.com/light_all/{z}/{x}/{y}.png",
        min_zoom=0,
        max_zoom=19,
        tile_size=256
    )
    layers.append(base_tile)

    layers.append(
        pdk.Layer(
            "PathLayer",
            data=[{"path": [[lon, lat, 4] for lat, lon in safe_route]}],
            get_path="path",
            get_color=[0, 200, 83, 255],
            width_min_pixels=5
        )
    )

    layers.append(
        pdk.Layer(
            "PathLayer",
            data=[{
                "path": [
                    [enu_to_gps(e, n)[1], enu_to_gps(e, n)[0], drone_alt]
                    for e, n in waypoints_enu
                ]
            }],
            get_path="path",
            get_color=[3, 169, 244, 200],
            width_min_pixels=3
        )
    )

    if flood_zones:
        layers.append(
            pdk.Layer(
                "ColumnLayer",
                data=[
                    {"pos": [zone["gps"][1], zone["gps"][0]], "height": 25}
                    for zone in flood_zones
                ],
                get_position="pos",
                get_elevation="height",
                elevation_scale=1,
                radius=95,
                get_fill_color=[229, 57, 53, 190],
                extruded=True,
                pickable=True
            )
        )

    if rain_points:
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=rain_points,
                get_position="pos",
                get_fill_color=[33, 150, 243, 100],
                get_radius=55,
                radius_min_pixels=3,
                radius_max_pixels=15,
                stroked=False
            )
        )

    if "محاكاة" in mode:
        arm = 24
        rotor_positions = [
            (east_now + arm, north_now + arm),
            (east_now - arm, north_now + arm),
            (east_now + arm, north_now - arm),
            (east_now - arm, north_now - arm)
        ]

        rotors = []
        for index, (east, north) in enumerate(rotor_positions):
            lat, lon = enu_to_gps(east, north)
            rotors.append({
                "pos": [lon, lat, drone_alt + 2],
                "color": [0, 230, 118, 255] if index < 2 else [255, 87, 34, 255]
            })

        arms = [
            {
                "start": [
                    enu_to_gps(east_now - arm, north_now - arm)[1],
                    enu_to_gps(east_now - arm, north_now - arm)[0],
                    drone_alt
                ],
                "end": [
                    enu_to_gps(east_now + arm, north_now + arm)[1],
                    enu_to_gps(east_now + arm, north_now + arm)[0],
                    drone_alt
                ]
            },
            {
                "start": [
                    enu_to_gps(east_now - arm, north_now + arm)[1],
                    enu_to_gps(east_now - arm, north_now + arm)[0],
                    drone_alt
                ],
                "end": [
                    enu_to_gps(east_now + arm, north_now - arm)[1],
                    enu_to_gps(east_now + arm, north_now - arm)[0],
                    drone_alt
                ]
            }
        ]

        layers.append(
            pdk.Layer(
                "LineLayer",
                data=arms,
                get_source_position="start",
                get_target_position="end",
                get_color=[255, 255, 255, 255],
                get_width=6
            )
        )
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=rotors,
                get_position="pos",
                get_fill_color="color",
                get_radius=12,
                stroked=True,
                get_line_color=[255, 255, 255, 255],
                line_width_min_pixels=2
            )
        )
        layers.append(
            pdk.Layer(
                "ScatterplotLayer",
                data=[{"pos": [drone_lon, drone_lat, drone_alt + 3]}],
                get_position="pos",
                get_fill_color=[0, 145, 234, 255],
                get_radius=15
            )
        )
        layers.append(
            pdk.Layer(
                "LineLayer",
                data=[{
                    "start": [drone_lon, drone_lat, 0],
                    "end": [drone_lon, drone_lat, drone_alt]
                }],
                get_source_position="start",
                get_target_position="end",
                get_color=[3, 169, 244, 220],
                get_width=3
            )
        )

        if drift > 0:
            layers.append(
                pdk.Layer(
                    "ScatterplotLayer",
                    data=[{"pos": [gps_lon, gps_lat, drone_alt]}],
                    get_position="pos",
                    get_fill_color=[255, 23, 68, 255],
                    get_radius=18
                )
            )
    else:
        st.info("وضع الدرون الحقيقية غير متصل بجهاز فعلي. يلزم ربط بيانات الدرون لعرض موقعها الحقيقي.")

    deck = pdk.Deck(
        layers=layers,
        initial_view_state=pdk.ViewState(
            latitude=REF_LAT,
            longitude=REF_LON,
            zoom=15.2,
            pitch=60,
            bearing=15
        ),
        tooltip={"text": "AERQON JO - طبقة العمليات"}
    )

    st.subheader("🛸 العرض ثلاثي الأبعاد")
    st.pydeck_chart(deck, use_container_width=True)


# =========================================================
# التحليق التلقائي في وضع 3D
# =========================================================
if st.session_state.auto_fly and "محاكاة" in mode and "3D" in view_type:
    time.sleep(max(0.25, 0.85 - (flight_speed * 0.06)))
    st.session_state.fly_pct = (st.session_state.fly_pct + 2) % 101
    st.rerun()