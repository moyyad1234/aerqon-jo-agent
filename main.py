import json
import os
import sqlite3
import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from dotenv import load_dotenv
from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent import run_aerqon_agent
from tools import CREWS_STATE, DB_PATH, LATEST_HARDWARE_STATE

load_dotenv()

app = FastAPI(title="AERQON JO — NEXORA Emergency AI Agent")

STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
os.makedirs(STATIC_DIR, exist_ok=True)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

# حفظ سجل استدعاءات الأدوات الحقيقية لكل بلاغ لعرضه في غرفة العمليات
AGENT_TRACES: Dict[int, List[Any]] = {}

# --- ربط الـ ESP32 عبر USB Serial ---
_serial_conn = None
_serial_lock = threading.Lock()


def send_esp32_command(cmd: str) -> bool:
    global _serial_conn
    with _serial_lock:
        if _serial_conn and _serial_conn.is_open:
            try:
                _serial_conn.write((cmd.strip() + "\n").encode("utf-8"))
                _serial_conn.flush()
                print(f"[ESP32] TX -> {cmd.strip()} (SENT!)")
                return True
            except Exception as e:
                print(f"[ESP32] TX ERROR: {e}")
                return False
    print("[ESP32] TX SKIPPED (Port not open)")
    return False


def _serial_reader_loop() -> None:
    global _serial_conn
    port = os.getenv("ESP32_SERIAL_PORT", "").strip()
    if not port:
        return
    try:
        import serial  # pyserial
        _serial_conn = serial.Serial(port, 115200, timeout=0.05)
        time.sleep(1.5)
        print(f"[ESP32] Connected on {port}")
        while True:
            line = ""
            with _serial_lock:
                if _serial_conn and _serial_conn.is_open and _serial_conn.in_waiting > 0:
                    line = _serial_conn.readline().decode("utf-8", errors="ignore").strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    data = json.loads(line)
                    if "water_cm" in data or "water_level_cm" in data:
                        if "water_level_cm" in data and "water_cm" not in data:
                            data["water_cm"] = data["water_level_cm"]
                        if "current_ma" in data and "curr_ma" not in data:
                            data["curr_ma"] = data["current_ma"]
                        if "bus_voltage_v" in data and "bus_v" not in data:
                            data["bus_v"] = data["bus_voltage_v"]
                        if "ir_detected" in data and "trapped" not in data:
                            data["trapped"] = data["ir_detected"]
                        if "state" in data and "status" not in data:
                            data["status"] = data["state"]
                        LATEST_HARDWARE_STATE.update(data)
                        LATEST_HARDWARE_STATE["source"] = f"ESP32_LIVE ({port})"
                        LATEST_HARDWARE_STATE["updated_at"] = datetime.now(timezone.utc).isoformat()
                except json.JSONDecodeError:
                    pass
            time.sleep(0.05)
    except Exception as e:
        print(f"[ESP32] Serial reader standby ({e})")


threading.Thread(target=_serial_reader_loop, daemon=True).start()


