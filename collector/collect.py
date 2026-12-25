#!/usr/bin/env python3
"""Collects the readings behind Aurora cloud check, for the repository's data branch.

Run by .github/workflows/collect.yml every 15 minutes:  python3 collector/collect.py OUT_DIR

Writes three files to OUT_DIR:
  latest.json  a snapshot of every source, shaped like the answers the page reads live, for when a
               service refuses the browser
  skill.json   how MET Norway's cloud forecast has done against the sensors over the last 14 days
  state.json   forecasts waiting to be checked, daily counts and the time of the last alert

With NTFY_TOPIC set, it also sends a phone alert through ntfy.sh when the sky is open and the aurora is
active in the alert area named in config.json. Only the standard library is used.
"""
import json
import math
import os
import sys
import time
import urllib.error
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timezone

OUT = sys.argv[1] if len(sys.argv) > 1 else "data-out"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIXTURES = os.environ.get("AURORA_FIXTURES")           # a folder of saved answers, for testing without a network
AGENT = "aurora-cloud-check/1.0 (+https://github.com/gs96222/aurora-cloud-check)"
PAGE = "https://gs96222.github.io/aurora-cloud-check/"
NOW = float(os.environ.get("AURORA_NOW", time.time()))  # seconds
HOUR = 3600
CLEAR_MAX = 25        # an ensemble run counts as clear at this much cloud or less, in percent
DARK_BELOW = -8       # sun elevation under which the sky is dark enough for aurora
WINDOW_DAYS = 14

# Keep this list in step with PRESETS in index.html. The first place is the centre's own forecast.
AREAS = {
    "haparanda": {"name": "Haparanda", "lat": 65.835, "lon": 24.137, "points": [
        ("Haparanda", 65.84, 24.14), ("Kukkolaforsen", 65.96, 24.04), ("Övertorneå", 66.38, 23.66),
        ("Kalix", 65.85, 23.14), ("Töre", 65.91, 22.65)]},
    "kiruna": {"name": "Kiruna and Abisko", "lat": 67.86, "lon": 20.23, "points": [
        ("Kiruna", 67.86, 20.23), ("Jukkasjärvi", 67.85, 20.60), ("Abisko", 68.35, 18.83),
        ("Svappavaara", 67.65, 21.05), ("Gällivare", 67.13, 20.66)]},
    "narvik": {"name": "Narvik", "lat": 68.44, "lon": 17.43, "points": [
        ("Narvik", 68.44, 17.43), ("Bjerkvik", 68.55, 17.56), ("Riksgränsen", 68.43, 18.13),
        ("Abisko", 68.35, 18.83), ("Ballangen", 68.34, 16.83)]},
    "lulea": {"name": "Luleå", "lat": 65.58, "lon": 22.15, "points": [
        ("Luleå", 65.58, 22.15), ("Boden", 65.83, 21.69), ("Råneå", 65.86, 22.30),
        ("Piteå", 65.32, 21.48), ("Kalix", 65.85, 23.14)]},
}


def key_of(lat, lon):
    return "%.2f,%.2f" % (lat, lon)


def fetch(url, fixture):
    """The text at a URL, or the saved answer of that name when testing."""
    if FIXTURES:
        with open(os.path.join(FIXTURES, fixture), encoding="utf-8") as f:
            return f.read()
    last = None
    for attempt in range(2):
        try:
            request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept-Encoding": "identity"})
            with urllib.request.urlopen(request, timeout=45) as response:
                return response.read().decode("utf-8")
        except (urllib.error.URLError, OSError) as error:
            last = error
            time.sleep(2)
    raise last


def number(value):
    try:
        value = float(value)
    except (TypeError, ValueError):
        return None
    return value if math.isfinite(value) else None


def dist_km(lat1, lon1, lat2, lon2):
    p1, p2, dl = math.radians(lat1), math.radians(lat2), math.radians(lon2 - lon1)
    x = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(x))


def sun_elevation(seconds, lat, lon):
    d = seconds / 86400 - 10957.5                       # days since 2000-01-01 12:00 UTC
    g = math.radians(357.529 + 0.98560028 * d)
    lam = math.radians(280.459 + 0.98564736 * d + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g))
    e = math.radians(23.439 - 0.00000036 * d)
    ra = math.atan2(math.cos(e) * math.sin(lam), math.cos(lam))
    dec = math.asin(math.sin(e) * math.sin(lam))
    ha = math.radians((18.697374558 + 24.06570982441908 * d) * 15 + lon) - ra
    return math.degrees(math.asin(math.sin(math.radians(lat)) * math.sin(dec)
                                  + math.cos(math.radians(lat)) * math.cos(dec) * math.cos(ha)))


