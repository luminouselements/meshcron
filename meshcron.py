#!/usr/bin/python3
import requests
import meshtastic
import meshtastic.tcp_interface
import sys
import json
import logging
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
import time
import os
import errno
import argparse
import atexit
from datetime import datetime, timedelta

# Target Production Endpoint
OPENWEATHERMAP_URL = "https://api.openweathermap.org/data/2.5/weather"

# --- LOGGING SETUP ---
LOG_DIR = Path("/scripts/logs")
LOG_DIR.mkdir(parents=True, exist_ok=True)

payload_logger = logging.getLogger("mesh_weather_payloads")
payload_logger.setLevel(logging.INFO)
payload_logger.propagate = False

if not payload_logger.handlers:
    handler = TimedRotatingFileHandler(
        LOG_DIR / "weather_api_payloads.log",
        when="D",
        interval=1,
        backupCount=14,
        encoding="utf-8",
    )
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    payload_logger.addHandler(handler)

logging.basicConfig(
    filename='/scripts/logs/mesh_weather.log',
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)

# Changed from directory to a timestamped lock file
LOCK_FILE = "/scripts/logs/mesh_weather_lock.pid"
LOCK_EXPIRY_MINUTES = 5

def acquire_lock():
    # Check for existing lock file and if it has expired
    if os.path.exists(LOCK_FILE):
        try:
            lock_time_str = open(LOCK_FILE).read().strip()
            if not lock_time_str:
                logging.warning("Lock file exists but is empty. Assuming expired.")
                os.remove(LOCK_FILE)
            else:
                # Check if the lock file content is a valid timestamp
                try:
                    lock_time = datetime.fromtimestamp(float(lock_time_str))
                    if datetime.now() - lock_time > timedelta(minutes=LOCK_EXPIRY_MINUTES):
                        logging.warning("Lock file found but is expired. Overwriting lock.")
                        os.remove(LOCK_FILE)
                    else:
                        logging.warning("Another instance of the script is already running (Lock active).")
                        return False
                except ValueError:
                    logging.warning("Could not parse timestamp from lock file. Assuming expired.")
                    os.remove(LOCK_FILE)
        except Exception as e:
            logging.error(f"Error checking lock file: {e}. Attempting to proceed.")
            # If reading fails, assume it's safe to overwrite/proceed
            pass

    try:
        # Acquire lock by writing current timestamp
        with open(LOCK_FILE, 'w') as f:
            f.write(str(time.time()))
        logging.info(f"Lock successfully acquired at {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}.")
        return True
    except OSError as e:
        logging.error(f"Could not acquire lock file: {e}")
        return False

def release_lock():
    try:
        if os.path.exists(LOCK_FILE):
            os.remove(LOCK_FILE)
            logging.info("Lock released.")
    except OSError as e:
        logging.error(f"Failed to remove lock file: {e}")

def get_weather_data(city, api_key):
    parameters = {"q": city, "appid": api_key, "units": "imperial"}
    attempts = 3
    delay = 10  # Delay in seconds between retries

    for attempt in range(1, attempts + 1):
        try:
            logging.info(f"Fetching weather data (Attempt {attempt}/{attempts})...")
            response = requests.get(OPENWEATHERMAP_URL, params=parameters, timeout=7)
            response.raise_for_status()

            try:
                # Attempt to parse payload as authentic JSON
                data = response.json()
                payload_logger.info(json.dumps(data, separators=(",", ":")))
                logging.info(f"Received weather response with status code {response.status_code}")
                return data
            except requests.exceptions.JSONDecodeError:
                # Caught local gateway/interception landing page html data
                truncated_response = response.text[:100].replace('\n', ' ')
                logging.warning(f"Attempt {attempt}: API traffic intercepted by local network. Raw start: {truncated_response}")

                if attempt < attempts:
                    logging.info(f"Waiting {delay} seconds for local DNS/network gateway to settle before retry...")
                    time.sleep(delay)
                    continue
                else:
                    logging.error("API connection failed repeatedly due to network routing interception.")
                    return None

        except requests.exceptions.RequestException as e:
            logging.error(f"Outbound network gateway connection failed on attempt {attempt}: {e}")
            if attempt < attempts:
                logging.info(f"Waiting {delay} seconds before retry...")
                time.sleep(delay)
                continue
            return None
    return None

