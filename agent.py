import os
import time
from typing import Any, Dict, List, Optional
from dotenv import load_dotenv
from google import genai
from google.genai import types

from tools import (
    compute_priority_and_dispatch_plan,
    create_incident_awaiting_human_ok,
    geocode_jordan_location,
    get_hardware_node_status,
    get_live_weather,
    save_incident_trace,
)

load_dotenv()

MODEL_NAME = "gemini-3.5-flash-lite"

TOOL_MAP = {
    "geocode_jordan_location": geocode_jordan_location,
    "get_live_weather": get_live_weather,
    "get_hardware_node_status": get_hardware_node_status,
    "compute_priority_and_dispatch_plan": compute_priority_and_dispatch_plan,
    "create_incident_awaiting_human_ok": create_incident_awaiting_human_ok,
}

SYSTEM_INSTRUCTION = """
أنت وكيل الذكاء الاصطناعي المستقل لمنظومة AERQON JO (رمز التسجيل: RC2-N5ZZBPZA) في مسابقة RoboCraft 2.0.0 — المسار الخامس: الطوارئ وإدارة الأزمات (السيول والفيضانات والإنقاذ المائي في الأردن).

قواعد عملك الإلزامية:
0. قاعدة تصفية النطاق (مهم جداً — منع البلاغات الكاذبة أو خارج النطاق):
  - إذا كان النص المرسل واضحاً أنه مزحة، دردشة عامة، سؤال غير طارئ (مثل وصفة طعام أو واجب جامعي)، أو طارئ غير مرتبط بالسيول/الفيضانات/الأمطار/الإنقاذ المائي/الصعق الكهربائي المائي (مثل حريق مطبخ أو حادث سير جاف):
    * لا تستدعِ `create_incident_awaiting_human_ok` أبداً ولا تفتح تذكرة إنذار!
    * أجب باختصار ولباقة أن منظومة AERQON JO مخصصة حصراً لطوارئ السيول والفيضانات والإنقاذ المائي، وفي حالات الطوارئ الأخرى يُرجى الاتصال الفوري بالرقم الموحد 911.
1. عند استلام بلاغ حقيقي متعلق بسيول/فيضانات/محاصرين بالمياه (بالعربية الفصحى أو اللهجة الأردنية أو الإنجليزية)، قسّم الهدف إلى خطوات واستدعِ الأدوات الحقيقية بالترتيب:
  - أولاً: استدعِ `geocode_jordan_location` لتحويل اسم الموقع إلى إحداثيات حقيقية (إلا إذا كانت الإحداثيات مزودة مسبقاً). إذا كان الموقع غامضاً بلا مدينة أو معلم واضح (مثل "جنب الدوار")، وضّح في `location_text` عبارة "(موقع غير دقيق — يتطلب تأكيد هاتفي)".
  - ثانياً: استدعِ `get_live_weather` لجلب الطقس والهطول الحي من Open-Meteo، و`get_hardware_node_status` لفحص عقدة الهاردوير (ESP32).
  - ثالثاً: إذا أُرفقت صورة (خصوصاً صورة حرارية)، افحصها بدقة: إذا أظهرت بصمة حرارية لأشخاص/ضحايا ارفع `victim_and_corroboration_0_100`، أما إذا كانت صورة سلبية لا تحتوي أشخاصاً (مثل رطوبة سطح أو أرض فارغة) فاذكر صراحةً "لا توجد بصمة حرارية لضحايا في الصورة" واجعل `victim_and_corroboration_0_100` منخفضاً (<= 15).
  - رابعاً: استدعِ `compute_priority_and_dispatch_plan` لحساب الأولوية (P1-P4) ونطاق الانجراف ونقاط ملاحة الدرون الـ 5 وبروتوكول الدفاع المدني.
  - خامساً: استدعِ `create_incident_awaiting_human_ok` لحفظ التذكرة بقاعدة البيانات بحالة `AWAITING_HUMAN_OK` مع اختيار تصنيف الإسعاف الأولي المناسب: `drowning` أو `electrocution` أو `hypothermia` أو `evacuation`.
2. الحدود الأخلاقية وبوابة Human OK:
  - يُمنع تنفيذ عزل الكهرباء أو إغلاق البوابة أو بث تنبيه 10 كم دون موافقة ضابط العمليات البشري (Human OK).
  - بروتوكول الدفاع المدني: لا يُلغى الفريق الأول إذا كان في مهمة، بل يوصى بتحريك الفريق الثاني للمستجد.
  - القيد الفيزيائي للدرون: الكاميرا الحرارية ترصد الأجسام فوق السطح/الحواف فقط ولا تخترق الماء؛ للغمر الكامل اعتمد نطاق الانجراف لتوجيه الغطاسين.
  - النظام مدني إنساني بحت (صفر بيانات شخصية، صفر مراقبة أفراد).
3. أجب بنفس لغة البلاغ (عربي أو إنجليزي) بملخص واضح ومختصر للقرار والتوصية بانتظار اعتماد الضابط.
"""


