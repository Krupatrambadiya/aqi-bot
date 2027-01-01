import json
import os
from urllib.parse import quote
import requests
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    api_key=os.getenv("GROQ_API_KEY"),
    base_url="https://api.groq.com/openai/v1",
)
MODEL = "openai/gpt-oss-120b"
AQICN_TOKEN = os.getenv("AQICN_TOKEN")
HEADERS = {"User-Agent": "aqi-bot/1.0"}

def _pick_station(results, city_query):
    q = city_query.strip().lower()
    tokens = [t for t in q.replace(",", " ").split() if len(t) > 1]

    for item in results:
        name = ((item.get("station") or {}).get("name") or "").lower()
        if q and q in name and item.get("uid"):
            return item, True

    if tokens:
        for item in results:
            name = ((item.get("station") or {}).get("name") or "").lower()
            if all(tok in name for tok in tokens) and item.get("uid"):
                return item, True

    for item in results:
        if item.get("uid"):
            return item, False

    return None, False

def _geocode_city(city_name):
    resp = requests.get(
        "https://geocoding-api.open-meteo.com/v1/search",
        params={"name": city_name, "count": 5, "language": "en", "format": "json"},
        headers=HEADERS,
        timeout=10,
    )
    resp.raise_for_status()
    results = resp.json().get("results") or []
    if not results:
        return None, None, None

    # Prefer a match in India if present, otherwise take the top geocoded match
    top = next((r for r in results if r.get("country_code") == "IN"), results[0])
    label = ", ".join(
        p for p in [top.get("name"), top.get("admin1"), top.get("country")] if p
    )
    return top.get("latitude"), top.get("longitude"), label

def _open_meteo_fallback(city_query):
    lat, lon, resolved_label = _geocode_city(city_query)
    if lat is None or lon is None:
        return None

    resp = requests.get(
        "https://api.open-meteo.com/v1/air-quality",
        params={
            "latitude": lat,
            "longitude": lon,
            "current": "us_aqi,pm2_5,pm10",
        },
        headers=HEADERS,
        timeout=10,
    )
    resp.raise_for_status()
    current = resp.json().get("current") or {}
    if current.get("us_aqi") is None and current.get("pm2_5") is None:
        return None

    return {
        "requested_city": city_query,
        "station_name": resolved_label or city_query,
        "source": "open_meteo_model",
        "matched_via": "model_fallback",
        "exact_name_match": True,
        "aqi": current.get("us_aqi"),
        "aqi_scale": "US AQI (modeled estimate, not a WAQI ground station)",
        "pm2_5": current.get("pm2_5"),
        "pm10": current.get("pm10"),
        "updated_at": current.get("time"),
    }

def get_city_aqi(city):
    clean_city = (city or "").strip()
    if not clean_city:
        return json.dumps({"city": city, "error": "City name cannot be empty."})

    # Tier 1: WAQI ground-station lookup
    if AQICN_TOKEN:
        try:
            resp = requests.get(
                f"https://api.waqi.info/feed/{quote(clean_city)}/",
                params={"token": AQICN_TOKEN},
                headers=HEADERS,
                timeout=10,
            )
            resp.raise_for_status()
            payload = resp.json()

            matched_via = "direct_feed"
            exact_name_match = True
            candidate_station = None

            if payload.get("status") != "ok":
                search_resp = requests.get(
                    "https://api.waqi.info/search/",
                    params={"token": AQICN_TOKEN, "keyword": clean_city},
                    headers=HEADERS,
                    timeout=10,
                )
                search_resp.raise_for_status()
                results = search_resp.json().get("data") or []
                if results:
                    picked, exact_name_match = _pick_station(results, clean_city)
                    if picked and picked.get("uid"):
                        candidate_station = (picked.get("station") or {}).get("name")
                        resp = requests.get(
                            f"https://api.waqi.info/feed/@{picked['uid']}/",
                            params={"token": AQICN_TOKEN},
                            headers=HEADERS,
                            timeout=10,
                        )
                        resp.raise_for_status()
                        payload = resp.json()
                        matched_via = "search_fallback"

            if payload.get("status") == "ok":
                data = payload.get("data", {})
                city_info = data.get("city") if isinstance(data.get("city"), dict) else {}
                time_info = data.get("time") if isinstance(data.get("time"), dict) else {}
                return json.dumps({
                    "requested_city": city,
                    "station_name": city_info.get("name") or candidate_station or city,
                    "source": "waqi_station",
                    "matched_via": matched_via,
                    "exact_name_match": exact_name_match,
                    "aqi": data.get("aqi"),
                    "dominant_pollutant": data.get("dominentpol"),
                    "updated_at": time_info.get("s"),
                    "timezone_note": "Verify station local timezone; do not assume UTC unless stated.",
                })
        except (requests.RequestException, ValueError):
            pass

    try:
        modeled = _open_meteo_fallback(clean_city)
        if modeled:
            return json.dumps(modeled)
    except (requests.RequestException, ValueError) as exc:
        return json.dumps({"city": city, "error": f"Fallback API failed: {exc}"})

    return json.dumps({"city": city, "error": f"No station or model data found for {city}."})

tools = [
    {
        "type": "function",
        "function": {
            "name": "get_city_aqi",
            "description": "Look up current AQI from AQICN stations, falling back to Open-Meteo modeled AQI for smaller cities.",
            "parameters": {
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "Name of the city"}
                },
                "required": ["city"],
            },
        },
    }
]

def ask_bot(question, max_rounds=3):
    messages = [
        {
            "role": "system",
            "content": (
                "Always use get_city_aqi to check AQI. Never guess or invent AQI numbers. "
                "If source is open_meteo_model or matched_via is search_fallback or "
                "exact_name_match is false, explicitly tell the user it is a modeled "
                "estimate or fallback/nearest station rather than a direct local monitor. "
                "Keep timestamp timezone labels faithful to the tool response."
            ),
        },
        {"role": "user", "content": question},
    ]

    for _ in range(max_rounds):
        reply = client.chat.completions.create(
            model=MODEL,
            messages=messages,
            tools=tools,
            temperature=0,
        ).choices[0].message

        if not reply.tool_calls:
            return reply.content

        messages.append(reply)
        for call in reply.tool_calls:
            city = json.loads(call.function.arguments)["city"]
            result = get_city_aqi(city)
            print(f"  [Checked API] {city} -> {result}")
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": result,
            })

    final_reply = client.chat.completions.create(
        model=MODEL,
        messages=messages,
        tools=tools,
        tool_choice="none",
        temperature=0,
    ).choices[0].message
    return final_reply.content


if __name__ == "__main__":
    print("AQI Bot is ready! Type 'exit' to stop.\n")
    while True:
        user_input = input("You: ").strip()
        if user_input.lower() == "exit":
            print("Bye!")
            break
        if user_input:
            try:
                print(f"Bot: {ask_bot(user_input)}\n")
            except Exception as exc:
                print(f"Bot: [Error] {exc}\n")