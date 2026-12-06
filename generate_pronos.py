#!/usr/bin/env python3
"""Generate objective Goal4win selections from The Odds API."""

from __future__ import annotations

import argparse
import difflib
import json
import math
import os
import re
import statistics
import sys
import time
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, time as datetime_time, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


API_BASE = "https://api.the-odds-api.com/v4"
FOOTBALL_DATA_API_BASE = "https://api.football-data.org/v4"
TIMEZONE = ZoneInfo("Africa/Douala")
MARKETS = ("h2h", "double_chance", "totals", "alternate_totals")
NON_SOCCER_MARKETS = ("h2h", "totals")
GENERAL_ODDS_MARKETS = ("h2h", "totals")
API_REQUEST_DELAY = 1.2
API_RATE_LIMIT_RETRY_DELAY = 3
MIN_ODDS = 1.18
MAX_ODDS = 1.75
MIN_BOOKMAKERS = 3
MIN_BASKETBALL_PROBABILITY = 0.75
MAX_CONSENSUS_SPREAD = 0.06
SHEET_HEADERS = (
    "Date",
    "Type de Case",
    "Statut global",
    "Discipline",
    "Compétition",
    "Match",
    "Prono",
    "Cote",
    "Heure",
    "Cote totale",
    "Résultat",
    "Score",
)

SPORTS = {
    "soccer_epl": ("Football", "Premier League"),
    "soccer_spain_la_liga": ("Football", "Liga"),
    "soccer_germany_bundesliga": ("Football", "Bundesliga"),
    "soccer_italy_serie_a": ("Football", "Serie A"),
    "soccer_italy_serie_b": ("Football", "Serie B"),
    "soccer_france_ligue_one": ("Football", "Ligue 1"),
    "soccer_france_ligue_two": ("Football", "Ligue 2"),
    "soccer_germany_bundesliga2": ("Football", "2. Bundesliga"),
    "soccer_spain_segunda_division": ("Football", "Segunda División"),
    "soccer_uefa_champs_league": ("Football", "Ligue des champions"),
    "soccer_uefa_europa_league": ("Football", "Ligue Europa"),
    "soccer_uefa_europa_conference_league": ("Football", "Ligue Conférence"),
    "soccer_uefa_nations_league": ("Football", "Ligue des Nations"),
    "soccer_fifa_world_cup_qualifiers_europe": ("Football", "Qualifications Coupe du Monde"),
    "soccer_uefa_european_championship": ("Football", "Euro"),
    "soccer_fifa_world_cup": ("Football", "Coupe du Monde"),
    "soccer_portugal_primeira_liga": ("Football", "Primeira Liga"),
    "soccer_netherlands_eredivisie": ("Football", "Eredivisie"),
    "soccer_belgium_first_div": ("Football", "First Division A"),
    "soccer_turkey_super_league": ("Football", "Süper Lig"),
    "soccer_efl_champ": ("Football", "Championship"),
    "soccer_england_league1": ("Football", "League One"),
    "soccer_fa_cup": ("Football", "FA Cup"),
    "soccer_england_efl_cup": ("Football", "EFL Cup"),
    "soccer_italy_coppa_italia": ("Football", "Coppa Italia"),
    "soccer_spain_copa_del_rey": ("Football", "Copa del Rey"),
    "soccer_germany_dfb_pokal": ("Football", "DFB-Pokal"),
    "soccer_france_coupe_de_france": ("Football", "Coupe de France"),
    "soccer_spl": ("Football", "Scottish Premiership"),
    "soccer_scotland_premiership": ("Football", "Scottish Premiership"),
    "soccer_brazil_campeonato": ("Football", "Campeonato Brasileiro Série A"),
    "soccer_argentina_primera_division": ("Football", "Primera División"),
    "soccer_switzerland_superleague": ("Football", "Swiss Super League"),
    "soccer_austria_bundesliga": ("Football", "Austrian Bundesliga"),
    "soccer_greece_super_league": ("Football", "Super League"),
    "soccer_norway_eliteserien": ("Football", "Eliteserien"),
    "soccer_sweden_allsvenskan": ("Football", "Allsvenskan"),
    "soccer_denmark_superliga": ("Football", "Superliga"),
    "soccer_poland_ekstraklasa": ("Football", "Ekstraklasa"),
    "basketball_nba": ("Basketball", "NBA"),
    "basketball_euroleague": ("Basketball", "EuroLeague"),
}
ODDS_COMPETITION_PRIORITY = (
    "soccer_epl",
    "soccer_spain_la_liga",
    "soccer_germany_bundesliga",
    "soccer_italy_serie_a",
    "soccer_france_ligue_one",
    "soccer_uefa_champs_league",
    "soccer_uefa_europa_league",
    "soccer_uefa_europa_conference_league",
    "soccer_efl_champ",
    "soccer_england_league1",
    "soccer_brazil_campeonato",
    "soccer_argentina_primera_division",
    "soccer_turkey_super_league",
    "soccer_scotland_premiership",
    "basketball_nba",
    "soccer_portugal_primeira_liga",
    "soccer_netherlands_eredivisie",
    "soccer_belgium_first_div",
    "basketball_euroleague",
    "soccer_fifa_world_cup",
    "soccer_uefa_nations_league",
)
FALLBACK_SPORT_KEYS = (
    "soccer_epl",
    "soccer_spain_la_liga",
    "soccer_germany_bundesliga",
    "soccer_italy_serie_a",
    "soccer_france_ligue_one",
    "soccer_uefa_champs_league",
    "soccer_uefa_europa_league",
    "soccer_uefa_europa_conference_league",
    "soccer_efl_champ",
    "soccer_england_league1",
    "soccer_brazil_campeonato",
    "soccer_argentina_primera_division",
    "soccer_turkey_super_league",
    "soccer_scotland_premiership",
    "basketball_nba",
)
MAX_ODDS_REQUESTS_PER_RUN = 12
MAX_STATISTICAL_PICKS_PER_DAY = 12
MAX_PICKS_PER_MARKET_TYPE = 4
TEAM_MATCH_HISTORY_LIMIT = 500
FOOTBALL_DATA_MIN_REQUEST_INTERVAL = 6.1
FOOTBALL_DATA_COMPETITIONS = {
    "PL": "soccer_epl",
    "PD": "soccer_spain_la_liga",
    "BL1": "soccer_germany_bundesliga",
    "SA": "soccer_italy_serie_a",
    "FL1": "soccer_france_ligue_one",
    "PPL": "soccer_portugal_primeira_liga",
    "DED": "soccer_netherlands_eredivisie",
    "BJL": "soccer_belgium_first_div",
    "ELC": "soccer_efl_champ",
    "CL": "soccer_uefa_champs_league",
    "EL": "soccer_uefa_europa_league",
    "EC": "soccer_uefa_european_championship",
    "WC": "soccer_fifa_world_cup",
}
SPORT_BY_COMPETITION = {
    competition.casefold(): sport_key
    for sport_key, (_, competition) in SPORTS.items()
}
DEFAULT_SPREADSHEET_ID = "11t2NRQYociuLCvE-VzicXg282XxTXDctM7oychcH5cQ"
_FOOTBALL_DATA_LAST_REQUEST_AT: float | None = None


@dataclass(frozen=True)
class Selection:
    event_id: str
    home: str
    away: str
    sport: str
    competition: str
    commence_time: datetime
    pick: str
    odds: float
    probability: float
    bookmaker_count: int
    consensus_spread: float
    market: str

    @property
    def strong_consensus(self) -> bool:
        return (
            self.bookmaker_count >= MIN_BOOKMAKERS
            and self.consensus_spread <= MAX_CONSENSUS_SPREAD
        )


@dataclass(frozen=True)
class TeamStats:
    team_id: int
    position: int
    points: int
    goals_for: float
    goals_against: float
    wins: int
    draws: int
    losses: int

    @property
    def form_points(self) -> int:
        return self.wins * 3 + self.draws


@dataclass(frozen=True)
class StatisticalPick:
    event: dict[str, Any]
    sport_key: str
    pick: str
    market: str
    outcome: str
    point: float | None
    confidence: float


@dataclass
class Panel:
    number: int
    selections: list[Selection]

    @property
    def total_odds(self) -> float:
        total = 1.0
        for selection in self.selections:
            total *= selection.odds
        return total


def parse_datetime(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError(f"Horodatage sans fuseau reçu de l’API : {value}")
    return parsed.astimezone(timezone.utc)


def iso_utc(value: datetime) -> str:
    return value.astimezone(timezone.utc).replace(microsecond=0).isoformat().replace(
        "+00:00", "Z"
    )


def football_data_get(
    path: str, params: dict[str, str], api_key: str
) -> Any:
    global _FOOTBALL_DATA_LAST_REQUEST_AT
    if _FOOTBALL_DATA_LAST_REQUEST_AT is not None:
        elapsed = time.monotonic() - _FOOTBALL_DATA_LAST_REQUEST_AT
        if elapsed < FOOTBALL_DATA_MIN_REQUEST_INTERVAL:
            time.sleep(FOOTBALL_DATA_MIN_REQUEST_INTERVAL - elapsed)
    _FOOTBALL_DATA_LAST_REQUEST_AT = time.monotonic()
    query = urlencode(params)
    request = Request(
        f"{FOOTBALL_DATA_API_BASE}{path}?{query}" if query
        else f"{FOOTBALL_DATA_API_BASE}{path}",
        headers={"X-Auth-Token": api_key},
    )
    try:
        with urlopen(request, timeout=30) as response:
            return json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        message = exc.read().decode("utf-8", errors="replace").strip()
        exc.close()
        raise RuntimeError(
            f"football-data.org a renvoyé HTTP {exc.code} pour {path}: "
            f"{message or exc.reason}"
        ) from exc
    except URLError as exc:
        raise RuntimeError(
            f"Connexion à football-data.org impossible : {exc.reason}"
        ) from exc
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"Réponse JSON invalide de football-data.org ({path})."
        ) from exc


