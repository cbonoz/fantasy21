# Sleeper weekly player projections (documented, free, no API key).
# Cached per week in the ranking/ folder, mirroring weather/spread caching.

import json
import os
import time

import requests

import config
from nfl_teams import normalize_player_name, normalize_team_abbr

SLEEPER_BASE = 'https://api.sleeper.com'


def _cache_is_fresh(path):
    """Game-day projections go stale faster than historical stat caches."""
    if not os.path.isfile(path):
        return False
    max_age = config.SLEEPER_CACHE_MAX_AGE_HOURS * 60 * 60
    return time.time() - os.path.getmtime(path) < max_age


def get_projections(week, season=None):
    """Raw Sleeper projections for a week, cached per week."""
    season = season or int(config.SEASON_START.split('/')[-1])
    cache_file = f"{config.CACHE_FOLDER}/sleeper_week_{week}.json"
    if _cache_is_fresh(cache_file):
        try:
            with open(cache_file) as f:
                payload = json.load(f)
            if not isinstance(payload, list):
                raise ValueError('unexpected cached payload')
        except (OSError, ValueError) as exc:
            print(f'cached sleeper data unreadable ({exc}); refreshing',
                  f"sleeper week {week}")
        else:
            print('return cached data', f"sleeper week {week}")
            return payload
    if os.path.isfile(cache_file):
        print('stale cache; refreshing', f"sleeper week {week}")

    url = (f"{SLEEPER_BASE}/projections/nfl/{season}/{week}"
           "?season_type=regular&position[]=QB&position[]=RB&position[]=WR"
           "&position[]=TE&position[]=K&position[]=DEF")
    print('fetching data', url)
    try:
        response = requests.get(url, timeout=60)
        response.raise_for_status()
        data = response.json()
        if not isinstance(data, list):
            raise ValueError('unexpected Sleeper projections payload')
    except Exception as exc:
        # Keep the last good snapshot instead of dropping the source entirely
        # on a transient API failure.
        if os.path.isfile(cache_file):
            try:
                with open(cache_file) as f:
                    payload = json.load(f)
            except (OSError, ValueError):
                pass
            else:
                print(f'sleeper refresh failed ({exc}); using stale cache')
                return payload
        raise
    def _write_cache(path):
        with open(path, 'w') as f:
            json.dump(data, f)

    config.atomic_write(cache_file, _write_cache)
    return data


def build_projection_map(week, season=None):
    """
    Map (team, position, normalized_full_name) -> FanDuel half-PPR projection.
    Prefer Sleeper's pts_half_ppr; convert pts_std by adding half a point per
    projected reception when the half-PPR field is unavailable. Team defenses
    are keyed by (team, 'DEF', '').
    """
    result = {}
    for entry in get_projections(week, season):
        stats = entry.get('stats') or {}
        player = entry.get('player') or {}
        position = player.get('position')
        half_ppr = stats.get('pts_half_ppr')
        pts = half_ppr if half_ppr is not None else stats.get('pts_std')
        try:
            pts = float(pts)
        except (TypeError, ValueError):
            continue
        if half_ppr is None and position in ('RB', 'WR', 'TE'):
            try:
                pts += 0.5 * float(stats.get('rec') or 0)
            except (TypeError, ValueError):
                pass
        team = normalize_team_abbr(entry.get('team'))
        if position == 'DEF':
            if team:
                result[(team, 'DEF', '')] = float(pts)
            continue
        full_name = f"{player.get('first_name')} {player.get('last_name')}".strip()
        if not full_name or not position or team == '':
            continue
        result[(team, position, normalize_player_name(full_name))] = float(pts)
    return result
