import os
from datetime import date, timedelta
from typing import Dict, List, Tuple

import pandas as pd
import plotly.express as px
import requests
import streamlit as st

st.set_page_config(
    page_title="Weather-smart Day Planner",
    page_icon="🌤️",
    layout="wide",
    initial_sidebar_state="expanded",
)

st.markdown("""
<style>
    .main {background: #f6f8fc;}
    .block-container {padding-top: 2rem; padding-bottom: 3rem; max-width: 1250px;}
    [data-testid="stMetric"] {background: white; border: 1px solid #e8edf5; padding: 16px; border-radius: 14px;}
    .hero {padding: 1.4rem 1.6rem; border-radius: 18px; color: white;
           background: linear-gradient(115deg,#163b70,#3479b9 60%,#53b6c5);}
    .hero h1 {color:white; margin:0; font-size:2.15rem;}
    .hero p {color:#eaf5ff; margin:.35rem 0 0;}
    .small-note {color:#64748b; font-size:.88rem;}
</style>
""", unsafe_allow_html=True)

st.markdown("""
<div class="hero">
  <h1>🌤️ Weather-smart Day Planner</h1>
  <p>Plan your day around the forecast — put outdoor tasks in the best weather windows.</p>
</div>
""", unsafe_allow_html=True)

GEOCODING_URL = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"


@st.cache_data(ttl=3600, show_spinner=False)
def geocode_city(city: str) -> Dict:
    response = requests.get(
        GEOCODING_URL,
        params={"name": city, "count": 1, "language": "en", "format": "json"},
        timeout=20,
    )
    response.raise_for_status()
    results = response.json().get("results", [])
    if not results:
        raise ValueError(f"No location found for '{city}'. Check the spelling and try again.")
    return results[0]


@st.cache_data(ttl=1800, show_spinner=False)
def get_forecast(latitude: float, longitude: float) -> pd.DataFrame:
    response = requests.get(
        FORECAST_URL,
        params={
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "temperature_2m,apparent_temperature,precipitation_probability,precipitation,weather_code",
            "forecast_days": 7,
            "timezone": "auto",
        },
        timeout=30,
    )
    response.raise_for_status()
    hourly = response.json()["hourly"]
    return pd.DataFrame({
        "time": pd.to_datetime(hourly["time"]),
        "temperature": hourly["temperature_2m"],
        "feels_like": hourly["apparent_temperature"],
        "rain_probability": hourly["precipitation_probability"],
        "precipitation": hourly["precipitation"],
        "weather_code": hourly["weather_code"],
    })


def weather_label(code: int) -> str:
    if code == 0: return "Clear"
    if code in (1, 2): return "Mostly clear"
    if code == 3: return "Cloudy"
    if code in (45, 48): return "Fog"
    if code in (51, 53, 55, 56, 57): return "Drizzle"
    if code in (61, 63, 65, 66, 67): return "Rain"
    if code in (71, 73, 75, 77): return "Snow"
    if code in (80, 81, 82): return "Rain showers"
    if code in (85, 86): return "Snow showers"
    if code in (95, 96, 99): return "Thunderstorm"
    return "Variable"


def add_task(name: str, kind: str, duration: int, priority: str):
    if name.strip():
        st.session_state.tasks.append({
            "name": name.strip(), "kind": kind, "duration": int(duration), "priority": priority
        })


def schedule_tasks(day_df: pd.DataFrame, tasks: List[Dict]) -> Tuple[List[Dict], List[Dict]]:
    """Allocate tasks to hourly slots. Outdoor tasks prefer dry, comfortable hours."""
    work = day_df.copy().reset_index(drop=True)
    work["hour"] = work["time"].dt.hour
    # Daylight / practical planning window. Forecast is hourly.
    candidates = work[(work["hour"] >= 6) & (work["hour"] < 22)].copy()
    available = set(candidates.index.tolist())
    scheduled, unscheduled = [], []

    priority_rank = {"High": 0, "Medium": 1, "Low": 2}
    ordered = sorted(tasks, key=lambda t: (t["kind"] != "Outdoor", priority_rank[t["priority"]]))

    for task in ordered:
        length = task["duration"]
        possible = []
        indices = sorted(available)
        for start in indices:
            block = list(range(start, start + length))
            if len(block) != length or not all(i in available for i in block):
                continue
            chunk = work.loc[block]
            # Outdoor: avoid rain and extreme heat. Indoor: prefer the worst outdoor weather.
            rain = chunk["rain_probability"].mean()
            heat = (chunk["temperature"].clip(lower=30) - 30).mean()
            temp_comfort = abs(chunk["temperature"].mean() - 22)
            if task["kind"] == "Outdoor":
                score = rain * 2.2 + heat * 5 + temp_comfort * 0.35
            else:
                score = (100 - rain) * -0.25 + (rain * 0.15) + heat * -0.3
                # Indoor tasks fill less desirable outdoor slots.
            possible.append((score, start, block))
        if not possible:
            unscheduled.append(task)
            continue
        _, start, block = min(possible, key=lambda item: item[0])
        for i in block:
            available.remove(i)
        chunk = work.loc[block]
        scheduled.append({
            "Task": task["name"],
            "Type": task["kind"],
            "Start": chunk.iloc[0]["time"],
            "End": chunk.iloc[-1]["time"] + pd.Timedelta(hours=1),
            "Hours": length,
            "Avg temp (°C)": round(chunk["temperature"].mean(), 1),
            "Rain chance": round(chunk["rain_probability"].mean()),
            "Priority": task["priority"],
        })

    return scheduled, unscheduled