# --- بروتوكولات وسام الأربعة المحدّثة للإسعاف الأولي (مبنية على الأدلة) ---
FIRST_AID_PROTOCOLS: Dict[str, Dict[str, Any]] = {
    "drowning": {
        "title": "البروتوكول 1: الغرق والانجراف المائي",
        "steps": [
            "احمِ نفسك أولاً: لا تدخل المياه السريعة أو العميقة أو الموحلة لإنقاذ شخص؛ فقد يجرفك التيار حتى لو كنت تجيد السباحة.",
            "اتصل بالدفاع المدني فوراً وحدد الموقع الدقيق وعدد المصابين وأي خطر كهربائي قريب.",
            "طبّق قاعدة (الوصول أو الرمي — Reach or Throw): من أرض ثابتة وآمنة، مدّ عصاً طويلة أو حبلاً أو ألقِ جسماً طافياً دون دخول الماء.",
            "بعد الإخراج، انقل المصاب لمكان آمن وجاف وتأكد من خلو المنطقة من الكهرباء قبل لمسه، وافحص الاستجابة والتنفس (ابدأ CPR مع أنفاس الإنقاذ إن كنت مدرّباً).",
            "إذا كان يتنفس وفاقداً للوعي ضعه بوضعية الإفاقة، وإذا تقيأ أقلبه على جانبه مؤقتاً، واطلب التقييم الطبي حتى لو بدا متعافياً.",
        ],
        "do_not": [
            "لا تدخل مياه السيول دون تدريب ومعدات مختصة.",
            "لا تضغط على بطن أو صدر الغريق لمحاولة إخراج الماء ولا تؤخر الإنعاش القلبي.",
            "لا تترك المصاب دون مراقبة.",
        ],
        "refs": "AHA CPR & ECC Guidelines / IFRC / American Red Cross",
    },
    "electrocution": {
        "title": "البروتوكول 2: الصعق الكهربائي في السيول",
        "steps": [
            "توقّف ولا تلمس: ابتعد مسافة لا تقل عن 11 متراً (35 قدماً) عن أي سلك كهربائي ساقط أو ماء يُشتبه بأنه مكهرب.",
            "أبلغ الدفاع المدني وشركة الكهرباء فوراً لقطع التيار قبل أي محاولة اقتراب أو إنقاذ.",
            "في المنازل فقط: لا تفصل القاطع الرئيسي إلا إذا كنت تقف في مكان جاف تماماً وبعيداً عن المياه.",
            "إذا لامس سلك سيارة وأنت بداخلها: ابقَ داخلها واتصل بالطوارئ؛ وإذا اضطررت للخروج بسبب حريق فاقفز بكلتا قدميك معاً دون لمس السيارة والأرض معاً، ثم ابتعد بخطوات صغيرة متلاصقة أو بالقفز.",
            "لا تقترب من المصاب إلا بعد تأكيد فصل الكهرباء، ويجب نقله للتقييم الطبي حتى لو بدت الإصابات طفيفة.",
        ],
        "do_not": [
            "لا تحاول إبعاد الأسلاك الساقطة بعصا خشبية أو بلاستيكية (قد توصل الجهد العالي عند البلل).",
            "لا تلمس المصاب ما دام مصدراً للتيار أو داخل ماء مكهرب.",
            "لا تفتح الفقاعات ولا تنزع الملابس الملتصقة بالجلد.",
        ],
        "refs": "OSHA / CDC & NIOSH / NFPA Electrical Safety",
    },
    "hypothermia": {
        "title": "البروتوكول 3: انخفاض حرارة الجسم (Hypothermia)",
        "steps": [
            "انقل المصاب برفق وهدوء إلى مكان جاف ومحمٍ من الرياح وتجنب الهزّ أو الحركات العنيفة.",
            "انزع أو قصّ الملابس المبللة بلطف وجفف الجسم، وغطّ الصدر والرقبة والرأس ببطانيات جافة مع عزل المصاب عن الأرض الباردة.",
            "استخدم التدفئة اللطيفة التدريجية فقط (كمادات دافئة غير لافحة على الرقبة والإبطين وأعلى الفخذين).",
            "أعطِ مشروبات دافئة غير محتوية على الكافيين فقط إذا كان المصاب واعياً تماماً وقادراً على البلع.",
            "راقب التنفس والنبض باستمرار واطلب الإسعاف الطبي فوراً.",
        ],
        "do_not": [
            "لا تضع المصاب في ماء ساخن ولا تعرضه لحرارة مباشرة شديدة.",
            "لا تدلّك أو تفرك الأطراف بقوة.",
            "لا تعطِ أي سوائل لشخص فاقد للوعي أو مشوش.",
        ],
        "refs": "WHO / IFRC / American Red Cross",
    },
    "evacuation": {
        "title": "البروتوكول 4: الإخلاء والتصرف الآمن أثناء الفيضان",
        "steps": [
            "طبّق قاعدة (استدر ولا تغرق — Turn Around, Don't Drown): لا تمشِ ولا تقد مركبتك عبر مياه جارية أو طرق مغمورة.",
            "داخل المبنى: انتقل فوراً إلى الطوابق العليا أو السطح المفتوح وتجنب الأقبية والغرف المغلقة بلا مخارج.",
            "داخل مركبة: إذا ارتفع الماء اخرج فوراً نحو أرض مرتفعة؛ وإذا جرفتها المياه افتح النوافذ أو اكسر الزجاج الجانبي من الزاوية.",
            "استخدم صافرة أو مصباحاً يدوياً أو قطعة قماش واضحة لجذب انتباه فرق الإنقاذ والدرون الحراري.",
        ],
        "do_not": [
            "لا تحاول العبور بسيارتك عبر نفق أو طريق مغمور مهما بدا ضحلاً.",
            "لا تختبئ في السراديب أو الغرف العلوية المغلقة (Attics) بدون مخرج للهواء.",
            "لا تلمس الأجهزة أو اللوحات الكهربائية في منطقة مبللة.",
        ],
        "refs": "FEMA / Ready.gov / CDC Flood Safety",
    },
}