def _call_with_retry(client: genai.Client, contents: List[types.Content], config: types.GenerateContentConfig):
    last_err = None
    for attempt in range(3):
        try:
            return client.models.generate_content(model=MODEL_NAME, contents=contents, config=config)
        except Exception as e:
            last_err = e
            if attempt < 2:
                time.sleep(2 * (attempt + 1))
    raise last_err


def run_aerqon_agent(
    event_text: str,
    report_type: str = "flood",
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    image_bytes: Optional[bytes] = None,
    image_mime: Optional[str] = None,
) -> Dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY غير موجود في ملف .env")

    client = genai.Client(api_key=api_key)

    prompt = f"نوع الحدث المحدد من المستخدم: {report_type}\nتفاصيل البلاغ / الحدث: {event_text}\n"
    if lat is not None and lon is not None:
        prompt += f"إحداثيات GPS المزودة: lat={lat}, lon={lon}\n"
    else:
        prompt += "إحداثيات GPS غير مزودة؛ استخرج اسم الموقع واستخدم أداة تحديد الإحداثيات إن كان البلاغ ضمن نطاق السيول.\n"

    user_parts: List[Any] = [types.Part.from_text(text=prompt)]
    if image_bytes and image_mime:
        user_parts.append(types.Part.from_bytes(data=image_bytes, mime_type=image_mime))

    contents: List[types.Content] = [types.Content(role="user", parts=user_parts)]
    trace: List[Dict[str, Any]] = []
    created_incident_id: Optional[int] = None

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM_INSTRUCTION,
        tools=list(TOOL_MAP.values()),
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.2,
    )

    final_text = ""
    for step in range(1, 9):
        try:
            response = _call_with_retry(client, contents, config)
        except Exception:
            if created_incident_id is not None:
                final_text = f"تم تحليل البلاغ واستدعاء الأدوات الحقيقية وحفظ التذكرة #{created_incident_id} بانتظار موافقة ضابط العمليات (Human OK)."
                break
            raise

        candidate_content = response.candidates[0].content
        contents.append(candidate_content)

        function_calls = response.function_calls
        if not function_calls:
            final_text = response.text or "تمت معالجة الحدث بنجاح."
            break

        response_parts: List[types.Part] = []
        for fc in function_calls:
            fn_name = fc.name
            fn_args = dict(fc.args or {})
            if fn_name in TOOL_MAP:
                try:
                    result = TOOL_MAP[fn_name](**fn_args)
                except Exception as exc:
                    result = {"error": str(exc)}
            else:
                result = {"error": f"Unknown tool: {fn_name}"}

            if fn_name == "create_incident_awaiting_human_ok" and isinstance(result, dict):
                created_incident_id = result.get("incident_id")

            trace.append({"step": step, "tool": fn_name, "args": fn_args, "result": result})
            response_parts.append(types.Part.from_function_response(name=fn_name, response={"result": result}))

        contents.append(types.Content(role="user", parts=response_parts))

    if created_incident_id is not None:
        save_incident_trace(created_incident_id, trace)

    return {
        "incident_id": created_incident_id,
        "summary": final_text,
        "steps_count": len(trace),
        "trace": trace,
    }