# AERQON JO — Autonomous Flood Emergency AI Agent & Field Node
**Team NEXORA** (`RC2-N5ZZBPZA`) | **RoboCraft 2.0.0 — Track 05: Emergency & Crisis (Floods)**  
*Strictly Civil & Humanitarian Emergency Response System — Zero PII — Zero Hardcoded API Keys*

---

## 1. Overview
**AERQON JO** is an end-to-end civil emergency response MVP designed to cut flash-flood response times in Jordan. It combines an autonomous **Gemini AI Agent** (FastAPI) with real external APIs, an evidence-based citizen first-aid portal, a **Human-in-the-Loop (`Human OK`)** Civil Defense command dashboard, a **3D Drone & Weather Digital Twin** (Streamlit/PyDeck), and a live **ESP32 Field Node** for physical electrical isolation and flood-gate actuation.

### System Modules
| Module | Path / Entry Point | Purpose |
| :--- | :--- | :--- |
| **Core AI Agent & API** | `main.py`, `agent.py`, `tools.py` | FastAPI backend, `gemini-3.5-flash-lite` autonomous Function Calling loop (with 3× retry), SQLite persistence (`aerqon.db`), and thread-safe USB serial bridge to ESP32. |
| **Citizen Portal** | `/citizen` (`static/citizen.html`) | Mobile-friendly Light UI for Flood/Victim reporting (GPS + optional field/thermal image), immediate evidence-based First-Aid Protocols (AHA/IFRC/OSHA/WHO/FEMA), and live 10 km geofence alerts. |
| **Operations Dashboard** | `/ops` (`static/ops.html`) | Dark Command UI with 2D/Satellite Leaflet map, 10 km hazard circles, 5-waypoint drone paths, live **Agent Tool Trace**, Crew 1/Crew 2 SOP dispatch, and the mandatory **`Human OK`** gate. |
| **3D Drone Digital Twin** | `drone_sim.py` | Interactive 2D/Satellite/3D PyDeck drone survey & weather simulator connected live to `aerqon.db` + `Open-Meteo`. |
| **Field Node Firmware** | `hardware/AERQON_FieldNode.ino` | ESP32 firmware streaming live JSON telemetry (`HC-SR04`, `INA219`, `DHT11`, `HW-201 IR`, `B50K`, `OLED SSD1306`) and executing `APPROVE` (Active-LOW Relay cutoff + `SG90` gate close + Alarm) and `RESET`. |
| **Synthetic Dataset & Samples** | `data/`, `samples/` | 200 synthetic flood scenarios (global guidelines, zero PII) and 4 thermal test images (3 victim scenes + 1 negative roof-moisture control test). |

---

## 2. Autonomous Agent & Real External Tools
Upon receiving any citizen report or field-node trigger, `agent.py` runs an autonomous tool-calling loop executing **real external calls** (no mocked/hardcoded returns):
1. **Geocoding (`OpenStreetMap Nominatim` API)** — Resolves Arabic/English location descriptions to real `(lat, lon)` coordinates.
2. **Live Weather (`Open-Meteo` API)** — Fetches real-time rainfall, wind speed, and temperature for the exact incident coordinates.
3. **Priority, Drift & 5-Waypoint Calculator (`tools.py`)** — Computes weighted priority (`Score = 0.35*H + 0.25*C + 0.20*E + 0.10*W + 0.10*D`, `P1–P4`), generates a 5-waypoint aerial survey route, and applies real Civil Defense Crew 1 / Crew 2 dispatch SOP.
4. **Incident Persistence (`SQLite — aerqon.db`)** — Logs every incident, reasoning trace, and `Human OK` audit decision.
5. **Hardware Telemetry & Actuation (`ESP32` via `pyserial` / Simulation Fallback)** — Reads live field-node sensor state and executes physical relay/servo isolation **only after explicit `Human OK` approval**.

---

## 3. Quick Start (Run Locally in 3 Minutes)

### Prerequisites
- Python **3.10+** (tested on Python 3.12)
- A free Google Gemini API key from [Google AI Studio](https://aistudio.google.com/apikey)

### Setup & Run
```bash
# 1. Clone the repository
git clone <YOUR_GITHUB_REPO_URL>
cd aerqon-jo-agent

# 2. Install dependencies
python -m pip install -r requirements.txt

# 3. Create your local .env file from the template
# Windows (PowerShell):
copy .env.example .env
# macOS / Linux:
cp .env.example .env