class DecisionRequest(BaseModel):
    decision: str  # "APPROVE" or "REJECT"
    note: Optional[str] = ""


class HardwareSimRequest(BaseModel):
    water_cm: float = 18.5
    dh_dt: float = 3.2
    flow_ms: float = 2.8
    trapped: bool = True
    bus_v: float = 5.0
    curr_ma: float = 135.0
    trigger_agent: bool = False
    location_text: str = "نفق المدينة الرياضية، عمان"


@app.get("/", response_class=HTMLResponse)
def home():
    return """
    <html lang="ar" dir="rtl"><head><meta charset="utf-8"><title>AERQON JO</title>
    <style>body{font-family:'Segoe UI',sans-serif;background:#0F2942;color:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;height:100vh;gap:18px;margin:0}
    a{padding:16px 26px;border-radius:10px;color:#fff;text-decoration:none;font-weight:bold;font-size:17px}
    .c{background:#D97706}.o{background:#0E7490}.d{background:#059669}</style></head>
    <body><h1>منظومة AERQON JO — فريق NEXORA</h1>
    <div style="display:flex;gap:14px;flex-wrap:wrap;justify-content:center">
      <a class="c" href="/citizen">واجهة المواطن (/citizen)</a>
      <a class="o" href="/ops">غرفة عمليات الدفاع المدني (/ops)</a>
      <a class="d" href="https://aerqon-jo-agent-matqykycvzgdjwj9zdo6xs.streamlit.app/" target="_blank">محاكاة الدرون 3D (Streamlit)</a>
    </div></body></html>
    """


@app.get("/citizen")
def citizen_page():
    return FileResponse(os.path.join(STATIC_DIR, "citizen.html"))


@app.get("/ops")
def ops_page():
    return FileResponse(os.path.join(STATIC_DIR, "ops.html"))


@app.post("/api/report")
async def submit_citizen_report(
    report_type: str = Form("flood"),
    text: str = Form(...),
    lat: Optional[float] = Form(None),
    lon: Optional[float] = Form(None),
    image: Optional[UploadFile] = File(None),
):
    img_bytes = None
    img_mime = None
    if image and image.filename:
        img_bytes = await image.read()
        img_mime = image.content_type or "image/jpeg"

    try:
        result = run_aerqon_agent(
            event_text=text,
            report_type=report_type,
            lat=lat,
            lon=lon,
            image_bytes=img_bytes,
            image_mime=img_mime,
        )
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"تعذر الاتصال بالنموذج اللغوي مؤقتاً: {e}")

    incident_data = None
    aid_key = "evacuation" if report_type == "flood" else "drowning"
    inc_id = result.get("incident_id")
    if inc_id:
        AGENT_TRACES[inc_id] = result.get("trace", [])
        conn = sqlite3.connect(DB_PATH)
        conn.row_factory = sqlite3.Row
        row = conn.execute("SELECT * FROM incidents WHERE id = ?", (inc_id,)).fetchone()
        conn.close()
        if row:
            incident_data = dict(row)
            if row["first_aid_category"] in FIRST_AID_PROTOCOLS:
                aid_key = row["first_aid_category"]

    return {
        "ok": True,
        "incident": incident_data,
        "summary": result["summary"],
        "trace": result["trace"],
        "first_aid": (FIRST_AID_PROTOCOLS[aid_key] if incident_data else None) if incident_data else None,
    }


