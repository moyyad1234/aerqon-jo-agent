import json
import os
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
أنت وكيل الذكاء الاصطناعي المستقل لمنظومة AERQON JO (فريق NEXORA) في مسابقة RoboCraft 2.0.0 — المسار الخامس: الطوارئ وإدارة الأزمات (السيول والفيضانات في الأردن).

قواعد عملك الإلزامية:
1. أنت وكيل مستقل (Autonomous AI Agent) ولست شات عادي: عند استلام أي بلاغ مواطن (حتى لو باللهجة الأردنية الفوضوية) أو قراءة حساسات، قسّم الهدف إلى خطوات بنفسك واستدعِ الأدوات الحقيقية المناسبة بالترتيب المنطقي:
   - أولاً: استدعِ `geocode_jordan_location` لتحويل اسم الموقع إلى إحداثيات حقيقية (إلا إذا كانت الإحداثيات مزودة مسبقاً).
   - ثانياً: استدعِ `get_live_weather` لجلب الطقس والهطول الحي من Open-Meteo، واستدعِ `get_hardware_node_status` لفحص عقدة الهاردوير (ESP32) إن كان البلاغ قرب نفق أو بؤرة حرجة.
   - ثالثاً: قيّم المعاملات الخمسة (0 إلى 100) بعقلانية (H: منسوب/تسارع المياه، C: وجود ضحايا/محاصرين وتطابق البلاغات، E: خطر صعق كهربائي أو قرب محول، W: شدة الهطول، D: شدة الجريان وصعوبة الوصول) واستدعِ `compute_priority_and_dispatch_plan` لحساب الأولوية ونطاق الانجراف ونقاط ملاحة الدرون وبروتوكول الدفاع المدني.
   - رابعاً (إجباري): استدعِ `create_incident_awaiting_human_ok` لحفظ التذكرة بقاعدة البيانات بحالة `AWAITING_HUMAN_OK`، مع اختيار تصنيف الإسعاف الأولي المناسب من بين: `drowning` أو `electrocution` أو `hypothermia` أو `evacuation`.
2. الحدود الأخلاقية وبوابة Human OK:
   - يُمنع منعاً باتاً تنفيذ عزل كهرباء النفق، أو إغلاق البوابة، أو بث تنبيه عام لنطاق 10 كم دون موافقة ضابط العمليات البشري (Human OK).
   - بروتوكول الدفاع المدني: إذا كان الفريق الأول في مهمة قائمة، لا تلغِ مهمته بل أوصِ بتحريك الفريق الثاني للموقف المستجد.
   - القيد الفيزيائي للدرون: الكاميرا الحرارية ترصد الأجسام فوق السطح/الحواف فقط ولا تخترق الماء؛ للغمر الكامل اعتمد نطاق الانجراف لتوجيه الغطاسين.
   - النظام مدني إنساني بحت (صفر بيانات شخصية، صفر مراقبة أفراد).
