# aurora-cloud-check

Live sky and aurora readings for northern Sweden, Finland and Norway, to answer one question: is it worth going out
to look for the northern lights right now?

The page is at https://gs96222.github.io/aurora-cloud-check/

## What is here

- `index.html` is the whole page. It calls the data services straight from the browser, every time it opens and
  every 5 minutes while it stays open.
- `collector/collect.py` runs about every 15 minutes in GitHub Actions (`.github/workflows/collect.yml`). It pulls
  the same readings, keeps score of the forecast against the sensors, and publishes the result as one commit on the
  `data` branch. The page reads `skill.json` from there, and falls back on `latest.json` when a service refuses the
  browser.
- `config.json` names the area the phone alert watches.

## What the page works out itself

- **Sky right now**: the nearest fresh cloud sensor plus the forecast for the current hour.
- **Next hours**: the sensor's trend over the last hour and a half, a fog check from temperature, dew point and
  wind, what the sensor upwind shows, and whether the other models agree with MET Norway.
- **Chance of clear sky**: the share of ensemble runs with 25% cloud or less.
- **Aurora**: NOAA's OVATION model, Kp and the solar wind. The moon and the dark hours are computed in the page.
- **Track record**: how often the forecast's "open" and "closed" calls matched the sensors, by hours ahead.

## How the collector keeps running

GitHub starts scheduled jobs when it has room, and for a new repository that can mean hours apart: on this one's
first day the 15-minute schedule produced one run in eleven hours. So each run starts the next one itself, about
15 minutes later. The schedule in the workflow file is only a safety net that restarts the chain if it breaks.

The pause between two runs can be spent in two ways:

- **With a wait timer (set this once).** In Settings, Environments, open `pace`, tick "Wait timer", enter 14 and
  save the protection rules. GitHub then holds each next run for 14 minutes without using a machine, and the chain
  carries on indefinitely.
- **Without it.** The job spends the pause on GitHub's machine. That keeps a free machine busy the whole time, so
  it is limited: a start by hand (Actions, Collect readings, Run workflow) keeps the chain going for 40 runs, about
  10 hours, and after that it is back to GitHub's own schedule.

A run that finds readings less than 10 minutes old stops without collecting, so two chains cannot run side by side.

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