# ---- Sources ----
def load_smhi():
    """Swedish stations: latest hourly total cloud (parameter 16, percent) and lowest cloud base (28, metres)."""
    url = "https://opendata-download-metobs.smhi.se/api/version/1.0/parameter/%d/station-set/all/period/latest-hour/data.json"
    cover = json.loads(fetch(url % 16, "smhi16.json"))
    bases = {}
    try:
        for s in json.loads(fetch(url % 28, "smhi28.json")).get("station", []):
            if s.get("value") and number(s["value"][-1].get("value")) is not None:
                bases[str(s["key"])] = number(s["value"][-1]["value"])
    except Exception as error:                              # the base is a bonus: carry on without it
        print("SMHI cloud base failed:", error)
    out = []
    for s in cover.get("station", []):
        lat, lon = number(s.get("latitude")), number(s.get("longitude"))
        if not s.get("value") or lat is None or lon is None or lat < 63.0:
            continue
        value = number(s["value"][-1].get("value"))
        if value is None:
            continue
        name = str(s.get("name", ""))
        for ending in (" A", " Aut", " Flygplats"):
            if name.endswith(ending):
                name = name[:-len(ending)]
        out.append({"id": "smhi-%s" % s["key"], "source": "SMHI", "name": name, "lat": lat, "lon": lon,
                    "okta": int(round(value / 12.5)), "at": int(s["value"][-1]["date"]), "base": bases.get(str(s["key"])),
                    "series": []})
    return out