def team_statistics(
    standings_payload: dict[str, Any],
    finished_matches: list[dict[str, Any]],
) -> dict[int, TeamStats]:
    tables = standings_payload.get("standings", [])
    table = next(
        (
            item.get("table", [])
            for item in tables
            if isinstance(item, dict) and item.get("type") == "TOTAL"
        ),
        [],
    )
    standings = {
        int(row["team"]["id"]): row
        for row in table
        if isinstance(row, dict)
        and isinstance(row.get("team"), dict)
        and row["team"].get("id") is not None
    }
    matches_by_team: dict[int, list[dict[str, Any]]] = {}
    for match in finished_matches:
        if not isinstance(match, dict):
            continue
        score = match.get("score", {}).get("fullTime", {})
        home_id = match.get("homeTeam", {}).get("id")
        away_id = match.get("awayTeam", {}).get("id")
        try:
            home_goals, away_goals = int(score["home"]), int(score["away"])
            played_at = parse_datetime(str(match["utcDate"]))
            home_id, away_id = int(home_id), int(away_id)
        except (KeyError, TypeError, ValueError):
            continue
        for team_id, goals_for, goals_against in (
            (home_id, home_goals, away_goals),
            (away_id, away_goals, home_goals),
        ):
            matches_by_team.setdefault(team_id, []).append(
                {
                    "utcDate": played_at,
                    "goals_for": goals_for,
                    "goals_against": goals_against,
                }
            )

    result: dict[int, TeamStats] = {}
    for team_id, row in standings.items():
        recent = sorted(
            matches_by_team.get(team_id, []),
            key=lambda match: match["utcDate"],
            reverse=True,
        )[:5]
        if len(recent) < 5:
            continue
        wins = sum(match["goals_for"] > match["goals_against"] for match in recent)
        draws = sum(match["goals_for"] == match["goals_against"] for match in recent)
        result[team_id] = TeamStats(
            team_id=team_id,
            position=int(row["position"]),
            points=int(row["points"]),
            goals_for=statistics.mean(match["goals_for"] for match in recent),
            goals_against=statistics.mean(match["goals_against"] for match in recent),
            wins=wins,
            draws=draws,
            losses=5 - wins - draws,
        )
    return result


def _poisson_probabilities(expected_goals: float, limit: int = 12) -> list[float]:
    probabilities = [math.exp(-expected_goals)]
    for goals in range(1, limit + 1):
        probabilities.append(probabilities[-1] * expected_goals / goals)
    return probabilities


def analyze_match_options(
    event: dict[str, Any],
    sport_key: str,
    home_stats: TeamStats,
    away_stats: TeamStats,
    league_size: int,
) -> list[StatisticalPick]:
    home_advantage = max(
        -1.0,
        min(
            1.0,
            (away_stats.position - home_stats.position) / max(league_size / 2, 1)
            + (home_stats.form_points - away_stats.form_points) / 15,
        ),
    )
    home_expected = (
        (home_stats.goals_for + away_stats.goals_against) / 2
    ) * math.exp(0.12 * home_advantage)
    away_expected = (
        (away_stats.goals_for + home_stats.goals_against) / 2
    ) * math.exp(-0.12 * home_advantage)
    home_goals = _poisson_probabilities(max(home_expected, 0.05))
    away_goals = _poisson_probabilities(max(away_expected, 0.05))
    outcomes = {
        "home": 0.0,
        "draw": 0.0,
        "away": 0.0,
        "over_1_5": 0.0,
        "over_2_5": 0.0,
        "under_3_5": 0.0,
    }
    for home_score, home_probability in enumerate(home_goals):
        for away_score, away_probability in enumerate(away_goals):
            probability = home_probability * away_probability
            total = home_score + away_score
            if home_score > away_score:
                outcomes["home"] += probability
            elif home_score == away_score:
                outcomes["draw"] += probability
            else:
                outcomes["away"] += probability
            if total > 1:
                outcomes["over_1_5"] += probability
            if total > 2:
                outcomes["over_2_5"] += probability
            if total < 4:
                outcomes["under_3_5"] += probability

    choices = [
        ("Total +1,5", "alternate_totals", "over", 1.5, outcomes["over_1_5"]),
        ("Total +2,5", "totals", "over", 2.5, outcomes["over_2_5"]),
        ("Total -3,5", "alternate_totals", "under", 3.5, outcomes["under_3_5"]),
        ("Vainqueur 1", "h2h", "home", None, outcomes["home"]),
        ("Vainqueur 2", "h2h", "away", None, outcomes["away"]),
        (
            "Double Chance 1X",
            "double_chance",
            "home_or_draw",
            None,
            outcomes["home"] + outcomes["draw"],
        ),
        (
            "Double Chance X2",
            "double_chance",
            "draw_or_away",
            None,
            outcomes["draw"] + outcomes["away"],
        ),
        (
            "Double Chance 12",
            "double_chance",
            "home_or_away",
            None,
            outcomes["home"] + outcomes["away"],
        ),
    ]
    return [
        StatisticalPick(
            event=event,
            sport_key=sport_key,
            pick=pick,
            market=market,
            outcome=outcome,
            point=point,
            confidence=confidence,
        )
        for pick, market, outcome, point, confidence in sorted(
            choices, key=lambda item: item[4], reverse=True
        )
    ]


def analyze_match(
    event: dict[str, Any],
    sport_key: str,
    home_stats: TeamStats,
    away_stats: TeamStats,
    league_size: int,
) -> StatisticalPick:
    return analyze_match_options(
        event, sport_key, home_stats, away_stats, league_size
    )[0]