def gemini_summary(api_key: str, city: str, plan: List[Dict], warnings: List[str]) -> str:
    if not api_key:
        raise ValueError("Add a Gemini API key to use the AI summary.")
    prompt = (
        f"Write a friendly, concise day-plan summary for {city}. "
        f"Explain the schedule and weather precautions. Schedule: {plan}. "
        f"Weather warnings: {warnings}. Use a warm, practical tone."
    )
    url = "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    response = requests.post(
        url,
        params={"key": api_key},
        json={"contents": [{"parts": [{"text": prompt}]}]},
        timeout=30,
    )
    response.raise_for_status()
    data = response.json()
    return data["candidates"][0]["content"]["parts"][0]["text"]


# Sidebar: city, date and tasks
with st.sidebar:
    st.header("📍 Location & date")
    city = st.text_input("Enter a city", value="Hyderabad")
    selected_date = st.date_input(
        "Planning date", value=date.today(), min_value=date.today(),
        max_value=date.today() + timedelta(days=6)
    )
    st.caption("Forecasts are provided by the free Open-Meteo API.")

    st.divider()
    st.header("➕ Add your tasks")
    with st.form("task_form", clear_on_submit=True):
        task_name = st.text_input("Task name", placeholder="e.g. Go for a walk")
        task_kind = st.selectbox("Task type", ["Outdoor", "Indoor"])
        duration = st.selectbox("Duration (hours)", [1, 2, 3, 4], index=0)
        priority = st.selectbox("Priority", ["High", "Medium", "Low"], index=1)
        submitted = st.form_submit_button("Add task", use_container_width=True)
        if submitted:
            if task_name.strip():
                add_task(task_name, task_kind, duration, priority)
                st.success("Task added.")
            else:
                st.warning("Please enter a task name.")

    if "tasks" not in st.session_state:
        st.session_state.tasks = []
    if st.button("Load example tasks", use_container_width=True):
        st.session_state.tasks = [
            {"name": "Morning walk", "kind": "Outdoor", "duration": 1, "priority": "Medium"},
            {"name": "Buy groceries", "kind": "Outdoor", "duration": 2, "priority": "High"},
            {"name": "Study / focused work", "kind": "Indoor", "duration": 2, "priority": "High"},
            {"name": "Clean the room", "kind": "Indoor", "duration": 1, "priority": "Low"},
        ]
        st.rerun()

    st.divider()
    st.header("✨ Optional AI summary")
    gemini_key = st.text_input(
        "Gemini API key", type="password",
        help="Optional. The planner works without a key; a key is only used when you click Generate AI summary."
    )
    st.caption("Get a key from Google AI Studio. Your key is used only for the summary request.")


if "tasks" not in st.session_state:
    st.session_state.tasks = []

left, right = st.columns([1.3, 1])
with left:
    st.subheader("Your task list")
with right:
    if st.session_state.tasks and st.button("Clear all tasks", use_container_width=True):
        st.session_state.tasks = []
        st.rerun()

if st.session_state.tasks:
    task_df = pd.DataFrame(st.session_state.tasks)
    task_df.columns = ["Task", "Type", "Hours", "Priority"]
    st.dataframe(task_df, use_container_width=True, hide_index=True)
else:
    st.info("Add your tasks in the sidebar, or load the example tasks to try the planner.")

if st.button("🌦️ Build my weather-smart plan", type="primary", use_container_width=True):
    if not city.strip():
        st.error("Please enter a city.")
    elif not st.session_state.tasks:
        st.error("Add at least one task before building your plan.")
    else:
        try:
            with st.spinner(f"Finding {city} and loading the forecast..."):
                location = geocode_city(city.strip())
                forecast = get_forecast(location["latitude"], location["longitude"])
            day_df = forecast[forecast["time"].dt.date == selected_date].copy()
            if day_df.empty:
                st.error("No hourly forecast is available for that date. Choose another date.")
            else:
                scheduled, unscheduled = schedule_tasks(day_df, st.session_state.tasks)
                st.session_state.last_plan = {
                    "city": city.strip(), "location": location, "date": selected_date,
                    "forecast": day_df, "scheduled": scheduled, "unscheduled": unscheduled,
                }
        except requests.RequestException as exc:
            st.error(f"Could not reach the weather service: {exc}")
        except (ValueError, KeyError) as exc:
            st.error(str(exc))

