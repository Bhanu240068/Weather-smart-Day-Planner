# Weather-smart Day Planner

A Python + Streamlit project that schedules indoor and outdoor tasks around hourly weather forecasts.

## Features
- Enter a city and planning date.
- Finds city coordinates with the Open-Meteo Geocoding API.
- Retrieves hourly temperature, apparent temperature, precipitation and rain probability.
- Schedules outdoor tasks in the most suitable available weather windows and fills remaining slots with indoor tasks.
- Shows heat, rain and thunderstorm warnings.
- Displays hourly weather and task timeline charts.
- Includes a friendly built-in summary and an optional Gemini-powered summary.

## Run locally

1. Install Python 3.10 or newer.
2. Open a terminal in this project folder.
3. Create and activate a virtual environment (recommended):

   Windows:
   ```powershell
   py -m venv .venv
   .venv\Scripts\activate
   ```

   macOS/Linux:
   ```bash
   python -m venv .venv
   source .venv/bin/activate
   ```

4. Install dependencies:
   ```bash
   pip install -r requirements.txt
   ```

5. Start Streamlit:
   ```bash
   streamlit run app.py
   ```

Streamlit will print a local URL (usually http://localhost:8501). Open it in your browser.

## Gemini summary (optional)
The app works without Gemini. To enable AI-generated summaries, enter a Gemini API key in the sidebar and click **Generate AI summary with Gemini**. The key is sent to Google's Gemini API only when you request the summary. You can get a key from Google AI Studio.

## Data and limitations
- Weather and geocoding use the free Open-Meteo APIs; no weather API key is required.
- The forecast supports up to 7 days, depending on API availability.
- The scheduler uses hourly blocks in a 6 AM–10 PM planning window. Each task duration is a whole number of hours.
- It is a planning aid, not an official severe-weather alert service.