def fetch_statistical_picks(
    api_key: str,
    target_dates: list[date],
    now: datetime,
) -> list[StatisticalPick]:
    if not target_dates:
        return []
    start, _ = date_window(target_dates[0], now)
    _, final_day = date_window(target_dates[-1], now)
    try:
        fixtures_payload = football_data_get(
            "/matches",
            {
                "dateFrom": start.date().isoformat(),
                "dateTo": final_day.date().isoformat(),
            },
            api_key,
        )
    except RuntimeError as exc:
        print(f"Information : impossible de charger les matchs football-data.org : {exc}")
        return []
    if not isinstance(fixtures_payload, dict) or not isinstance(
        fixtures_payload.get("matches"), list
    ):
        raise RuntimeError(
            "Réponse inattendue de l’API football-data.org pour /matches."
        )
    fixtures = fixtures_payload["matches"]
    by_competition: dict[str, list[dict[str, Any]]] = {}
    for fixture in fixtures:
        if not isinstance(fixture, dict):
            continue
        competition = fixture.get("competition")
        if not isinstance(competition, dict):
            continue
        competition_code = str(competition.get("code", ""))
        if competition_code in FOOTBALL_DATA_COMPETITIONS:
            by_competition.setdefault(competition_code, []).append(fixture)

    picks: list[StatisticalPick] = []
    history_end = now.astimezone(TIMEZONE).date().isoformat()
    for competition_code, competition_fixtures in by_competition.items():
        competition_key = FOOTBALL_DATA_COMPETITIONS[competition_code]
        season_starts = [
            str(fixture["season"].get("startDate", ""))
            for fixture in competition_fixtures
            if isinstance(fixture.get("season"), dict)
            and fixture["season"].get("startDate")
        ]
        history_start = min(season_starts) if season_starts else (
            now.astimezone(TIMEZONE).date() - timedelta(days=120)
        ).isoformat()
        try:
            standings = football_data_get(
                f"/competitions/{competition_code}/standings", {}, api_key
            )
            if not isinstance(standings, dict):
                raise RuntimeError(
                    f"Réponse inattendue de l’API football-data.org pour "
                    f"{competition_code}/standings."
                )
            history = football_data_get(
                f"/competitions/{competition_code}/matches",
                {
                    "dateFrom": history_start,
                    "dateTo": history_end,
                    "status": "FINISHED",
                    "limit": str(TEAM_MATCH_HISTORY_LIMIT),
                },
                api_key,
            )
            if not isinstance(history, dict) or not isinstance(
                history.get("matches"), list
            ):
                raise RuntimeError(
                    f"Réponse inattendue de l’API football-data.org pour "
                    f"{competition_code}/matches."
                )
        except RuntimeError as exc:
            print(
                f"Information : ligue football-data.org {competition_code} "
                f"ignorée après erreur : {exc}"
            )
            continue
        stats = team_statistics(standings, history["matches"])
        league_size = max(len(stats), 2)
        for fixture in competition_fixtures:
            try:
                match_time = parse_datetime(str(fixture["utcDate"]))
                local_date = match_time.astimezone(TIMEZONE).date()
                home_id = int(fixture["homeTeam"]["id"])
                away_id = int(fixture["awayTeam"]["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if (
                local_date not in target_dates
                or home_id not in stats
                or away_id not in stats
            ):
                continue
            picks.extend(
                analyze_match_options(
                    fixture, competition_key, stats[home_id], stats[away_id], league_size
                )
            )
    return sorted(
        picks,
        key=lambda pick: (
            -pick.confidence,
            str(pick.event.get("utcDate", "")),
        ),
    )


def api_get(
    path: str,
    params: dict[str, str],
    api_key: str,
    retry_rate_limit: bool = True,
) -> tuple[Any, dict[str, str]]:
    query = urlencode({**params, "apiKey": api_key})
    request_url = f"{API_BASE}{path}?{query}"
    rate_limit_retry = False
    while True:
        time.sleep(API_REQUEST_DELAY)
        try:
            with urlopen(request_url, timeout=30) as response:
                payload = json.loads(response.read().decode("utf-8"))
                headers = {key.lower(): value for key, value in response.headers.items()}
        except HTTPError as exc:
            message = exc.read().decode("utf-8", errors="replace").strip()
            exc.close()
            if (
                exc.code == 429
                and "EXCEEDED_FREQ_LIMIT" in message
                and not rate_limit_retry
                and retry_rate_limit
            ):
                rate_limit_retry = True
                time.sleep(API_RATE_LIMIT_RETRY_DELAY)
                continue
            raise RuntimeError(
                f"The Odds API a renvoyé HTTP {exc.code} pour {path}: "
                f"{message or exc.reason}"
            ) from exc
        except URLError as exc:
            raise RuntimeError(
                f"Connexion à The Odds API impossible : {exc.reason}"
            ) from exc
        except json.JSONDecodeError as exc:
            raise RuntimeError(f"Réponse JSON invalide de The Odds API ({path}).") from exc
        return payload, headers


def active_sports(api_key: str) -> dict[str, tuple[str, str]]:
    """Return active competitions from the prioritized odds list."""
    payload, _ = api_get("/sports", {}, api_key)
    if not isinstance(payload, list):
        raise RuntimeError("Réponse inattendue de l’API pour /sports.")

    discovered: dict[str, tuple[str, str]] = {}
    for item in payload:
        if not isinstance(item, dict):
            continue
        key = str(item.get("key", ""))
        if key not in ODDS_COMPETITION_PRIORITY:
            continue
        sport = SPORTS[key][0], str(item.get("title") or key)
        SPORT_BY_COMPETITION[sport[1].casefold()] = key
        if item.get("active") is True:
            discovered[key] = sport

    return {
        key: discovered[key]
        for key in ODDS_COMPETITION_PRIORITY
        if key in discovered
    }


def date_window(match_date: date, now: datetime) -> tuple[datetime, datetime]:
    local_start = datetime.combine(match_date, datetime_time.min, tzinfo=TIMEZONE)
    local_end = datetime.combine(
        match_date + timedelta(days=1), datetime_time.min, tzinfo=TIMEZONE
    )
    start = max(now, local_start.astimezone(timezone.utc))
    end = local_end.astimezone(timezone.utc) - timedelta(seconds=1)
    return start, end


def requested_markets(sport_key: str) -> tuple[str, ...]:
    return MARKETS if sport_key.startswith("soccer_") else NON_SOCCER_MARKETS


def sheet_date_counts(rows: list[list[str]]) -> dict[str, dict[str, list[list[str]]]]:
    if not rows:
        return {}
    indexes = {normalized(name): index for index, name in enumerate(rows[0])}
    date_index = indexes.get("date", -1)
    panel_index = indexes.get("type de case", -1)
    if date_index < 0 or panel_index < 0:
        raise RuntimeError("Colonnes Date et Type de Case introuvables dans Google Sheets.")

    grouped: dict[str, dict[str, list[list[str]]]] = {}
    for row in rows[1:]:
        if date_index >= len(row) or panel_index >= len(row):
            continue
        match_date = _sheet_date(row[date_index])
        if match_date is not None:
            grouped.setdefault(match_date.isoformat(), {}).setdefault(
                row[panel_index].strip(), []
            ).append(row)
    return grouped


def date_is_complete(panel_rows: dict[str, list[list[str]]]) -> bool:
    if set(panel_rows) != {"1", "2", "3"}:
        return False
    matches = [
        fixture_key_from_match(row[5].strip())
        for rows in panel_rows.values()
        for row in rows
        if len(row) > 5 and row[5].strip()
    ]
    return (
        all(len(panel_rows[number]) == 4 for number in ("1", "2", "3"))
        and len(matches) == 12
        and len({normalized(match) for match in matches}) == 12
    )


def date_is_replaceable(
    panel_rows: dict[str, list[list[str]]], now: datetime
) -> bool:
    rows = [row for panel in panel_rows.values() for row in panel]
    if not rows:
        return False
    current_time = now.astimezone(TIMEZONE)
    for row in rows:
        status = normalized(row[2] if len(row) > 2 else "")
        result = row[10].strip() if len(row) > 10 else ""
        start_time = _row_start_time(row)
        if (
            status not in {"", normalized("a venir")}
            or result
            or start_time is None
            or start_time <= current_time
        ):
            return False
    return True


def fetch_daily_panels(
    api_key: str,
    target_dates: list[date],
    now: datetime,
    sports: dict[str, tuple[str, str]],
    existing_rows: list[list[str]],
) -> tuple[dict[date, list[Panel]], list[str], int]:
    grouped = sheet_date_counts(existing_rows)
    panels_by_date: dict[date, list[Panel]] = {}
    remaining: list[str] = []
    odds_requests = 0

    for match_date in target_dates:
        if odds_requests >= MAX_ODDS_REQUESTS_PER_RUN:
            print(
                f"Information : quota de {MAX_ODDS_REQUESTS_PER_RUN} requêtes de "
                f"cotes atteint ; le {match_date.isoformat()} est ignoré."
            )
            continue
        existing_for_date = grouped.get(match_date.isoformat(), {})
        if existing_for_date:
            if not date_is_complete(existing_for_date):
                print(
                    f"Information : le {match_date.isoformat()} est déjà présent "
                    "dans Google Sheets ; aucun appel API ni modification."
                )
            continue

        start, end = date_window(match_date, now)
        if end < start:
            continue
        day_events: list[dict[str, Any]] = []
        sport_stats: list[tuple[str, int]] = []
        panels: list[Panel] = []
        for sport_key in sports:
            if odds_requests >= MAX_ODDS_REQUESTS_PER_RUN:
                break
            params = {
                "dateFormat": "iso",
                "commenceTimeFrom": iso_utc(start),
                "commenceTimeTo": iso_utc(end),
            }
            try:
                event_payload, _ = api_get(
                    f"/sports/{sport_key}/events", params, api_key
                )
            except RuntimeError as exc:
                print(f"Information : ligue {sport_key} ignorée : {exc}")
                sport_stats.append((sport_key, 0))
                continue
            if not isinstance(event_payload, list):
                raise RuntimeError(
                    f"Réponse inattendue de l’API pour {sport_key}/events."
                )
            if not event_payload:
                sport_stats.append((sport_key, 0))
                continue

            odds_requests += 1
            odds_params = {
                **params,
                "regions": "eu",
                "markets": ",".join(GENERAL_ODDS_MARKETS),
                "oddsFormat": "decimal",
            }
            try:
                odds_payload, headers = api_get(
                    f"/sports/{sport_key}/odds",
                    odds_params,
                    api_key,
                    retry_rate_limit=False,
                )
            except RuntimeError as exc:
                print(f"Information : cotes de la ligue {sport_key} ignorées : {exc}")
                continue
            if not isinstance(odds_payload, list):
                raise RuntimeError(
                    f"Réponse inattendue de l’API pour {sport_key}/odds."
                )
            if headers.get("x-requests-remaining") is not None:
                remaining.append(headers["x-requests-remaining"])
            sport_events = [
                event
                for event in odds_payload
                if isinstance(event, dict)
                and is_in_window(event.get("commence_time"), start, end)
            ]
            day_events.extend(sport_events)
            sport_selections = selections_from_events(sport_events, sports)
            sport_stats.append(
                (
                    sport_key,
                    sum(
                        selection.commence_time.astimezone(TIMEZONE).date()
                        == match_date
                        for selection in sport_selections
                    ),
                )
            )
            selections = selections_from_events(day_events, sports)
            day_selections = [
                selection
                for selection in selections
                if selection.commence_time.astimezone(TIMEZONE).date() == match_date
            ]
            panels = build_daily_panels(day_selections, existing_for_date)
            if all(
                len(existing_for_date.get(str(panel.number), []))
                + len(panel.selections)
                == 4
                for panel in panels
            ):
                break

        for sport_key, selection_count in sport_stats:
            print(
                f"{match_date.isoformat()} / {sport_key}: "
                f"{selection_count} sélection(s) admissible(s)."
            )
        day_selections = [
            selection for selection in selections_from_events(day_events, sports)
            if selection.commence_time.astimezone(TIMEZONE).date() == match_date
        ]
        panels = build_daily_panels(day_selections, existing_for_date)
        selected_matches = {
            fixture_key_from_match(row[5])
            for rows in existing_for_date.values()
            for row in rows
            if len(row) > 5 and row[5].strip()
        }
        selected_matches.update(
            fixture_key(selection.home, selection.away)
            for panel in panels
            for selection in panel.selections
        )
        selected_count = len(selected_matches)
        if selected_count < 12:
            print(
                f"Avertissement : {selected_count} sélection(s) unique(s) seulement "
                f"pour le {match_date.isoformat()} ; les panneaux disponibles "
                "seront tout de même publiés."
            )
        panels_by_date[match_date] = panels
    return panels_by_date, remaining, odds_requests


def is_in_window(value: Any, start: datetime, end: datetime) -> bool:
    if not isinstance(value, str):
        return False
    try:
        commence_time = parse_datetime(value)
    except ValueError:
        return False
    return start <= commence_time <= end


def outcome_key(name: str, home: str, away: str) -> str | None:
    normalized = name.strip().casefold()
    if normalized == home.strip().casefold():
        return "home"
    if normalized == away.strip().casefold():
        return "away"
    if normalized in {"draw", "tie"}:
        return "draw"
    if normalized == "over":
        return "over"
    if normalized == "under":
        return "under"
    return None


def fixture_key(home: str, away: str) -> str:
    return "|".join(sorted((normalized(home), normalized(away))))


def fixture_key_from_match(value: str) -> str:
    teams = value.split(" - ", 1)
    if len(teams) != 2:
        return normalized(value)
    return fixture_key(teams[0], teams[1])


def market_groups(event: dict[str, Any]) -> dict[tuple[str, float | None], dict[str, dict[str, float]]]:
    home = str(event.get("home_team", ""))
    away = str(event.get("away_team", ""))
    groups: dict[tuple[str, float | None], dict[str, dict[str, float]]] = {}
    for bookmaker in event.get("bookmakers", []):
        bookmaker_key = str(bookmaker.get("key") or bookmaker.get("title") or "")
        for market in bookmaker.get("markets", []):
            market_key = market.get("key")
            if market_key not in MARKETS:
                continue
            for outcome in market.get("outcomes", []):
                name = str(outcome.get("name", ""))
                key = (
                    _odds_outcome_key(name)
                    if market_key == "double_chance"
                    else outcome_key(name, home, away)
                )
                if key is None:
                    continue
                point = None
                if market_key in {"totals", "alternate_totals"}:
                    try:
                        point = float(outcome["point"])
                    except (KeyError, TypeError, ValueError):
                        continue
                try:
                    price = float(outcome["price"])
                except (KeyError, TypeError, ValueError):
                    continue
                if price <= 1:
                    continue
                group = groups.setdefault((market_key, point), {})
                prices = group.setdefault(bookmaker_key, {})
                prices[key] = price
    return groups


def quote_candidates(
    event: dict[str, Any],
    sport_key: str,
    sports: dict[str, tuple[str, str]] | None = None,
) -> list[Selection]:
    try:
        commence_time = parse_datetime(str(event["commence_time"]))
    except (KeyError, ValueError) as exc:
        raise ValueError(f"Match sans heure de début valide : {event!r}") from exc
    sport, competition = (sports or SPORTS)[sport_key]
    home = str(event.get("home_team", ""))
    away = str(event.get("away_team", ""))
    expected_h2h = {"home", "away", "draw"} if sport == "Football" else {"home", "away"}
    candidates: list[Selection] = []

    for (market_key, point), bookmaker_prices in market_groups(event).items():
        if market_key == "h2h":
            expected = expected_h2h
        elif market_key == "double_chance":
            expected = {"home_or_draw", "draw_or_away", "home_or_away"}
        else:
            expected = {"over", "under"}
        valid_books = [
            prices
            for prices in bookmaker_prices.values()
            if expected.issubset(prices)
        ]
        if len(valid_books) < MIN_BOOKMAKERS:
            continue
        fair_by_book = []
        for prices in valid_books:
            reciprocal_sum = sum(1 / prices[key] for key in expected)
            fair_by_book.append(
                {key: (1 / prices[key]) / reciprocal_sum for key in expected}
            )

        for key in expected:
            if (
                sport == "Football"
                and market_key in {"totals", "alternate_totals"}
                and not (
                    (market_key == "totals" and key == "over" and point == 2.5)
                    or (
                        market_key == "alternate_totals"
                        and key == "over"
                        and point == 1.5
                    )
                    or (
                        market_key == "alternate_totals"
                        and key == "under"
                        and point == 3.5
                    )
                )
            ):
                continue
            if market_key == "h2h" and key == "draw":
                continue
            quotes = [prices[key] for prices in valid_books]
            average_odds = statistics.mean(quotes)
            if not MIN_ODDS <= average_odds <= MAX_ODDS:
                continue
            probabilities = [fair[key] for fair in fair_by_book]
            if market_key == "h2h":
                pick = {"home": "Vainqueur 1", "away": "Vainqueur 2", "draw": "Match nul"}[key]
            elif market_key == "double_chance":
                pick = {
                    "home_or_draw": "Double Chance 1X",
                    "draw_or_away": "Double Chance X2",
                    "home_or_away": "Double Chance 12",
                }[key]
            else:
                sign = "+" if key == "over" else "-"
                pick = f"Total {sign}{format_line(float(point))}"
            candidates.append(
                Selection(
                    event_id=str(event.get("id", "")),
                    home=home,
                    away=away,
                    sport=sport,
                    competition=competition,
                    commence_time=commence_time,
                    pick=pick,
                    odds=average_odds,
                    probability=statistics.mean(probabilities),
                    bookmaker_count=len(valid_books),
                    consensus_spread=max(probabilities) - min(probabilities),
                    market=market_key,
                )
            )
    return candidates


def format_line(value: float) -> str:
    return f"{value:g}".replace(".", ",")


def selections_from_events(
    events: list[dict[str, Any]],
    sports: dict[str, tuple[str, str]] | None = None,
    initial_market_counts: dict[tuple[str, str], int] | None = None,
) -> list[Selection]:
    available_sports = sports or SPORTS
    candidates_by_event: dict[str, list[Selection]] = {}
    for event in events:
        sport_key = str(event.get("sport_key", ""))
        if sport_key not in available_sports:
            continue
        eligible = quote_candidates(event, sport_key, available_sports)
        if not eligible:
            continue
        event_id = str(event.get("id", ""))
        if not event_id:
            raise ValueError("The Odds API a retourné un match sans identifiant.")
        candidates_by_event[event_id] = eligible

    ranked_events = sorted(
        candidates_by_event.values(),
        key=lambda options: max(item.probability for item in options),
        reverse=True,
    )
    selections: list[Selection] = []
    market_counts = dict(initial_market_counts or {})
    used_fixtures: set[tuple[str, str]] = set()
    for options in ranked_events:
        options.sort(
            key=lambda selection: (
                -selection.probability,
                not selection.strong_consensus,
                -selection.bookmaker_count,
                selection.odds,
            )
        )
        for selection in options:
            local_date = selection.commence_time.astimezone(TIMEZONE).date().isoformat()
            fixture = (local_date, fixture_key(selection.home, selection.away))
            type_key = (local_date, market_type(selection.pick))
            if fixture in used_fixtures:
                break
            if market_counts.get(type_key, 0) >= MAX_PICKS_PER_MARKET_TYPE:
                continue
            selections.append(selection)
            used_fixtures.add(fixture)
            market_counts[type_key] = market_counts.get(type_key, 0) + 1
            break
    return sorted(
        selections,
        key=lambda selection: (-selection.probability, selection.commence_time),
    )


def _team_match_score(first: str, second: str) -> float:
    def cleaned(value: str) -> str:
        words = re.sub(r"[^a-z0-9]+", " ", normalized(value)).split()
        club_markers = {
            "olympique", "de", "ogc", "calcio", "gd", "cf", "sc", "sv",
            "fc", "ac", "as", "us", "rc", "rcd", "ud", "sd", "afc",
            "club", "1909", "1913", "1899", "05", "04",
        }
        while words and words[0] in club_markers:
            words.pop(0)
        while words and words[-1] in club_markers:
            words.pop()
        return " ".join(words)

    left, right = cleaned(first), cleaned(second)
    if not left or not right:
        return 0.0
    if left == right:
        return 1.0
    left_words, right_words = set(left.split()), set(right.split())
    overlap = len(left_words & right_words) / max(len(left_words), len(right_words))
    return max(overlap, difflib.SequenceMatcher(None, left, right).ratio())


def event_match_score(
    pick: StatisticalPick, odds_event: dict[str, Any]
) -> float | None:
    fixture = pick.event
    home = str(fixture.get("homeTeam", {}).get("name", ""))
    away = str(fixture.get("awayTeam", {}).get("name", ""))
    if _team_match_score(home, str(odds_event.get("home_team", ""))) < 0.65:
        return None
    if _team_match_score(away, str(odds_event.get("away_team", ""))) < 0.65:
        return None
    try:
        fixture_time = parse_datetime(str(fixture["utcDate"]))
        odds_time = parse_datetime(str(odds_event["commence_time"]))
    except (KeyError, ValueError):
        return None
    if abs(fixture_time - odds_time) > timedelta(hours=2):
        return None
    return (
        _team_match_score(home, str(odds_event.get("home_team", "")))
        + _team_match_score(away, str(odds_event.get("away_team", "")))
        - abs(fixture_time - odds_time).total_seconds() / 7200
    )


def _odds_outcome_key(name: str) -> str:
    key = re.sub(r"[^a-z0-9]+", " ", normalized(name)).strip()
    aliases = {
        "1x": "home_or_draw",
        "home draw": "home_or_draw",
        "home or draw": "home_or_draw",
        "x2": "draw_or_away",
        "draw away": "draw_or_away",
        "draw or away": "draw_or_away",
        "12": "home_or_away",
        "home away": "home_or_away",
        "home or away": "home_or_away",
        "home team": "home",
        "away team": "away",
        "over": "over",
        "under": "under",
    }
    return aliases.get(key, key)


def selected_market_quote(
    odds_event: dict[str, Any], pick: StatisticalPick
) -> tuple[float, int] | None:
    prices: list[float] = []
    home_name = normalized(odds_event.get("home_team", ""))
    away_name = normalized(odds_event.get("away_team", ""))

    if pick.market == "double_chance":
        for bookmaker in odds_event.get("bookmakers", []):
            direct_found = False
            for market in bookmaker.get("markets", []):
                if market.get("key") != "double_chance":
                    continue
                for outcome in market.get("outcomes", []):
                    if _odds_outcome_key(str(outcome.get("name", ""))) != pick.outcome:
                        continue
                    try:
                        direct_price = float(outcome["price"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if MIN_ODDS <= direct_price <= MAX_ODDS:
                        prices.append(direct_price)
                    direct_found = True
            if direct_found:
                continue
            h2h_outcomes: dict[str, float] = {}
            for market in bookmaker.get("markets", []):
                if market.get("key") != "h2h":
                    continue
                for outcome in market.get("outcomes", []):
                    name = normalized(outcome.get("name", ""))
                    try:
                        price = float(outcome["price"])
                    except (KeyError, TypeError, ValueError):
                        continue
                    if name == home_name:
                        h2h_outcomes["home"] = price
                    elif name == away_name:
                        h2h_outcomes["away"] = price
                    elif name in {"draw", "tie", "x"}:
                        h2h_outcomes["draw"] = price
            if not {"home", "draw", "away"}.issubset(h2h_outcomes):
                continue
            reciprocal_sum = sum(
                1 / h2h_outcomes[key] for key in ("home", "draw", "away")
                if h2h_outcomes[key] > 0
            )
            if reciprocal_sum <= 0:
                continue
            if pick.outcome == "home_or_draw":
                fair_probability = (
                    1 / h2h_outcomes["home"] + 1 / h2h_outcomes["draw"]
                ) / reciprocal_sum
            elif pick.outcome == "draw_or_away":
                fair_probability = (
                    1 / h2h_outcomes["draw"] + 1 / h2h_outcomes["away"]
                ) / reciprocal_sum
            elif pick.outcome == "home_or_away":
                fair_probability = (
                    1 / h2h_outcomes["home"] + 1 / h2h_outcomes["away"]
                ) / reciprocal_sum
            else:
                continue
            if fair_probability <= 0:
                continue
            double_chance_odds = 1 / fair_probability
            if MIN_ODDS <= double_chance_odds <= MAX_ODDS:
                prices.append(double_chance_odds)
        if not prices:
            return None
        return statistics.mean(prices), len(prices)

    for bookmaker in odds_event.get("bookmakers", []):
        for market in bookmaker.get("markets", []):
            if market.get("key") != pick.market:
                continue
            outcomes = market.get("outcomes", [])
            for outcome in outcomes:
                name = str(outcome.get("name", ""))
                outcome_key = _odds_outcome_key(name)
                normalized_name = normalized(name)
                if normalized_name == home_name:
                    outcome_key = "home"
                elif normalized_name == away_name:
                    outcome_key = "away"
                elif normalized_name in {"draw", "tie"}:
                    outcome_key = "draw"
                if outcome_key != pick.outcome:
                    continue
                if pick.point is not None:
                    try:
                        if float(outcome.get("point")) != pick.point:
                            continue
                    except (TypeError, ValueError):
                        continue
                try:
                    price = float(outcome["price"])
                except (KeyError, TypeError, ValueError):
                    continue
                if MIN_ODDS <= price <= MAX_ODDS:
                    prices.append(price)
    if not prices:
        return None
    return statistics.mean(prices), len(prices)


def market_type(pick: str) -> str:
    label = normalized(pick)
    if label.startswith("double chance"):
        return "double chance"
    if label.startswith("vainqueur"):
        return "1n2"
    if label.startswith("total +1,5"):
        return "total +1,5"
    if label.startswith("total +2,5"):
        return "total +2,5"
    if label.startswith("total -3,5"):
        return "total -3,5"
    return label


def verify_statistical_picks(
    api_key: str,
    picks: list[StatisticalPick],
    target_dates: list[date],
    now: datetime,
    sports: dict[str, tuple[str, str]],
    max_odds_requests: int | None = None,
    max_picks_by_date: dict[date, int] | None = None,
    initial_market_counts_by_date: dict[date, dict[str, int]] | None = None,
) -> tuple[dict[date, list[Selection]], list[str], int]:
    odds_limit = (
        MAX_ODDS_REQUESTS_PER_RUN
        if max_odds_requests is None
        else max(0, min(max_odds_requests, MAX_ODDS_REQUESTS_PER_RUN))
    )
    ranked: dict[date, dict[str, list[StatisticalPick]]] = {}
    for pick in picks:
        try:
            local_date = parse_datetime(str(pick.event["utcDate"])).astimezone(
                TIMEZONE
            ).date()
        except (KeyError, ValueError):
            continue
        if local_date in target_dates:
            home = str(pick.event.get("homeTeam", {}).get("name", ""))
            away = str(pick.event.get("awayTeam", {}).get("name", ""))
            ranked.setdefault(local_date, {}).setdefault(
                fixture_key(home, away), []
            ).append(pick)
    shortlist = {
        match_date: sorted(
            day_picks.items(),
            key=lambda item: (
                -max(pick.confidence for pick in item[1]),
                str(item[1][0].event.get("utcDate", "")),
            ),
        )[: max(
            0,
            min(
                MAX_STATISTICAL_PICKS_PER_DAY,
                (max_picks_by_date or {}).get(
                    match_date, MAX_STATISTICAL_PICKS_PER_DAY
                ),
            ),
        )]
        for match_date, day_picks in ranked.items()
    }
    selected_picks = [
        pick
        for match_date in target_dates
        for _, options in shortlist.get(match_date, [])
        for pick in options
    ]
    events_by_sport: dict[str, list[dict[str, Any]]] = {}
    remaining: list[str] = []
    if selected_picks:
        start, _ = date_window(target_dates[0], now)
        _, end = date_window(target_dates[-1], now)
        for sport_key in dict.fromkeys(pick.sport_key for pick in selected_picks):
            try:
                payload, _ = api_get(
                    f"/sports/{sport_key}/events",
                    {
                        "dateFormat": "iso",
                        "commenceTimeFrom": iso_utc(start),
                        "commenceTimeTo": iso_utc(end),
                    },
                    api_key,
                )
            except RuntimeError as exc:
                print(f"Information : événements de la ligue {sport_key} ignorés : {exc}")
                continue
            if not isinstance(payload, list):
                raise RuntimeError(
                    f"Réponse inattendue de l’API pour {sport_key}/events."
                )
            events_by_sport[sport_key] = [
                event for event in payload if isinstance(event, dict)
            ]

    selections_by_date: dict[date, list[Selection]] = {}
    odds_requests = 0
    used_event_ids: set[str] = set()
    market_counts = {
        match_date: dict(counts)
        for match_date, counts in (initial_market_counts_by_date or {}).items()
    }
    for match_date in target_dates:
        for _, options in shortlist.get(match_date, []):
            if odds_requests >= odds_limit:
                print(
                    f"Information : plafond de {odds_limit} requêtes "
                    "payantes atteint ; les vérifications restantes sont ignorées."
                )
                break
            reference = max(options, key=lambda item: item.confidence)
            matches = [
                (event_match_score(reference, event), event)
                for event in events_by_sport.get(reference.sport_key, [])
            ]
            matches = [
                (score, event)
                for score, event in matches
                if score is not None and str(event.get("id", "")) not in used_event_ids
            ]
            if not matches:
                print(
                    f"Information : aucune correspondance The Odds API pour "
                    f"{reference.event.get('homeTeam', {}).get('name', '?')} - "
                    f"{reference.event.get('awayTeam', {}).get('name', '?')}."
                )
                continue
            _, odds_event = max(matches, key=lambda item: item[0])
            event_id = str(odds_event.get("id", ""))
            if not event_id:
                continue
            used_event_ids.add(event_id)
            odds_requests += 1
            try:
                odds_payload, headers = api_get(
                    f"/sports/{reference.sport_key}/events/{event_id}/odds",
                    {
                        "regions": "eu",
                        "markets": ",".join(requested_markets(reference.sport_key)),
                        "oddsFormat": "decimal",
                    },
                    api_key,
                    retry_rate_limit=False,
                )
            except RuntimeError as exc:
                print(
                    f"Information : vérification du match {event_id} ignorée : {exc}"
                )
                continue
            if headers.get("x-requests-remaining") is not None:
                remaining.append(headers["x-requests-remaining"])
            if isinstance(odds_payload, list):
                odds_event = next(
                    (
                        event for event in odds_payload
                        if isinstance(event, dict)
                    ),
                    odds_event,
                )
            elif isinstance(odds_payload, dict):
                odds_event = odds_payload
            else:
                raise RuntimeError(
                    f"Réponse inattendue de l’API pour l’événement {event_id}."
                )
            selected_option: StatisticalPick | None = None
            quote: tuple[float, int] | None = None
            counts = market_counts.setdefault(match_date, {})
            for option in sorted(
                options, key=lambda item: item.confidence, reverse=True
            ):
                option_type = market_type(option.pick)
                if counts.get(option_type, 0) >= MAX_PICKS_PER_MARKET_TYPE:
                    continue
                option_quote = selected_market_quote(odds_event, option)
                if option_quote is not None:
                    selected_option = option
                    quote = option_quote
                    break
            if selected_option is None or quote is None:
                print(
                    f"Information : aucun marché admissible entre "
                    f"{MIN_ODDS:.2f} et {MAX_ODDS:.2f} pour "
                    f"{odds_event.get('home_team', '?')} - "
                    f"{odds_event.get('away_team', '?')}."
                )
                continue
            odds, bookmaker_count = quote
            commence_time = parse_datetime(str(odds_event["commence_time"]))
            sport, competition = sports[selected_option.sport_key]
            selections_by_date.setdefault(match_date, []).append(
                Selection(
                    event_id=event_id,
                    home=str(odds_event.get("home_team", "")),
                    away=str(odds_event.get("away_team", "")),
                    sport=sport,
                    competition=competition,
                    commence_time=commence_time,
                    pick=selected_option.pick,
                    odds=odds,
                    probability=selected_option.confidence,
                    bookmaker_count=bookmaker_count,
                    consensus_spread=0.0,
                    market=selected_option.market,
                )
            )
            option_type = market_type(selected_option.pick)
            counts[option_type] = counts.get(option_type, 0) + 1
            if len(selections_by_date[match_date]) >= 12:
                break
    return selections_by_date, remaining, odds_requests


def fetch_fallback_selections(
    api_key: str,
    target_dates: list[date],
    now: datetime,
    max_odds_requests: int = MAX_ODDS_REQUESTS_PER_RUN,
    initial_selections: dict[date, list[Selection]] | None = None,
    existing_panels_by_date: dict[
        date, dict[str, list[list[str]]]
    ] | None = None,
) -> tuple[dict[date, list[Selection]], list[str], int]:
    """Fetch free event lists and fill panels with bounded league odds requests."""
    odds_limit = max(0, min(max_odds_requests, MAX_ODDS_REQUESTS_PER_RUN))
    try:
        active = active_sports(api_key)
    except RuntimeError as exc:
        print(f"Information : compétitions de secours indisponibles : {exc}")
        return {}, [], 0
    sports = {key: active[key] for key in FALLBACK_SPORT_KEYS if key in active}
    if not sports:
        print("Information : aucune compétition complémentaire n’est active.")
        return {}, [], 0

    events_by_date: dict[date, dict[str, list[dict[str, Any]]]] = {}
    for match_date in target_dates:
        start, end = date_window(match_date, now)
        if end < start:
            continue
        params = {
            "dateFormat": "iso",
            "commenceTimeFrom": iso_utc(start),
            "commenceTimeTo": iso_utc(end),
        }
        for sport_key in sports:
            try:
                payload, _ = api_get(
                    f"/sports/{sport_key}/events", params, api_key
                )
            except RuntimeError as exc:
                print(f"Information : événements de la ligue {sport_key} ignorés : {exc}")
                continue
            if not isinstance(payload, list):
                raise RuntimeError(
                    f"Réponse inattendue de l’API pour {sport_key}/events."
                )
            for event in payload:
                if not isinstance(event, dict):
                    continue
                event_id = str(event.get("id", ""))
                if not event_id or not is_in_window(
                    event.get("commence_time"), start, end
                ):
                    continue
                events = events_by_date.setdefault(match_date, {}).setdefault(
                    sport_key, []
                )
                if all(str(existing.get("id", "")) != event_id for existing in events):
                    events.append({**event, "sport_key": sport_key})

    combined_selections = {
        match_date: list((initial_selections or {}).get(match_date, []))
        for match_date in target_dates
    }
    selections_by_date: dict[date, list[Selection]] = {}

    def panel_selection_count(match_date: date) -> int:
        existing_panels = (existing_panels_by_date or {}).get(match_date, {})
        existing_count = sum(len(rows) for rows in existing_panels.values())
        return existing_count + sum(
            len(panel.selections)
            for panel in build_daily_panels(
                combined_selections[match_date], existing_panels
            )
        )

    remaining_credits: list[str] = []
    odds_requests = 0
    for match_date in target_dates:
        for sport_key in sports:
            candidates = events_by_date.get(match_date, {}).get(sport_key, [])
            for event in candidates:
                if panel_selection_count(match_date) >= 12:
                    break
                if odds_requests >= odds_limit:
                    break
                event_id = str(event.get("id", ""))
                if not event_id:
                    continue
                odds_requests += 1
                try:
                    odds_event, headers = api_get(
                        f"/sports/{sport_key}/events/{event_id}/odds",
                        {
                            "regions": "eu",
                            "markets": ",".join(requested_markets(sport_key)),
                            "oddsFormat": "decimal",
                        },
                        api_key,
                        retry_rate_limit=False,
                    )
                except RuntimeError as exc:
                    print(
                        f"Information : vérification du match {event_id} ignorée : {exc}"
                    )
                    continue
                if headers.get("x-requests-remaining") is not None:
                    remaining_credits.append(headers["x-requests-remaining"])
                if isinstance(odds_event, list):
                    odds_event = next(
                        (item for item in odds_event if isinstance(item, dict)), None
                    )
                if not isinstance(odds_event, dict):
                    print(
                        f"Information : réponse de cotes invalide pour le match {event_id}."
                    )
                    continue
                odds_event = {**odds_event, "sport_key": sport_key}
                existing_market_counts: dict[tuple[str, str], int] = {}
                for rows in (existing_panels_by_date or {}).get(
                    match_date, {}
                ).values():
                    for row in rows:
                        if len(row) <= 6:
                            continue
                        type_key = (
                            match_date.isoformat(),
                            market_type(row[6]),
                        )
                        existing_market_counts[type_key] = (
                            existing_market_counts.get(type_key, 0) + 1
                        )
                for existing_selection in combined_selections[match_date]:
                    local_date = existing_selection.commence_time.astimezone(
                        TIMEZONE
                    ).date().isoformat()
                    type_key = (local_date, market_type(existing_selection.pick))
                    existing_market_counts[type_key] = (
                        existing_market_counts.get(type_key, 0) + 1
                    )
                selections = selections_from_events(
                    [odds_event], sports, existing_market_counts
                )
                for selection in selections:
                    current_count = panel_selection_count(match_date)
                    combined_selections[match_date].append(selection)
                    if panel_selection_count(match_date) == current_count:
                        combined_selections[match_date].pop()
                        continue
                    selections_by_date.setdefault(match_date, []).append(selection)
                    type_key = (
                        match_date.isoformat(), market_type(selection.pick)
                    )
                    existing_market_counts[type_key] = (
                        existing_market_counts.get(type_key, 0) + 1
                    )
                    break
    return selections_by_date, remaining_credits, odds_requests


def average_probability(selections: list[Selection]) -> float:
    if not selections:
        return 0.0
    return statistics.mean(selection.probability for selection in selections)


def choose_panel(panel_choices: list[Panel], max_football: int) -> Panel | None:
    available = [
        panel
        for panel in panel_choices
        if sum(item.sport == "Football" for item in panel.selections) < max_football
    ]
    if not available:
        return None
    return min(
        available,
        key=lambda panel: (
            sum(item.sport == "Football" for item in panel.selections),
            average_probability(panel.selections),
            panel.number,
        ),
    )


def build_panels(selections: list[Selection]) -> list[Panel]:
    panels = [Panel(number=index, selections=[]) for index in (1, 2, 3)]
    football = [item for item in selections if item.sport == "Football"]
    basketball = [
        item
        for item in selections
        if item.sport == "Basketball"
        and item.probability > MIN_BASKETBALL_PROBABILITY
        and item.odds <= 1.32
        and item.strong_consensus
    ]
    used_events: set[str] = set()
    used_matches: set[str] = set()

    for selection in football:
        match = fixture_key(selection.home, selection.away)
        if match in used_matches:
            continue
        panel = choose_panel(panels, max_football=3)
        if panel is None:
            break
        panel.selections.append(selection)
        used_events.add(selection.event_id)
        used_matches.add(match)

    for selection in basketball:
        match = fixture_key(selection.home, selection.away)
        if selection.event_id in used_events or match in used_matches:
            continue
        available = [
            panel
            for panel in panels
            if not any(item.sport == "Basketball" for item in panel.selections)
            and len(panel.selections) < 4
        ]
        if not available:
            break
        panel = min(
            available,
            key=lambda item: (average_probability(item.selections), item.number),
        )
        panel.selections.append(selection)
        used_events.add(selection.event_id)
        used_matches.add(match)

    extra_football = [
        item for item in football if item.event_id not in used_events
    ]
    for selection in extra_football:
        match = fixture_key(selection.home, selection.away)
        if match in used_matches:
            continue
        available = [
            panel
            for panel in panels
            if len(panel.selections) < 4
            and not any(item.sport == "Basketball" for item in panel.selections)
        ]
        if not available:
            break
        panel = min(
            available,
            key=lambda item: (len(item.selections), average_probability(item.selections), item.number),
        )
        panel.selections.append(selection)
        used_events.add(selection.event_id)
        used_matches.add(match)

    for selection in basketball:
        match = fixture_key(selection.home, selection.away)
        if selection.event_id in used_events or match in used_matches:
            continue
        available = [
            panel
            for panel in panels
            if len(panel.selections) < 4
            and sum(item.sport == "Basketball" for item in panel.selections) < 2
        ]
        if not available:
            break
        panel = min(
            available,
            key=lambda item: (len(item.selections), average_probability(item.selections), item.number),
        )
        panel.selections.append(selection)
        used_events.add(selection.event_id)
        used_matches.add(match)

    for panel in panels:
        panel.selections.sort(
            key=lambda selection: (-selection.probability, selection.commence_time)
        )
    return panels


def build_daily_panels(
    selections: list[Selection],
    existing_panels: dict[str, list[list[str]]],
) -> list[Panel]:
    """Assign only new picks to the remaining slots without replacing sheet rows."""
    panels = [Panel(number=index, selections=[]) for index in (1, 2, 3)]
    football_counts = {number: 0 for number in (1, 2, 3)}
    basketball_counts = {number: 0 for number in (1, 2, 3)}
    occupied_counts = {number: 0 for number in (1, 2, 3)}
    market_counts: dict[str, int] = {}
    existing_matches: set[str] = set()

    for panel in panels:
        rows = existing_panels.get(str(panel.number), [])
        if len(rows) > 4:
            raise RuntimeError(
                f"Le panneau {panel.number} contient déjà plus de 4 matchs."
            )
        for row in rows:
            discipline = normalized(row[3] if len(row) > 3 else "")
            if discipline == normalized("Basketball"):
                basketball_counts[panel.number] += 1
            elif discipline == normalized("Football"):
                football_counts[panel.number] += 1
            else:
                raise RuntimeError(
                    f"Discipline invalide dans le panneau {panel.number}."
                )
            occupied_counts[panel.number] += 1
            if len(row) > 6:
                row_market_type = market_type(row[6])
                market_counts[row_market_type] = (
                    market_counts.get(row_market_type, 0) + 1
                )
            if len(row) > 5:
                existing_matches.add(fixture_key_from_match(row[5]))

    if any(
        football_counts[number] > 4 or basketball_counts[number] > 2
        for number in (1, 2, 3)
    ):
        raise RuntimeError("La composition d’un panneau existant ne peut pas être complétée.")

    used_events: set[str] = set()
    used_matches = set(existing_matches)
    candidates = [
        selection
        for selection in selections
        if fixture_key(selection.home, selection.away) not in existing_matches
    ]
    football = [item for item in candidates if item.sport == "Football"]
    basketball = [
        item
        for item in candidates
        if item.sport == "Basketball"
        and item.probability > MIN_BASKETBALL_PROBABILITY
        and item.odds <= 1.32
        and item.strong_consensus
    ]

    def add_next(panel_number: int, choices: list[Selection]) -> bool:
        panel = panels[panel_number - 1]
        for selection in choices:
            match = fixture_key(selection.home, selection.away)
            if selection.event_id in used_events or match in used_matches:
                continue
            selection_market_type = market_type(selection.pick)
            if (
                market_counts.get(selection_market_type, 0)
                >= MAX_PICKS_PER_MARKET_TYPE
            ):
                continue
            panel.selections.append(selection)
            used_events.add(selection.event_id)
            used_matches.add(match)
            market_counts[selection_market_type] = (
                market_counts.get(selection_market_type, 0) + 1
            )
            occupied_counts[panel_number] += 1
            if selection.sport == "Football":
                football_counts[panel_number] += 1
            else:
                basketball_counts[panel_number] += 1
            return True
        return False

    while True:
        available = [
            panel
            for panel in panels
            if football_counts[panel.number] < 3
            and occupied_counts[panel.number] < 4
        ]
        if not available:
            break
        panel = min(
            available,
            key=lambda item: (football_counts[item.number], item.number),
        )
        if not add_next(panel.number, football):
            break

    for panel in panels:
        number = panel.number
        if (
            football_counts[number] == 3
            and basketball_counts[number] == 0
            and occupied_counts[number] < 4
        ):
            add_next(number, basketball)

    for panel in panels:
        number = panel.number
        while (
            football_counts[number] < (3 if basketball_counts[number] else 4)
            and occupied_counts[number] < 4
            and add_next(number, football)
        ):
            pass

    while True:
        available = [
            panel
            for panel in panels
            if basketball_counts[panel.number] < 2
            and occupied_counts[panel.number] < 4
        ]
        if not available:
            break
        panel = min(
            available,
            key=lambda item: (
                occupied_counts[item.number],
                basketball_counts[item.number],
                item.number,
            ),
        )
        if not add_next(panel.number, basketball):
            break

    for panel in panels:
        panel.selections.sort(
            key=lambda selection: (-selection.probability, selection.commence_time)
        )
    return panels


def format_odds(value: float) -> str:
    return f"{value:.2f}".replace(".", ",")


def display_panels(panels: list[Panel]) -> None:
    for panel in panels:
        print(
            f"\nPRONOS {panel.number} — {len(panel.selections)} match(s) "
            f"| Cote cumulée : {format_odds(panel.total_odds) if panel.selections else '—'}"
        )
        if not panel.selections:
            print("  Aucune sélection répond aux critères.")
            continue
        for selection in panel.selections:
            local_time = selection.commence_time.astimezone(TIMEZONE)
            print(
                f"  {local_time:%Y-%m-%d %H:%M} — {selection.home} - {selection.away}"
                f" | {selection.pick} @ {format_odds(selection.odds)}"
                f" | probabilité corrigée {selection.probability:.1%}"
                f" | {selection.bookmaker_count} bookmakers"
            )


def panels_to_sheet_rows(panels: list[Panel]) -> list[list[str]]:
    rows = [list(SHEET_HEADERS)]
    for panel in panels:
        by_date: dict[str, list[Selection]] = {}
        for selection in panel.selections:
            match_date = selection.commence_time.astimezone(TIMEZONE)
            by_date.setdefault(match_date.strftime("%Y-%m-%d"), []).append(selection)
        for match_date, day_selections in sorted(by_date.items()):
            total_odds = 1.0
            for selection in day_selections:
                total_odds *= selection.odds
            for selection in day_selections:
                local_time = selection.commence_time.astimezone(TIMEZONE)
                rows.append(
                    [
                        match_date,
                        str(panel.number),
                        "À venir",
                        selection.sport,
                        selection.competition,
                        f"{selection.home} - {selection.away}",
                        selection.pick,
                        format_odds(selection.odds),
                        local_time.strftime("%H:%M"),
                        format_odds(total_odds),
                        "",
                        "",
                    ]
                )
    return rows


def normalized(value: Any) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    return "".join(char for char in text if not unicodedata.combining(char)).casefold().strip()


def match_key(row: list[str], indexes: dict[str, int]) -> tuple[str, str]:
    match = row[indexes["Match"]] if indexes["Match"] < len(row) else ""
    return (
        row[indexes["Date"]] if indexes["Date"] < len(row) else "",
        fixture_key_from_match(match),
    )


def merge_sheet_rows(
    existing_rows: list[list[str]],
    new_rows: list[list[str]],
    now: datetime,
    replace_dates: set[date] | None = None,
) -> list[list[str]]:
    """Keep recent history and append only unlocked, non-duplicate upcoming picks."""
    header = list(SHEET_HEADERS)
    if existing_rows:
        source_header = existing_rows[0]
        source_indexes = {normalized(name): index for index, name in enumerate(source_header)}
    else:
        source_header = header
        source_indexes = {normalized(name): index for index, name in enumerate(header)}

    def normalize_row(row: list[str]) -> list[str]:
        return [
            row[source_indexes.get(normalized(name), -1)]
            if source_indexes.get(normalized(name), -1) >= 0
            and source_indexes[normalized(name)] < len(row)
            else ""
            for name in header
        ]

    old_data = [normalize_row(row) for row in existing_rows[1:] if any(row)]
    new_grouped = sheet_date_counts(new_rows) if len(new_rows) > 1 else {}
    dates_to_replace = {
        match_date.isoformat()
        for match_date in (replace_dates or set())
        if date_is_complete(new_grouped.get(match_date.isoformat(), {}))
    }
    cutoff = now.astimezone(TIMEZONE).date() - timedelta(days=10)
    kept_rows = [
        row
        for row in old_data
        if (
            (
                not row[0]
                or not _sheet_date(row[0])
                or _sheet_date(row[0]) >= cutoff
            )
            and row[0] not in dates_to_replace
        )
    ]
    indexes = {name: index for index, name in enumerate(header)}
    existing_keys = {match_key(row, indexes) for row in kept_rows}
    panel_rows: dict[tuple[str, str], list[list[str]]] = {}
    locked_panels: set[tuple[str, str]] = set()
    today = now.astimezone(TIMEZONE).date()
    last_generation_date = today + timedelta(days=2)

    for row in kept_rows:
        panel_key = (row[indexes["Date"]], row[indexes["Type de Case"]])
        row_date = _sheet_date(row[indexes["Date"]])
        if row_date and today <= row_date <= last_generation_date:
            panel_rows.setdefault(panel_key, []).append(row)
            status = normalized(row[indexes["Statut global"]])
            has_result = bool(row[indexes["Résultat"]])
            starts_at = _row_start_time(row)
            if (
                status not in {"", normalized("À venir")}
                or has_result
                or (starts_at is not None and starts_at <= now.astimezone(TIMEZONE))
            ):
                locked_panels.add(panel_key)

    complete_dates = {
        match_date
        for match_date, panels in sheet_date_counts([header, *kept_rows]).items()
        if date_is_complete(panels)
    }
    new_indexes = {normalized(name): index for index, name in enumerate(new_rows[0])}
    date_counts: dict[str, int] = {}
    for row in kept_rows:
        date_counts[row[indexes["Date"]]] = date_counts.get(row[indexes["Date"]], 0) + 1
    added_rows = 0
    for raw_row in new_rows[1:]:
        row = normalize_row_from(raw_row, new_indexes)
        date_value = row[indexes["Date"]]
        row_date = _sheet_date(date_value)
        if row_date is None or not today <= row_date <= last_generation_date:
            continue
        if date_value in complete_dates or date_counts.get(date_value, 0) >= 12:
            continue
        key = match_key(row, indexes)
        if not key[1] or key in existing_keys:
            continue
        panel_key = (row[indexes["Date"]], row[indexes["Type de Case"]])
        current_panel_rows = panel_rows.get(panel_key, [])
        if panel_key in locked_panels or len(current_panel_rows) >= 4:
            continue
        kept_rows.append(row)
        panel_rows.setdefault(panel_key, []).append(row)
        existing_keys.add(key)
        date_counts[date_value] = date_counts.get(date_value, 0) + 1
        added_rows += 1

    print(f"Google Sheets : {added_rows} nouveau(x) match(s) ajouté(s), historique conservé.")
    return [header, *kept_rows]


def normalize_row_from(row: list[str], indexes: dict[str, int]) -> list[str]:
    return [
        row[indexes[normalized(name)]]
        if normalized(name) in indexes and indexes[normalized(name)] < len(row)
        else ""
        for name in SHEET_HEADERS
    ]


def _sheet_date(value: str) -> date | None:
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None


def _row_start_time(row: list[str]) -> datetime | None:
    match_date = _sheet_date(row[0])
    if match_date is None:
        return None
    try:
        match_time = datetime.strptime(row[8], "%H:%M").time()
    except (IndexError, ValueError):
        return None
    return datetime.combine(match_date, match_time, tzinfo=TIMEZONE)


def google_credentials_ready() -> bool:
    credentials_json = os.environ.get("GOOGLE_CREDENTIALS_JSON")
    credentials_path = Path("credentials.json")
    if credentials_json:
        try:
            value = json.loads(credentials_json)
        except json.JSONDecodeError as exc:
            raise RuntimeError("GOOGLE_CREDENTIALS_JSON n’est pas un JSON valide.") from exc
        if not isinstance(value, dict):
            raise RuntimeError("GOOGLE_CREDENTIALS_JSON doit contenir un objet JSON.")
        return True
    if credentials_path.is_file():
        return True
    raise RuntimeError(
        "Identifiants Google absents : fournissez GOOGLE_CREDENTIALS_JSON "
        "ou placez credentials.json à la racine du dépôt."
    )


def open_google_worksheet():
    try:
        import gspread
    except ImportError as exc:
        raise RuntimeError(
            "gspread n’est pas installé. Lancez : pip install -r requirements.txt"
        ) from exc

    credentials_json = os.environ.get("GOOGLE_CREDENTIALS_JSON")
    try:
        if credentials_json:
            client = gspread.service_account_from_dict(json.loads(credentials_json))
        else:
            client = gspread.service_account(filename="credentials.json")
        spreadsheet_id = os.environ.get("GOOGLE_SHEET_ID", DEFAULT_SPREADSHEET_ID)
        spreadsheet = client.open_by_key(spreadsheet_id)
        worksheet_name = os.environ.get("GOOGLE_SHEET_NAME")
        worksheet = (
            spreadsheet.worksheet(worksheet_name)
            if worksheet_name
            else spreadsheet.sheet1
        )
        return worksheet
    except (gspread.exceptions.GSpreadException, OSError, ValueError) as exc:
        raise RuntimeError(f"Accès à Google Sheets impossible : {exc}") from exc


def write_google_sheet(
    rows: list[list[str]],
    now: datetime | None = None,
    worksheet: Any | None = None,
    required_dates: list[date] | None = None,
    replace_dates: set[date] | None = None,
) -> None:
    worksheet = worksheet or open_google_worksheet()
    old_values = worksheet.get_all_values()
    current_time = now or datetime.now(timezone.utc)
    merged_rows = merge_sheet_rows(
        old_values, rows, current_time, replace_dates=replace_dates
    )
    if required_dates:
        grouped = sheet_date_counts(merged_rows)
        incomplete = [
            match_date.isoformat()
            for match_date in required_dates
            if not date_is_complete(grouped.get(match_date.isoformat(), {}))
        ]
        if incomplete:
            source_indexes = {}
            if old_values:
                source_indexes = {
                    normalized(name): index
                    for index, name in enumerate(old_values[0])
                }
            locked_dates: set[str] = set()
            for raw_row in old_values[1:]:
                row = normalize_row_from(raw_row, source_indexes)
                match_date = _sheet_date(row[0])
                if match_date is None or match_date.isoformat() not in incomplete:
                    continue
                status = normalized(row[2])
                starts_at = _row_start_time(row)
                if (
                    status not in {"", normalized("À venir")}
                    or bool(row[10])
                    or (
                        starts_at is not None
                        and starts_at <= current_time.astimezone(TIMEZONE)
                    )
                ):
                    locked_dates.add(match_date.isoformat())
            if locked_dates:
                print(
                    "Information : les dates suivantes restent incomplètes, car les "
                    "matchs déjà enregistrés et verrouillés ne peuvent pas être modifiés : "
                    + ", ".join(sorted(locked_dates))
                )
                return
            else:
                raise RuntimeError(
                    "Les dates suivantes restent incomplètes : "
                    + ", ".join(incomplete)
                )
    old_count = len(old_values)
    row_count = len(merged_rows)
    padded_rows = [
        row + [""] * (len(SHEET_HEADERS) - len(row))
        for row in merged_rows
    ]
    worksheet.update(
        values=padded_rows,
        range_name=f"A1:L{row_count}",
        value_input_option="RAW",
    )
    if old_count > row_count:
        worksheet.batch_clear([f"A{row_count + 1}:L{old_count}"])
    print(
        f"Google Sheets mis à jour : {len(merged_rows) - 1} match(s) conservés, "
        f"onglet « {worksheet.title} »."
    )


def completed_score(event: dict[str, Any], home: str, away: str) -> tuple[int, int] | None:
    scores = event.get("scores")
    if not event.get("completed") or not isinstance(scores, list):
        return None
    by_name = {
        normalized(item.get("name")): item.get("score")
        for item in scores
        if isinstance(item, dict)
    }
    try:
        home_score = int(by_name[normalized(home)])
        away_score = int(by_name[normalized(away)])
    except (KeyError, TypeError, ValueError):
        return None
    return home_score, away_score


def evaluate_pick(pick: str, home_score: int, away_score: int) -> str:
    label = normalized(pick)
    if label in {"vainqueur 1", "victoire domicile", "1"}:
        return "Gagné" if home_score > away_score else "Perdu"
    if label in {"vainqueur 2", "victoire exterieur", "2"}:
        return "Gagné" if away_score > home_score else "Perdu"
    if label in {"match nul", "nul", "x"}:
        return "Gagné" if home_score == away_score else "Perdu"
    if "double chance" in label:
        choice = label.replace("double chance", "").strip()
        if choice in {"1", "1x"}:
            won = home_score >= away_score
        elif choice in {"2", "x2"}:
            won = away_score >= home_score
        elif choice == "12":
            won = home_score != away_score
        else:
            return ""
        return "Gagné" if won else "Perdu"
    total = re.search(r"total\s*([+-])\s*(\d+(?:[,.]\d+)?)", label)
    if total:
        threshold = float(total.group(2).replace(",", "."))
        actual = home_score + away_score
        if actual == threshold:
            return "Remboursé"
        won = actual > threshold if total.group(1) == "+" else actual < threshold
        return "Gagné" if won else "Perdu"
    return ""


def update_sheet_results(api_key: str) -> int:
    worksheet = open_google_worksheet()
    values = worksheet.get_all_values()
    if not values:
        print("Google Sheets ne contient aucune ligne à mettre à jour.")
        return 0
    header = values[0]
    columns = {normalized(name): index for index, name in enumerate(header)}
    required = (
        "discipline", "competition", "match", "prono", "statut global",
        "resultat", "score",
    )
    if any(name not in columns for name in required):
        raise RuntimeError("Colonnes requises pour la mise à jour des résultats introuvables.")
    indexes = {
        "Date": columns.get("date", -1),
        "Type de Case": columns.get("type de case", -1),
        "Statut global": columns["statut global"],
        "Discipline": columns["discipline"],
        "Compétition": columns["competition"],
        "Match": columns["match"],
        "Prono": columns["prono"],
        "Résultat": columns["resultat"],
        "Score": columns["score"],
    }

    def cell(row: list[str], name: str) -> str:
        index = indexes[name]
        return row[index].strip() if index >= 0 and index < len(row) else ""

    if any(
        cell(row, "Compétition")
        and cell(row, "Compétition").casefold() not in SPORT_BY_COMPETITION
        for row in values[1:]
    ):
        active_sports(api_key)

    eligible_sports: set[str] = set()
    for row in values[1:]:
        status = normalized(cell(row, "Statut global"))
        if not cell(row, "Résultat") and status in {"a venir", "en cours", "perdu"}:
            sport_key = SPORT_BY_COMPETITION.get(cell(row, "Compétition").casefold())
            if sport_key:
                eligible_sports.add(sport_key)

    results: dict[str, list[dict[str, Any]]] = {}
    for sport_key in sorted(eligible_sports):
        payload, _ = api_get(
            f"/sports/{sport_key}/scores",
            {"daysFrom": "2", "dateFormat": "iso"},
            api_key,
        )
        if not isinstance(payload, list):
            raise RuntimeError(f"Réponse inattendue de l’API pour {sport_key}/scores.")
        results[sport_key] = [event for event in payload if isinstance(event, dict)]

    changed = 0
    panel_rows: dict[tuple[str, str], list[list[str]]] = {}
    for row in values[1:]:
        if indexes["Date"] >= 0 and indexes["Type de Case"] >= 0:
            panel_rows.setdefault((cell(row, "Date"), cell(row, "Type de Case")), []).append(row)
        if cell(row, "Résultat"):
            continue
        sport_key = SPORT_BY_COMPETITION.get(cell(row, "Compétition").casefold())
        if not sport_key:
            continue
        event = next(
            (
                item for item in results.get(sport_key, [])
                if normalized(item.get("home_team")) == normalized(cell(row, "Match").split(" - ", 1)[0])
                and normalized(item.get("away_team")) == normalized(cell(row, "Match").split(" - ", 1)[-1])
            ),
            None,
        )
        if event is None:
            continue
        teams = completed_score(
            event,
            str(event.get("home_team", "")),
            str(event.get("away_team", "")),
        )
        if teams is None:
            continue
        score = f"{teams[0]} - {teams[1]}"
        result = evaluate_pick(cell(row, "Prono"), *teams)
        if not result:
            continue
        row[indexes["Score"]] = score
        row[indexes["Résultat"]] = result
        changed += 1

    for panel in panel_rows.values():
        states = [cell(row, "Résultat") for row in panel]
        global_status = (
            "Perdu"
            if any(normalized(state) == "perdu" for state in states)
            else "Gagné"
            if states and all(normalized(state) == "gagne" for state in states)
            else "En cours"
            if any(state for state in states)
            else cell(panel[0], "Statut global")
        )
        for row in panel:
            row[indexes["Statut global"]] = global_status

    if changed:
        padded_values = [
            row[: len(SHEET_HEADERS)]
            + [""] * max(0, len(SHEET_HEADERS) - len(row))
            for row in values
        ]
        worksheet.update(
            values=padded_values,
            range_name=f"A1:L{len(values)}",
            value_input_option="RAW",
        )
    print(f"Résultats Google Sheets mis à jour : {changed} match(s).")
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Présélectionne des matchs au moyen des statistiques puis vérifie leurs cotes."
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="affiche les panneaux sans modifier Google Sheets",
    )
    parser.add_argument(
        "--update-results",
        action="store_true",
        help="met à jour les scores/résultats des matchs déjà publiés",
    )
    args = parser.parse_args()

    api_key = os.environ.get("ODDS_API_KEY")
    if args.update_results:
        if args.dry_run:
            parser.error("--dry-run ne peut pas être combiné avec --update-results.")
        if not api_key:
            parser.error("la variable d’environnement ODDS_API_KEY est obligatoire.")
        google_credentials_ready()
        update_sheet_results(api_key)
        return 0
    statistics_key = os.environ.get("FOOTBALL_DATA_API_KEY")
    if not statistics_key:
        print(
            "Information : FOOTBALL_DATA_API_KEY n’est pas configurée ; "
            "aucune présélection statistique ni requête de cotes."
        )
        if args.dry_run:
            print("\nMode dry-run : Google Sheets n’a pas été modifié.")
        return 0
    if not api_key:
        print(
            "Information : ODDS_API_KEY n’est pas configurée ; "
            "les matchs présélectionnés ne peuvent pas être vérifiés."
        )
        if args.dry_run:
            print("\nMode dry-run : Google Sheets n’a pas été modifié.")
        return 0
    if not args.dry_run:
        google_credentials_ready()

    now = datetime.now(timezone.utc)
    today = now.astimezone(TIMEZONE).date()
    target_dates = [today, today + timedelta(days=1)]
    worksheet = None
    existing_rows: list[list[str]] = []
    if not args.dry_run:
        worksheet = open_google_worksheet()
        existing_rows = worksheet.get_all_values()

    existing_by_date = sheet_date_counts(existing_rows)
    missing_dates = [
        match_date
        for match_date in target_dates
        if not date_is_complete(
            existing_by_date.get(match_date.isoformat(), {})
        )
    ]
    replace_dates = {
        match_date
        for match_date in missing_dates
        if date_is_replaceable(
            existing_by_date.get(match_date.isoformat(), {}), now
        )
    }
    for match_date in target_dates:
        existing_for_date = existing_by_date.get(match_date.isoformat(), {})
        if existing_for_date and not date_is_complete(existing_for_date):
            action = (
                "les lignes seront remplacées si 12 nouvelles sélections valides sont trouvées"
                if match_date in replace_dates
                else "les matchs verrouillés seront conservés et les places libres complétées"
            )
            print(f"Information : le {match_date.isoformat()} est incomplet ; {action}.")
    panels_by_date: dict[date, list[Panel]] = {}
    remaining: list[str] = []
    odds_requests = 0
    if missing_dates:
        statistical_picks = fetch_statistical_picks(
            statistics_key, missing_dates, now
        )
        analyzed_by_date: dict[date, int] = {}
        for match_date in missing_dates:
            day_count = len(
                {
                    fixture_key(
                        str(pick.event.get("homeTeam", {}).get("name", "")),
                        str(pick.event.get("awayTeam", {}).get("name", "")),
                    )
                    for pick in statistical_picks
                    if parse_datetime(str(pick.event["utcDate"])).astimezone(
                        TIMEZONE
                    ).date()
                    == match_date
                }
            )
            analyzed_by_date[match_date] = day_count
            print(
                f"{match_date.isoformat()} : {day_count} match(s) "
                "analysé(s) statistiquement."
            )
        odds_budget = MAX_ODDS_REQUESTS_PER_RUN
        verification_budget = odds_budget
        picks_needed = {
            match_date: (
                MAX_STATISTICAL_PICKS_PER_DAY
                if match_date in replace_dates
                else max(
                    0,
                    MAX_STATISTICAL_PICKS_PER_DAY
                    - sum(
                        len(rows)
                        for rows in existing_by_date.get(
                            match_date.isoformat(), {}
                        ).values()
                    ),
                )
            )
            for match_date in missing_dates
        }
        existing_market_counts: dict[date, dict[str, int]] = {}
        for match_date in missing_dates:
            if match_date in replace_dates:
                continue
            counts: dict[str, int] = {}
            for rows in existing_by_date.get(match_date.isoformat(), {}).values():
                for row in rows:
                    if len(row) <= 6:
                        continue
                    type_key = market_type(row[6])
                    counts[type_key] = counts.get(type_key, 0) + 1
            existing_market_counts[match_date] = counts
        selections_by_date, remaining, odds_requests = verify_statistical_picks(
            api_key,
            statistical_picks,
            missing_dates,
            now,
            SPORTS,
            max_odds_requests=verification_budget,
            max_picks_by_date=picks_needed,
            initial_market_counts_by_date=existing_market_counts,
        )
        fallback_dates = [
            match_date
            for match_date in missing_dates
            if (
                sum(
                    len(panel.selections)
                    for panel in build_daily_panels(
                        selections_by_date.get(match_date, []),
                        {}
                        if match_date in replace_dates
                        else existing_by_date.get(match_date.isoformat(), {}),
                    )
                )
                + (
                    0
                    if match_date in replace_dates
                    else sum(
                        len(rows)
                        for rows in existing_by_date.get(
                            match_date.isoformat(), {}
                        ).values()
                    )
                )
            )
            < 12
        ]
        if fallback_dates:
            print(
                "Mode de secours : complétion des panneaux depuis les compétitions "
                f"complémentaires (événements gratuits ; jusqu’à "
                f"{MAX_ODDS_REQUESTS_PER_RUN - odds_requests} vérifications de "
                "cotes payantes restantes)."
            )
            fallback_selections, fallback_remaining, fallback_requests = (
                fetch_fallback_selections(
                    api_key,
                    fallback_dates,
                    now,
                    max_odds_requests=max(0, odds_budget - odds_requests),
                    initial_selections=selections_by_date,
                    existing_panels_by_date={
                        match_date: (
                            {}
                            if match_date in replace_dates
                            else existing_by_date.get(match_date.isoformat(), {})
                        )
                        for match_date in fallback_dates
                    },
                )
            )
            remaining.extend(fallback_remaining)
            odds_requests += fallback_requests
            for match_date, selections in fallback_selections.items():
                selections_by_date.setdefault(match_date, []).extend(selections)
        for match_date, selections in selections_by_date.items():
            panels_by_date[match_date] = build_daily_panels(
                selections,
                {}
                if match_date in replace_dates
                else existing_by_date.get(match_date.isoformat(), {}),
            )

    for match_date, panels in panels_by_date.items():
        print(f"\nPronostics du {match_date.isoformat()} (heure du Cameroun) :")
        display_panels(panels)
    print(
        f"Vérification des cotes : {odds_requests} requête(s) ciblée(s) "
        "sur The Odds API (région eu ; événements gratuits)."
    )
    if remaining:
        print(f"Crédits restants selon l’API : {remaining[-1]}.")
    if args.dry_run:
        print("\nMode dry-run : Google Sheets n’a pas été modifié.")
    elif panels_by_date:
        rows = [list(SHEET_HEADERS)]
        for panels in panels_by_date.values():
            rows.extend(panels_to_sheet_rows(panels)[1:])
        write_google_sheet(rows, now, worksheet, replace_dates=replace_dates)
    elif missing_dates:
        print("\nAucun pronostic généré ; Google Sheets n’a pas été modifié.")
    else:
        print("\nLes dates J et J+1 sont déjà présentes ; aucune modification.")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (RuntimeError, ValueError) as exc:
        print(f"Erreur : {exc}", file=sys.stderr)
        raise SystemExit(1) from exc