if "last_plan" in st.session_state:
    result = st.session_state.last_plan
    if result["date"] != selected_date or result["city"].lower() != city.strip().lower():
        st.warning("Your inputs changed. Click **Build my weather-smart plan** to refresh the plan.")
    else:
        day_df = result["forecast"]
        scheduled = result["scheduled"]
        unscheduled = result["unscheduled"]
        loc = result["location"]
        st.divider()
        st.subheader(f"📍 {loc.get('name', city)}, {loc.get('admin1', '')} · {selected_date.strftime('%A, %d %B')}")
        st.caption(f"Coordinates: {loc['latitude']:.3f}, {loc['longitude']:.3f} · Local time zone: {loc.get('timezone', 'local')}")

        c1, c2, c3 = st.columns(3)
        c1.metric("Forecast high", f"{day_df['temperature'].max():.1f} °C")
        c2.metric("Forecast low", f"{day_df['temperature'].min():.1f} °C")
        c3.metric("Peak rain chance", f"{day_df['rain_probability'].max():.0f}%")

        warnings = []
        if (day_df["temperature"] >= 35).any():
            warnings.append("Heat alert: temperatures reach 35°C or higher. Drink water, seek shade and avoid strenuous outdoor activity.")
        if ((day_df["rain_probability"] >= 60) | (day_df["precipitation"] >= 1)).any():
            warnings.append("Rain alert: rain is likely during some hours. Carry an umbrella and check the hourly forecast before leaving.")
        if (day_df["weather_code"].isin([95, 96, 99])).any():
            warnings.append("Thunderstorm signal in the forecast. Avoid exposed outdoor areas during storms.")
        if warnings:
            st.subheader("⚠️ Weather warnings")
            for warning in warnings:
                st.warning(warning)
        else:
            st.success("No major heat or heavy-rain warning detected for this forecast.")

        st.subheader("🗓️ Suggested schedule")
        if scheduled:
            display = pd.DataFrame(scheduled).copy()
            display["Time"] = display.apply(
                lambda r: f"{r['Start'].strftime('%I:%M %p')} – {r['End'].strftime('%I:%M %p')}", axis=1
            )
            st.dataframe(
                display[["Time", "Task", "Type", "Hours", "Avg temp (°C)", "Rain chance", "Priority"]],
                use_container_width=True, hide_index=True
            )
        if unscheduled:
            st.warning("Not enough free hours in the 6 AM–10 PM planning window for: " +
                       ", ".join(t["name"] for t in unscheduled) +
                       ". Reduce task durations or remove a task.")

        st.subheader("📈 Hourly weather & task timeline")
        chart_df = day_df.copy()
        chart_df["Hour"] = chart_df["time"].dt.strftime("%I %p")
        fig = px.line(
            chart_df, x="time", y="temperature", markers=True,
            labels={"time": "Local time", "temperature": "Temperature (°C)"},
            title="Hourly temperature"
        )
        fig.add_bar(x=chart_df["time"], y=chart_df["rain_probability"],
                    name="Rain probability (%)", opacity=0.25, yaxis="y2")
        fig.update_layout(
            hovermode="x unified",
            yaxis=dict(title="Temperature (°C)"),
            yaxis2=dict(title="Rain probability (%)", overlaying="y", side="right", range=[0, 100]),
            legend=dict(orientation="h", y=1.12),
            margin=dict(l=10, r=10, t=65, b=10),
        )
        st.plotly_chart(fig, use_container_width=True)

        if scheduled:
            timeline = pd.DataFrame(scheduled)
            timeline["Start label"] = timeline["Start"].dt.strftime("%I:%M %p")
            timeline["Duration"] = timeline["Hours"]
            timeline["Task label"] = timeline["Task"] + " · " + timeline["Type"]
            task_fig = px.timeline(
                timeline, x_start="Start", x_end="End", y="Task label",
                color="Type", hover_data=["Priority", "Avg temp (°C)", "Rain chance"],
                title="When each task is scheduled"
            )
            task_fig.update_yaxes(autorange="reversed", title="")
            task_fig.update_layout(margin=dict(l=10, r=10, t=55, b=10), xaxis_title="Local time")
            st.plotly_chart(task_fig, use_container_width=True)

        st.subheader("🤖 Friendly plan summary")
        default_summary = (
            f"Your {selected_date.strftime('%A')} in {loc.get('name', city)} is planned around the hourly forecast. "
            + ("Outdoor tasks are placed in the most suitable available weather windows. " if scheduled else "")
            + ("Keep an eye on the weather alerts above and adjust outdoor plans if conditions change. " if warnings else "The forecast has no major heat or heavy-rain alert. ")
            + (f"You have {len(scheduled)} task(s) scheduled." if scheduled else "No tasks could be scheduled.")
        )
        st.write(default_summary)
        if st.button("✨ Generate AI summary with Gemini"):
            try:
                with st.spinner("Asking Gemini to write your summary..."):
                    ai_text = gemini_summary(gemini_key, city, scheduled, warnings)
                st.session_state.ai_summary = ai_text
            except Exception as exc:
                st.error(f"AI summary unavailable: {exc}")
        if st.session_state.get("ai_summary"):
            st.info(st.session_state.ai_summary)

st.divider()
st.markdown(
    '<p class="small-note">Weather data: Open-Meteo · This planner is a scheduling aid, not an official severe-weather warning service. '
    'Forecasts can change, so check local alerts before outdoor activities.</p>',
    unsafe_allow_html=True
)
