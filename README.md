# MeshWeather Publisher

This script fetches current weather data from OpenWeatherMap and publishes a
formatted message over a Meshtastic mesh network via a local node.

## Weather Message

The message includes current conditions, temperature, humidity, pressure,
visibility, sunrise/sunset countdown, and wind. Thunderstorm, drizzle, rain,
and snow conditions use condition-specific icons when the API reports a
matching weather code. Rain conditions show the hourly rainfall rate from
`rain.1h`, converted from millimeters to inches per hour. If that field is
unavailable or reports less than 0.2 mm/h, the display text is downgraded to
`Cloudy` or `Overcast` based on the reported cloud coverage.
Other conditions use the cloud-cover icon and percentage.

The displayed `Low` and `High` come from OpenWeatherMap's current-conditions
`main.temp_min` and `main.temp_max` fields. They are not a daily forecast.

Example:

```text
🌞 Tampa:
ⓘ ⛈️ 85% thunderstorm with light rain, feels like 86°F
🌡️ 83°F (Low 76°/ High 88°F)
💧 78%
🗜️ 1012hPa
👁️ 6.2mi
🌇 0h17m
🌬️ 8.0mph ➡️E
```

Rain-rate example:

```text
ⓘ 🌧️ 1.80in/h very heavy rain, feels like 37.56°F
```

## Prerequisites

1. Python 3
2. Dependencies from `requirements.txt`
3. A Meshtastic node reachable on the local network

## Setup

Install the dependencies:

```bash
pip install -r requirements.txt
```

Configure the script with command-line arguments or by editing the defaults in
`meshcron.py`.

Key parameters:

- `--node`: Meshtastic node IP address (default: `192.168.50.49`)
- `--api_key`: OpenWeatherMap API key. Avoid placing the key directly in a
  command or shell history.
- `--channel`: Meshtastic channel index (default: `5`)
- `--city`: Target city name (default: `Tampa`)

### API Key Configuration

Keep the OpenWeatherMap API key out of `meshcron.py`, command-line examples,
and committed files. Create a `.env` file in the script directory:

```dotenv
OPENWEATHERMAP_API_KEY="your_openweathermap_api_key"
```

Restrict the file to the current user:

```bash
chmod 600 .env
```

The script does not automatically load `.env`. Load it into the shell before
running, then pass the environment variable to the current `--api_key`
argument:

```bash
set -a
. ./.env
set +a
python3 meshcron.py --city "YourCity" --api_key "$OPENWEATHERMAP_API_KEY"
```

Do not commit `.env` or paste the key into a command. If a future version adds
automatic `.env` loading, use that instead.

## Usage

The script must have permission to write to `/scripts/logs/`.

```bash
set -a
. ./.env
set +a
python3 meshcron.py --city "YourCity" --api_key "$OPENWEATHERMAP_API_KEY"
```

### Running Periodically

Use a scheduler such as `cron` or Task Scheduler to run the script automatically.

Example crontab entry that runs every 30 minutes:

```cron
# M H D M W command
*/30 * * * * cd /path/to/meshcron && set -a && . ./.env && set +a && /usr/bin/python3 /path/to/meshcron.py --city "Tampa" --api_key "$OPENWEATHERMAP_API_KEY" >> /path/to/cron.log 2>&1
```

## Logging and Locking

The script writes operational logs and the file lock under `/scripts/logs/`:

- `/scripts/logs/mesh_weather.log`: General script activity and errors.
- `/scripts/logs/weather_api_payloads.log`: Compact, raw OpenWeatherMap JSON
  responses. This file rotates daily and keeps 14 rotated files, providing a
  two-week audit trail.
- `/scripts/logs/mesh_weather_lock.pid`: File lock that prevents concurrent
  script instances.

Rotated payload logs use filenames such as
`weather_api_payloads.log.YYYY-MM-DD`. Files older than the 14-file retention
window are deleted automatically.

For example, search all available payload log files for a city:

```bash
grep -h '"name":"Tampa"' /scripts/logs/weather_api_payloads.log*
```

If your installation uses a different log directory, update `LOG_DIR`,
`logging.basicConfig`, and `LOCK_FILE` in `meshcron.py` to match.