def load_fmi():
    """Finnish stations: cloud in eighths, visibility, temperature, dew point and wind every 10 minutes for 3 hours."""
    start = datetime.fromtimestamp((NOW - 3 * HOUR) // 600 * 600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    url = ("https://opendata.fmi.fi/wfs?service=WFS&version=2.0.0&request=getFeature"
           "&storedquery_id=fmi::observations::weather::simple&bbox=19.0,63.8,31.6,70.2"
           "&parameters=n_man,vis,t2m,td,ws_10min,wd_10min&timestep=10&starttime=" + start)
    root = ET.fromstring(fetch(url, "fmi.xml"))
    stations = {}
    for element in root.iter():
        if not element.tag.endswith("}BsWfsElement"):
            continue
        fields = {child.tag.rsplit("}", 1)[-1]: child for child in element.iter()}
        try:
            lat, lon = (float(x) for x in fields["pos"].text.split()[:2])
            when = datetime.strptime(fields["Time"].text.strip(), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
        except (KeyError, ValueError, AttributeError):
            continue
        value = number(fields["ParameterValue"].text) if "ParameterValue" in fields else None
        if value is None:
            continue
        station = stations.setdefault("%.4f,%.4f" % (lat, lon), {"lat": lat, "lon": lon, "values": {}})
        station["values"].setdefault(fields["ParameterName"].text.strip(), []).append((int(when.timestamp() * 1000), value))
    out = []
    for key, s in stations.items():
        cloud = sorted(s["values"].get("n_man", []))
        if not cloud:
            continue

        def latest(name):
            rows = sorted(s["values"].get(name, []))
            return rows[-1][1] if rows else None

        out.append({"id": "fmi-" + key, "source": "FMI", "name": None, "lat": s["lat"], "lon": s["lon"],
                    "okta": int(round(cloud[-1][1])), "at": cloud[-1][0], "base": None, "vis": latest("vis"),
                    "t": latest("t2m"), "td": latest("td"), "ws": latest("ws_10min"), "wd": latest("wd_10min"),
                    "series": [[t, int(round(v))] for t, v in cloud]})
    return out


def load_met(points):
    """MET Norway's hourly forecast for each place, from this hour to 30 hours ahead."""
    start, end = NOW // HOUR * HOUR, NOW // HOUR * HOUR + 30 * HOUR
    out = {}
    for lat, lon in points:
        try:
            data = json.loads(fetch("https://api.met.no/weatherapi/locationforecast/2.0/complete?lat=%.4f&lon=%.4f" % (lat, lon), "met.json"))
            rows = []
            for step in data["properties"]["timeseries"]:
                when = datetime.strptime(step["time"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp()
                d = step["data"]["instant"]["details"]
                total = number(d.get("cloud_area_fraction"))
                if start <= when <= end and total is not None:
                    rows.append({"t": int(when * 1000), "total": total, "low": number(d.get("cloud_area_fraction_low")),
                                 "mid": number(d.get("cloud_area_fraction_medium")), "high": number(d.get("cloud_area_fraction_high")),
                                 "fog": number(d.get("fog_area_fraction")), "wd": number(d.get("wind_from_direction")),
                                 "ws": number(d.get("wind_speed"))})
            run = datetime.strptime(data["properties"]["meta"]["updated_at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
            if rows:
                out[key_of(lat, lon)] = {"run": int(run.timestamp() * 1000), "rows": rows}
        except Exception as error:
            print("MET Norway failed for %s,%s:" % (lat, lon), error)
        if not FIXTURES:
            time.sleep(0.3)
    if not out:
        raise RuntimeError("no forecast loaded")
    return out


def load_ensemble(points):
    """Open-Meteo's ensemble runs, as the share of runs with clear sky for each place and hour."""
    base = ("https://ensemble-api.open-meteo.com/v1/ensemble?latitude=%s&longitude=%s&hourly=cloud_cover&forecast_hours=32&timeformat=unixtime"
            % (",".join("%.4f" % p[0] for p in points), ",".join("%.4f" % p[1] for p in points)))
    try:
        data = json.loads(fetch(base + "&models=icon_seamless,ecmwf_ifs025", "ensemble.json"))
    except Exception:
        data = json.loads(fetch(base, "ensemble.json"))    # fall back on the service's default model
    out = {}
    for (lat, lon), place in zip(points, data if isinstance(data, list) else [data]):
        hourly = place.get("hourly", {})
        runs = [k for k, v in hourly.items() if k.startswith("cloud_cover") and isinstance(v, list)
                and not any(k.startswith("cloud_cover_" + layer) for layer in ("low", "mid", "high"))]
        row = {"t": [], "p": [], "n": []}
        for i, stamp in enumerate(hourly.get("time", [])):
            values = [v for v in (number(hourly[k][i]) if i < len(hourly[k]) else None for k in runs) if v is not None]
            if not values or number(stamp) is None:
                continue
            row["t"].append(int(stamp * 1000))
            row["n"].append(len(values))
            row["p"].append(int(round(100 * sum(1 for v in values if v <= CLEAR_MAX) / len(values))))
        if row["t"]:
            out[key_of(lat, lon)] = row
    if not out:
        raise RuntimeError("no runs in the answer")
    return out


def load_space():
    """NOAA: Kp, solar wind and the part of the OVATION aurora grid that covers the Nordic countries."""
    base = "https://services.swpc.noaa.gov/"
    out = {"kp": None, "kp_at": None, "speed": None, "bz": None, "bt": None, "ovation": None}
    try:
        kp = json.loads(fetch(base + "json/planetary_k_index_1m.json", "kp.json"))[-1]
        out["kp"] = number(kp.get("estimated_kp"))
        out["kp_at"] = int(datetime.strptime(kp["time_tag"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc).timestamp() * 1000)
    except Exception as error:
        print("Kp failed:", error)
    try:
        out["speed"] = number(json.loads(fetch(base + "products/summary/solar-wind-speed.json", "speed.json"))[-1].get("proton_speed"))
    except Exception as error:
        print("Solar wind speed failed:", error)
    try:
        mag = json.loads(fetch(base + "products/summary/solar-wind-mag-field.json", "mag.json"))[-1]
        out["bz"], out["bt"] = number(mag.get("bz_gsm")), number(mag.get("bt"))
    except Exception as error:
        print("Solar wind field failed:", error)
    try:
        ovation = json.loads(fetch(base + "json/ovation_aurora_latest.json", "ovation.json"))
        lat0, lat1, lon0, lon1 = 55, 75, 0, 40
        grid = [[None] * (lon1 - lon0 + 1) for _ in range(lat1 - lat0 + 1)]
        for lon, lat, value in ovation["coordinates"]:
            if lat0 <= lat <= lat1 and lon0 <= lon <= lon1:
                grid[lat - lat0][lon - lon0] = value
        forecast = datetime.strptime(ovation["Forecast Time"][:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
        out["ovation"] = {"forecast": int(forecast.timestamp() * 1000), "lat0": lat0, "lon0": lon0, "grid": grid}
    except Exception as error:
        print("OVATION failed:", error)
    if all(out[k] is None for k in ("kp", "speed", "bz", "ovation")):
        raise RuntimeError("no space weather loaded")
    return out


# ---- The forecast's track record ----
def sky_class_forecast(total):
    return "open" if total <= 40 else "closed" if total >= 80 else "mixed"


def sky_class_seen(okta):
    return "open" if okta <= 2 else "closed" if okta >= 6 else "mixed"


def seen_at(sensors, lat, lon, hour_ms):
    """What the nearest sensor within 25 km saw within 20 minutes of the hour, as eighths, or None."""
    best = None
    for s in sensors:
        d = dist_km(lat, lon, s["lat"], s["lon"])
        if d > 25:
            continue
        readings = s.get("series") or [[s["at"], s["okta"]]]
        near = min(readings, key=lambda r: abs(r[0] - hour_ms))
        if abs(near[0] - hour_ms) <= 20 * 60 * 1000 and (best is None or d < best[0]):
            best = (d, near[1])
    return best[1] if best else None


def keep_score(state, sensors, forecast):
    hour = int(NOW // HOUR * HOUR)
    hour_ms, today = hour * 1000, datetime.fromtimestamp(NOW, timezone.utc).strftime("%Y-%m-%d")
    pending, days = state.setdefault("pending", {}), state.setdefault("days", {})
    areas_of = {}
    for area_id, area in AREAS.items():
        for _, lat, lon in area["points"]:
            areas_of.setdefault(key_of(lat, lon), {"lat": lat, "lon": lon, "areas": []})["areas"].append(area_id)

    # Check the forecasts made earlier for this hour against what the sensor now shows.
    for key, point in areas_of.items():
        waiting = pending.get(key, {}).get(str(hour))
        if not waiting:
            continue
        okta = seen_at(sensors, point["lat"], point["lon"], hour_ms)
        if okta is None:
            continue
        for lead, total in waiting.items():
            bucket = "1-3" if int(lead) <= 3 else "4-6" if int(lead) <= 6 else "7-12"
            said, seen = sky_class_forecast(total), sky_class_seen(okta)
            for area_id in point["areas"]:
                count = days.setdefault(today, {}).setdefault(area_id, {}).setdefault(bucket, {})
                tally = count.setdefault(said, [0, 0])
                tally[0] += 1
                tally[1] += 1 if said == seen else 0
                count["n"] = count.get("n", 0) + 1
                count["abs"] = count.get("abs", 0) + abs(total - min(okta, 8) * 12.5)
        del pending[key][str(hour)]

    # Note this hour's forecast for each of the next 12 hours, to be checked when they come.
    for key in areas_of:
        rows = {r["t"]: r["total"] for r in forecast.get(key, {}).get("rows", [])}
        for lead in range(1, 13):
            valid = hour + lead * HOUR
            if valid * 1000 in rows:
                pending.setdefault(key, {}).setdefault(str(valid), {}).setdefault(str(lead), rows[valid * 1000])
    for key in list(pending):
        pending[key] = {valid: leads for valid, leads in pending[key].items() if int(valid) >= hour - 2 * HOUR}
    for day in list(days):
        if (datetime.strptime(today, "%Y-%m-%d") - datetime.strptime(day, "%Y-%m-%d")).days >= WINDOW_DAYS:
            del days[day]

    skill = {"updated": int(NOW * 1000), "window_days": WINDOW_DAYS, "areas": {}}
    for day in days.values():
        for area_id, buckets in day.items():
            area = skill["areas"].setdefault(area_id, {"checks": 0, "buckets": {}})
            for bucket, count in buckets.items():
                total = area["buckets"].setdefault(bucket, {"open": {"n": 0, "hit": 0}, "closed": {"n": 0, "hit": 0},
                                                            "mixed": {"n": 0, "hit": 0}, "n": 0, "abs": 0})
                for said in ("open", "closed", "mixed"):
                    total[said]["n"] += count.get(said, [0, 0])[0]
                    total[said]["hit"] += count.get(said, [0, 0])[1]
                total["n"] += count.get("n", 0)
                total["abs"] += count.get("abs", 0)
                area["checks"] += count.get("n", 0)
    for area in skill["areas"].values():
        for total in area["buckets"].values():
            total["mean_error"] = round(total.pop("abs") / total["n"], 1) if total["n"] else None
    return skill


# ---- Alert ----
def alert(state, sensors, space, config):
    """Says whether sky and aurora line up in the alert area, and sends a phone alert when they newly do."""
    area_id = config.get("alert_area", "haparanda")
    area = AREAS.get(area_id)
    result = {"area": area_id, "ready": False, "sent": False, "why": ""}
    if not area:
        result["why"] = "unknown alert area"
        return result
    if sun_elevation(NOW, area["lat"], area["lon"]) >= DARK_BELOW:
        result["why"] = "too light"
        return result
    fresh = [s for s in sensors if NOW * 1000 - s["at"] <= 80 * 60 * 1000 and dist_km(area["lat"], area["lon"], s["lat"], s["lon"]) <= 30]
    if not fresh:
        result["why"] = "no fresh sensor"
        return result
    nearest = min(fresh, key=lambda s: dist_km(area["lat"], area["lon"], s["lat"], s["lon"]))
    if nearest["okta"] > 2:
        result["why"] = "cloud overhead"
        return result
    chance, kp = None, space.get("kp") if space else None
    ovation = space.get("ovation") if space else None
    if ovation:
        lat, lon = int(round(area["lat"])), int(round(area["lon"]))
        cells = [ovation["grid"][y - ovation["lat0"]][lon - ovation["lon0"]] for y in (lat, lat + 1, lat + 2)
                 if 0 <= y - ovation["lat0"] < len(ovation["grid"]) and 0 <= lon - ovation["lon0"] < len(ovation["grid"][0])]
        cells = [c for c in cells if c is not None]
        chance = max(cells) if cells else None
    need = 1.5 if area["lat"] >= 67.5 else 2.5 if area["lat"] >= 65.5 else 3.5
    if not ((chance is not None and chance >= 20) or (chance is None and kp is not None and kp >= need)):
        result["why"] = "aurora quiet"
        return result
    result["ready"] = True
    result["why"] = "open sky and active aurora"
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        result["why"] += ", no alert topic set"
    elif NOW - state.get("last_alert", 0) < 3 * HOUR:
        result["why"] += ", already alerted in the last 3 hours"
    else:
        text = "Open sky at %s and active aurora%s%s. %s" % (
            area["name"], " (%d%% chance nearby)" % chance if chance is not None else "",
            ", Kp %.1f" % kp if kp is not None else "", PAGE)
        if FIXTURES:
            print("ALERT (not sent in a test):", text)
        else:
            request = urllib.request.Request("https://ntfy.sh/" + topic, data=text.encode("utf-8"),
                                             headers={"Title": "Aurora: go now", "Tags": "milky_way", "Click": PAGE})
            urllib.request.urlopen(request, timeout=30).read()
        state["last_alert"] = NOW
        result["sent"] = True
    return result


def main():
    os.makedirs(OUT, exist_ok=True)

    def read(name, default):
        try:
            with open(os.path.join(OUT, name), encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return default

    state = read("state.json", {})
    try:
        with open(os.path.join(ROOT, "config.json"), encoding="utf-8") as f:
            config = json.load(f)
    except (OSError, ValueError):
        config = {}

    points = []
    for area in AREAS.values():
        for _, lat, lon in area["points"]:
            if (lat, lon) not in points:
                points.append((lat, lon))

    errors, sensors, space = {}, [], None
    for name, load in (("smhi", load_smhi), ("fmi", load_fmi)):
        try:
            sensors += load()
        except Exception as error:
            errors[name] = str(error)
    try:
        space = load_space()
    except Exception as error:
        errors["space"] = str(error)

    # The forecasts change slowly, so ask for them sparingly: MET Norway about hourly, the ensembles every 3 hours.
    # In between, and when a request fails, the last answer is carried over while it is under 6 hours old.
    previous = read("latest.json", {})
    fetched = dict(previous.get("fetched") or {})
    now_ms = int(NOW * 1000)
    kept = {}
    for name, field, load, every in (("met", "forecast", lambda: load_met(points), 55), ("ensemble", "ensemble", lambda: load_ensemble(points), 175)):
        age = (now_ms - fetched.get(name, 0)) / 60000
        value = previous.get(field) if previous.get(field) and age < every else None
        if value is None:
            try:
                value = load()
                fetched[name] = now_ms
            except Exception as error:
                errors[name] = str(error)
                value = previous.get(field) if previous.get(field) and age < 360 else {}
        kept[field] = value
    forecast, ensemble = kept["forecast"], kept["ensemble"]

    skill = keep_score(state, sensors, forecast)
    alerting = alert(state, sensors, space, config)
    latest = {"generated": now_ms, "fetched": fetched, "sensors": sensors, "forecast": forecast, "ensemble": ensemble,
              "space": space, "alert": alerting, "errors": errors}
    for name, value in (("latest.json", latest), ("skill.json", skill), ("state.json", state)):
        with open(os.path.join(OUT, name), "w", encoding="utf-8") as f:
            json.dump(value, f, ensure_ascii=False, separators=(",", ":"))
    print(json.dumps({"sensors": len(sensors), "forecast_places": len(forecast), "ensemble_places": len(ensemble),
                      "space": bool(space), "alert": alerting, "errors": errors}, ensure_ascii=False))
    if len(errors) >= 5:
        sys.exit("every source failed")


main()