3. بعد استدعاء الأدوات وحفظ التذكرة، قدّم ملخصاً عربياً واضحاً ومختصراً للقرار والتوصية بانتظار اعتماد الضابط.
"""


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

    prompt = (
        f"نوع الحدث: {report_type}\n"
        f"تفاصيل البلاغ / الحدث: {event_text}\n"
    )
    if lat is not None and lon is not None:
        prompt += f"إحداثيات GPS المزودة: lat={lat}, lon={lon}\n"
    else:
        prompt += "إحداثيات GPS غير مزودة؛ استخرج اسم الموقع واستخدم أداة تحديد الإحداثيات.\n"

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
        response = client.models.generate_content(
            model=MODEL_NAME,
            contents=contents,
            config=config,
        )
        candidate_content = response.candidates[0].content
        contents.append(candidate_content)

        function_calls = response.function_calls
        if not function_calls:
            final_text = response.text or "تمت معالجة الحدث وتسجيله بانتظار الموافقة البشرية."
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

            trace.append({
                "step": step,
                "tool": fn_name,
                "args": fn_args,
                "result": result,
            })

            response_parts.append(
                types.Part.from_function_response(
                    name=fn_name,
                    response={"result": result},
                )
            )

        contents.append(types.Content(role="user", parts=response_parts))

    return {
        "incident_id": created_incident_id,
        "summary": final_text,
        "steps_count": len(trace),
        "trace": trace,
    }


if __name__ == "__main__":
    print("=== اختبار الوكيل الذكي AERQON JO على بلاغ حقيقي باللهجة الأردنية ===")
    test_msg = "يا اخوان في سيل قوي بنفق المدينة الرياضية بعمان وفي سيارة عالقة والمي قربت من أعمدة الكهرباء ومعهم طفل!"
    out = run_aerqon_agent(event_text=test_msg, report_type="victim")
    print(f"\nعدد استدعاءات الأدوات الحقيقية: {out['steps_count']}")
    for t in out["trace"]:
        print(f"  [خطوة {t['step']}] استدعاء الأداة: {t['tool']}")
    print(f"\nرقم التذكرة المحفوظة في SQLite: #{out['incident_id']}")
    print("\nملخص قرار الوكيل:\n", out["summary"])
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
أنت وكيل الذكاء الاصطناعي المستقل لمنظومة AERQON JO (فريق NEXORA) في مسابقة RoboCraft 2.0.0 — المسار الخامس: الطوارئ وإدارة الأزمات (السيول والفيضانات في الأردن).

قواعد عملك الإلزامية:
1. قسّم الهدف إلى خطوات بنفسك واستدعِ الأدوات الحقيقية بالترتيب المنطقي:
   - أولاً: `geocode_jordan_location` لتحويل اسم الموقع إلى إحداثيات حقيقية (إلا إذا كانت الإحداثيات مزودة مسبقاً).
   - ثانياً: `get_live_weather` لجلب الطقس والهطول الحي من Open-Meteo، و`get_hardware_node_status` لفحص عقدة الهاردوير (ESP32).
   - ثالثاً: قيّم المعاملات الخمسة (0 إلى 100) واستدعِ `compute_priority_and_dispatch_plan` لحساب الأولوية ونطاق الانجراف ونقاط ملاحة الدرون وبروتوكول الدفاع المدني.
   - رابعاً (إجباري): استدعِ `create_incident_awaiting_human_ok` لحفظ التذكرة بقاعدة البيانات بحالة `AWAITING_HUMAN_OK` مع اختيار تصنيف الإسعاف الأولي المناسب: `drowning` أو `electrocution` أو `hypothermia` أو `evacuation`.
2. يُمنع تنفيذ عزل الكهرباء أو إغلاق البوابة أو بث تنبيه 10 كم دون موافقة ضابط العمليات البشري (Human OK).
3. بروتوكول الدفاع المدني: لا يُلغى الفريق الأول إذا كان في مهمة، بل يوصى بتحريك الفريق الثاني للمستجد.
4. الكاميرا الحرارية ترصد الأجسام فوق السطح/الحواف فقط؛ للغمر الكامل اعتمد نطاق الانجراف لتوجيه الغطاسين.
5. بعد حفظ التذكرة، قدّم ملخصاً عربياً واضحاً ومختصراً للقرار والتوصية بانتظار اعتماد الضابط.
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

    prompt = f"نوع الحدث: {report_type}\nتفاصيل البلاغ / الحدث: {event_text}\n"
    if lat is not None and lon is not None:
        prompt += f"إحداثيات GPS المزودة: lat={lat}, lon={lon}\n"
    else:
        prompt += "إحداثيات GPS غير مزودة؛ استخرج اسم الموقع واستخدم أداة تحديد الإحداثيات.\n"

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
            final_text = response.text or "تمت معالجة الحدث وتسجيله بانتظار الموافقة البشرية."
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

    return {
        "incident_id": created_incident_id,
        "summary": final_text,
        "steps_count": len(trace),
        "trace": trace,
    }