def format_weather_message(weather_data, city_name):
    try:
        # Secure structure parsing for array objects inside dictionary keys
        weather_condition = weather_data['weather'][0]
        description = weather_condition['description']
        condition_id = weather_condition.get('id')
        condition_main = weather_condition.get('main')
        main_data = weather_data['main']
        temp = main_data['temp']
        feels_like = main_data['feels_like']
        temp_min = main_data.get('temp_min')
        temp_max = main_data.get('temp_max')
        humidity = main_data['humidity']
        pressure = main_data['pressure']
        clouds = weather_data['clouds']['all']
        visibility_meters = weather_data['visibility']
        sunrise = weather_data['sys']['sunrise']
        sunset = weather_data['sys']['sunset']
        wind_speed = weather_data['wind']['speed']
        wind_direction = weather_data['wind']['deg']

        current_time = time.time()
        is_daytime = sunrise <= current_time < sunset
        day_night_icon = "🌞" if is_daytime else "🌜"
        next_event = sunset if is_daytime else sunrise
        if not is_daytime and current_time >= sunset:
            next_event += 24 * 60 * 60
        minutes_until_event = max(0, int((next_event - current_time + 59) // 60))
        hours, minutes = divmod(minutes_until_event, 60)
        event_icon = "🌇" if is_daytime else "🌅"
        event_countdown = f"{event_icon} {hours}h{minutes:02d}m"

        if clouds == 0:
            cloud_text = "☀️ Sunny" if is_daytime else "🌙 Serene"
        elif clouds < 30:
            cloud_icon = "🌤️" if is_daytime else "🌙"
            cloud_text = f"{cloud_icon} {clouds}%"
        elif clouds < 70:
            cloud_icon = "⛅" if is_daytime else "🌙"
            cloud_text = f"{cloud_icon} {clouds}%"
        else:
            cloud_icon = "☁️" if is_daytime else "🌙"
            cloud_text = f"{cloud_icon} {clouds}%"

        condition_icons = {
            2: "⛈️",
            3: "🌦️",
            5: "🌧️",
            6: "🌨️",
        }
        rain_hourly_mm = weather_data.get('rain', {}).get('1h')
        has_measured_rain = (
            isinstance(rain_hourly_mm, (int, float))
            and not isinstance(rain_hourly_mm, bool)
            and rain_hourly_mm >= 0.2
        )
        condition_group = condition_id // 100 if isinstance(condition_id, int) else None
        is_rain_condition = condition_group == 5 or condition_main == 'Rain'
        if condition_group in condition_icons:
            if condition_group == 5:
                if has_measured_rain:
                    rain_hourly_inches = rain_hourly_mm / 25.4
                    cloud_text = f"🌧️ {rain_hourly_inches:.2f}in/h"
            else:
                cloud_text = f"{condition_icons[condition_group]} {clouds}%"

        if is_rain_condition and not has_measured_rain:
            description = "Overcast" if clouds >= 70 else "Cloudy"

        visibility_miles = visibility_meters / 1609.344

        if wind_speed == 0:
            wind = "🌬️ Calm"
        elif wind_speed < 4:
            wind = f"🍃 Light {wind_speed:.1f}mph"
        elif wind_speed < 13:
            wind = f"🌬️ {wind_speed:.1f}mph"
        elif wind_speed < 25:
            wind = f"💨 Breezy {wind_speed:.1f}mph"
        else:
            wind = f"🌪️ {wind_speed:.1f}mph"

        def get_cardinal_direction(degrees):
            # FIXED: Expanded to high-precision 16-point tracking using 22.5-degree divisor
            directions = [
                "⬆️N", "↗️NNE", "↗️NE", "↗️ENE", 
                "➡️E", "↘️ESE", "↘️SE", "↘️SSE", 
                "⬇️S", "↙️SSW", "↙️SW", "↙️WSW", 
                "⬅️W", "↖️WNW", "↖️NW", "↖️NNW"
            ]
            index = int((degrees / 22.5) + 0.5)
            return directions[index % 16]

        wind_direction_text = get_cardinal_direction(wind_direction)

        temperature_range = ""
        if temp_min is not None and temp_max is not None:
            temperature_range = f"{temp_min:.0f}°/{temp_max:.0f}°F"

        weather_message = (
            f"{day_night_icon} {city_name}:\n"
            f"ⓘ {cloud_text} {description}, feels like {feels_like}°F\n"
            f"🌡️ {temp}°F ({temperature_range})\n"
            f"💧 {humidity}%\n"
            f"🗜️ {pressure}hPa\n"
            f"👁️ {visibility_miles:.1f}mi\n"
            f"{event_countdown}\n"
            f"{wind} {wind_direction_text}"
        )

        safe_message = weather_message[:200]
        logging.info(f"Formatted payload length: {len(safe_message)} characters.")
        return safe_message

    except (KeyError, IndexError) as e:
        logging.error(f"Error parsing weather JSON structure: {e}")
        return None

def main():
    parser = argparse.ArgumentParser(description="Send localized OpenWeatherMap data to a Meshtastic Node.")
    parser.add_argument("--node", type=str, default="192.168.50.49", help="IP address of the Meshtastic Node")
    parser.add_argument("--api_key", type=str, default="657a00d5432de53b195e03853240e2e9", help="OpenWeatherMap API Key")
    parser.add_argument("--channel", type=int, default=5, help="Meshtastic channel index to broadcast on")
    parser.add_argument("--city", type=str, default="Tampa", help="Target city for weather tracking")
    args = parser.parse_args()

    if not acquire_lock():
        logging.info("Exiting because another instance of the script is already running or lock could not be acquired.")
        return

    # Register the lock release function to run on exit (even via Ctrl+C or normal return)
    atexit.register(release_lock)

    try:
        logging.info("Lock acquired, starting scheduled weather task...")

        weather_data = get_weather_data(args.city, args.api_key)
        if not weather_data:
            logging.warning("Skipping task: Weather data unavailable.")
            return

        formatted_message = format_weather_message(weather_data, args.city)
        if not formatted_message:
            logging.warning("Skipping task: Message formatting failed.")
            return

        interface = None
        try:
            logging.info(f"Connecting to Meshtastic node at {args.node}...")
            interface = meshtastic.tcp_interface.TCPInterface(hostname=args.node)
            logging.info("Connected successfully!")

            logging.info("Stabilizing hardware interface before transmission...")
            time.sleep(3)

            logging.info("Sending message to Mesh...")
            interface.sendText(text=formatted_message, channelIndex=args.channel)

            logging.info("Waiting 5 seconds for radio transmission buffer to clear...")
            time.sleep(5)
            logging.info("Sent weather message successfully.")

        except meshtastic.exceptions.MeshtasticError as e:
            logging.error(f"Meshtastic hardware interface error: {e}")
        except Exception as e:
            logging.error(f"Unexpected error occurred: {e}")
        finally:
            if interface:
                logging.info("Closing connection to node...")
                interface.close()

        logging.info("Task completed successfully.\n" + "-"*40)

    finally:
        # atexit.register handles the cleanup, so no manual release_lock() call is needed here.
        pass

if __name__ == "__main__":
    main()