@app.get("/api/incidents")
def list_incidents():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    rows = conn.execute("SELECT * FROM incidents ORDER BY priority_score DESC, id DESC").fetchall()
    conn.close()
    incidents = []
    for r in rows:
        item = dict(r)
        item["trace"] = AGENT_TRACES.get(item["id"]) or json.loads(item.get("trace_json") or "[]")
        incidents.append(item)
    alerts_10km = [
        {"incident_id": i["id"], "location": i["location_text"], "lat": i["lat"], "lon": i["lon"], "time": i["human_decided_at"]}
        for i in incidents if i["status"] == "APPROVED_EXECUTED"
    ]
    return {
        "incidents": incidents,
        "hardware": LATEST_HARDWARE_STATE,
        "crews": CREWS_STATE,
        "alerts_10km": alerts_10km,
    }


@app.post("/api/incidents/{incident_id}/decision")
def human_ok_decision(incident_id: int, req: DecisionRequest):
    decision = req.decision.strip().upper()
    if decision not in ("APPROVE", "REJECT"):
        raise HTTPException(status_code=400, detail="Decision must be APPROVE or REJECT")

    now_iso = datetime.now(timezone.utc).isoformat()
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    row = conn.execute("SELECT * FROM incidents WHERE id = ?", (incident_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="Incident not found")

    new_status = "APPROVED_EXECUTED" if decision == "APPROVE" else "REJECTED_OVERRIDE"
    conn.execute(
        "UPDATE incidents SET status = ?, human_decision = ?, human_decided_at = ? WHERE id = ?",
        (new_status, f"{decision}: {req.note}".strip(), now_iso, incident_id),
    )
    conn.commit()
    conn.close()

    esp_sent = False
    if decision == "APPROVE":
        for cr in CREWS_STATE:
            if cr["crew_id"] == row["assigned_crew"]:
                cr["status"] = "BUSY"
                cr["assigned_incident"] = incident_id
                break
        LATEST_HARDWARE_STATE["status"] = "ISOLATED_HUMAN_OK"
        LATEST_HARDWARE_STATE["curr_ma"] = 0.0
        LATEST_HARDWARE_STATE["updated_at"] = now_iso
        esp_sent = send_esp32_command("APPROVE")

    return {
        "ok": True,
        "incident_id": incident_id,
        "status": new_status,
        "esp32_command_sent": esp_sent,
        "geofence_10km_broadcast": decision == "APPROVE",
    }


@app.post("/api/hardware/telemetry")
def update_hardware_or_simulate(req: HardwareSimRequest):
    LATEST_HARDWARE_STATE.update({
        "water_cm": req.water_cm,
        "dh_dt": req.dh_dt,
        "flow_ms": req.flow_ms,
        "trapped": req.trapped,
        "bus_v": req.bus_v,
        "curr_ma": req.curr_ma,
        "status": "AWAITING_HUMAN_OK" if (req.water_cm >= 12.0 or req.dh_dt >= 2.0) else "NORMAL",
        "source": "HARDWARE_SIMULATION_MODE",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    agent_out = None
    if req.trigger_agent:
        event_text = (
            f"إنذار آلي من عقدة الهاردوير في {req.location_text}: "
            f"ارتفاع المياه {req.water_cm} سم، تسارع {req.dh_dt} سم/ث، سرعة السيل {req.flow_ms} م/ث، "
            f"وجود مركبة/محاصر={req.trapped}، فولتية الخط={req.bus_v}V."
        )
        agent_out = run_aerqon_agent(event_text=event_text, report_type="victim" if req.trapped else "flood")
        if agent_out and agent_out.get("incident_id"):
            AGENT_TRACES[agent_out["incident_id"]] = agent_out.get("trace", [])
    return {"ok": True, "hardware": LATEST_HARDWARE_STATE, "agent": agent_out}


@app.post("/api/hardware/reset")
def reset_demo_state():
    LATEST_HARDWARE_STATE.update({
        "water_cm": 0.0,
        "dh_dt": 0.0,
        "flow_ms": 0.0,
        "trapped": False,
        "bus_v": 5.0,
        "curr_ma": 120.0,
        "status": "NORMAL",
        "updated_at": datetime.now(timezone.utc).isoformat(),
    })
    for cr in CREWS_STATE:
        cr["status"] = "AVAILABLE"
        cr["assigned_incident"] = None
    esp_sent = send_esp32_command("RESET")
    return {"ok": True, "esp32_reset_sent": esp_sent}