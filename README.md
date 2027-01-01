# AQI Bot

Python command-line tool-calling assistant (`aqi_bot.py`) that fetches live Air Quality Index (AQI) data for cities, with fallback support for smaller towns and regional lookups.

## How It Works
- **LLM & Tool Calling:** Uses the OpenAI-compatible SDK with Groq Cloud (`openai/gpt-oss-120b`) and bounded tool-calling rounds.
- **Primary Source:** Queries WAQI / AQICN ground-station feeds via `get_city_aqi`, with keyword search fallback when an exact station slug misses.
- **Fallback Source:** Uses Open-Meteo geocoding and air-quality models when smaller cities lack direct station matches (for example, Junagadh, Rajkot, Mehsana, Keshod, or Vadodara/Baroda variants).

## Project Structure
- `aqi_bot.py` — Main assistant logic, tool definitions, fallback chain, and response formatting.
- `requirement.txt` — Python dependencies.
- `.gitignore` — Excludes `.env`, `venv/`, and cache artifacts.
- `LICENSE` — MIT License.

## Setup & Usage
1. Create/activate a Python environment (or install into your target Python 3.12 environment) and install dependencies:
   ```bash
   pip install -r requirement.txt
