# aurora-cloud-check

Live sky and aurora readings for northern Sweden, Finland and Norway, to answer one question: is it worth going out
to look for the northern lights right now?

The page is at https://gs96222.github.io/aurora-cloud-check/

## What is here

- `index.html` is the whole page. It calls the data services straight from the browser, every time it opens and
  every 5 minutes while it stays open.
- `collector/collect.py` runs every 15 minutes in GitHub Actions (`.github/workflows/collect.yml`). It pulls the same
  readings, keeps score of the forecast against the sensors, and publishes the result as one commit on the `data`
  branch. The page reads `skill.json` from there, and falls back on `latest.json` when a service refuses the browser.
- `config.json` names the area the phone alert watches.

## What the page works out itself

- **Sky right now**: the nearest fresh cloud sensor plus the forecast for the current hour.
- **Next hours**: the sensor's trend over the last hour and a half, a fog check from temperature, dew point and
  wind, what the sensor upwind shows, and whether the other models agree with MET Norway.
- **Chance of clear sky**: the share of ensemble runs with 25% cloud or less.
- **Aurora**: NOAA's OVATION model, Kp and the solar wind. The moon and the dark hours are computed in the page.
- **Track record**: how often the forecast's "open" and "closed" calls matched the sensors, by hours ahead.

## Phone alerts

The collector can send an alert when the alert area has open sky and active aurora after dark, at most once every
3 hours. It stays off until you set it up:

1. Install the ntfy app and subscribe to a topic with a name nobody would guess. Anyone who knows the name can read it.
2. In this repository, go to Settings, Secrets and variables, Actions, and add a secret named `NTFY_TOPIC` holding
   that name.
3. Set `alert_area` in `config.json` to `haparanda`, `kiruna`, `narvik` or `lulea`.

## Changing the areas

Edit `PRESETS` in `index.html` and `AREAS` in `collector/collect.py` together. The first place of each area is its
own forecast point.

## Data

SMHI, the Finnish Meteorological Institute, MET Norway and Open-Meteo under CC BY 4.0, and NOAA SWPC.
