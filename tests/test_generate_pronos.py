from contextlib import redirect_stdout
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from io import BytesIO, StringIO
import unittest
from urllib.error import HTTPError
from unittest.mock import call, MagicMock, patch

from generate_pronos import (
    Panel,
    Selection,
    StatisticalPick,
    SHEET_HEADERS,
    TIMEZONE,
    api_get,
    active_sports,
    analyze_match,
    build_panels,
    build_daily_panels,
    date_is_complete,
    event_match_score,
    evaluate_pick,
    fetch_daily_panels,
    fetch_fallback_selections,
    fixture_key,
    football_data_get,
    main,
    market_type,
    merge_sheet_rows,
    panels_to_sheet_rows,
    quote_candidates,
    selected_market_quote,
    team_statistics,
    update_sheet_results,
    verify_statistical_picks,
    write_google_sheet,
)


class ApiRequestTests(unittest.TestCase):
    def test_api_get_waits_before_request_and_retries_frequency_limit(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"[]"
        response.headers = {}
        rate_limit = HTTPError(
            "https://api.the-odds-api.com/v4/sports",
            429,
            "Too Many Requests",
            {},
            BytesIO(b'{"error_code":"EXCEEDED_FREQ_LIMIT"}'),
        )

        with patch("generate_pronos.urlopen", side_effect=[rate_limit, response]) as urlopen, patch(
            "generate_pronos.time.sleep"
        ) as sleep:
            payload, headers = api_get("/sports", {}, "test-key")

        self.assertEqual(payload, [])
        self.assertEqual(headers, {})
        self.assertEqual(urlopen.call_count, 2)
        self.assertEqual(sleep.call_args_list, [call(1.2), call(3), call(1.2)])

    def test_api_get_does_not_retry_other_http_errors(self):
        error = HTTPError(
            "https://api.the-odds-api.com/v4/sports",
            429,
            "Too Many Requests",
            {},
            BytesIO(b'{"error_code":"OTHER_ERROR"}'),
        )

        with patch("generate_pronos.urlopen", side_effect=error) as urlopen, patch(
            "generate_pronos.time.sleep"
        ) as sleep:
            with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                api_get("/sports", {}, "test-key")

        urlopen.assert_called_once()
        sleep.assert_called_once_with(1.2)

    def test_api_get_can_disable_retries_for_strict_request_limits(self):
        error = HTTPError(
            "https://api.the-odds-api.com/v4/sports/event/odds",
            429,
            "Too Many Requests",
            {},
            BytesIO(b'{"error_code":"EXCEEDED_FREQ_LIMIT"}'),
        )

        with patch("generate_pronos.urlopen", side_effect=error) as urlopen, patch(
            "generate_pronos.time.sleep"
        ) as sleep:
            with self.assertRaisesRegex(RuntimeError, "HTTP 429"):
                api_get(
                    "/sports/event/odds",
                    {"markets": "h2h"},
                    "test-key",
                    retry_rate_limit=False,
                )

        urlopen.assert_called_once()
        sleep.assert_called_once_with(1.2)


def event_fixture():
    bookmakers = []
    for index in range(3):
        bookmakers.append(
            {
                "key": f"book-{index}",
                "markets": [
                    {
                        "key": "h2h",
                        "outcomes": [
                            {"name": "Home FC", "price": 1.30 + index * 0.01},
                            {"name": "Draw", "price": 5.0},
                            {"name": "Away FC", "price": 4.0},
                        ],
                    },
                    {
                        "key": "totals",
                        "outcomes": [
                            {"name": "Over", "point": 2.5, "price": 1.40},
                            {"name": "Under", "point": 2.5, "price": 2.8},
                        ],
                    },
                    {
                        "key": "alternate_totals",
                        "outcomes": [
                            {"name": "Over", "point": 1.5, "price": 1.40},
                            {"name": "Under", "point": 1.5, "price": 3.0},
                            {"name": "Over", "point": 3.5, "price": 2.7},
                            {"name": "Under", "point": 3.5, "price": 1.30},
                        ],
                    },
                    {
                        "key": "double_chance",
                        "outcomes": [
                            {"name": "Home/Draw", "price": 1.25},
                            {"name": "Draw/Away", "price": 1.30},
                            {"name": "Home/Away", "price": 1.35},
                        ],
                    },
                ],
            }
        )
    return {
        "id": "event-1",
        "sport_key": "soccer_epl",
        "home_team": "Home FC",
        "away_team": "Away FC",
        "commence_time": "2026-11-23T17:00:00Z",
        "bookmakers": bookmakers,
    }


def selection(event_id, sport="Football", probability=0.7, odds=1.3):
    return Selection(
        event_id=event_id,
        home=f"Home {event_id}",
        away=f"Away {event_id}",
        sport=sport,
        competition="Test",
        commence_time=datetime(2026, 11, 23, 17, tzinfo=timezone.utc),
        pick="Vainqueur 1",
        odds=odds,
        probability=probability,
        bookmaker_count=3,
        consensus_spread=0.02,
        market="h2h",
    )


def diverse_selections(prefix, count, sport="Football", probability=0.7, odds=1.3):
    picks = [
        ("Vainqueur 1", "h2h"),
        ("Double Chance 1X", "double_chance"),
        ("Total +1,5", "alternate_totals"),
        ("Total +2,5", "totals"),
        ("Total -3,5", "alternate_totals"),
    ]
    return [
        replace(
            selection(
                f"{prefix}-{index}",
                sport=sport,
                probability=probability,
                odds=odds,
            ),
            pick=picks[index % len(picks)][0],
            market=picks[index % len(picks)][1],
        )
        for index in range(count)
    ]


class QuoteTests(unittest.TestCase):
    def test_de_vigs_consensus_and_builds_french_market_labels(self):
        candidates = quote_candidates(event_fixture(), "soccer_epl")
        by_pick = {candidate.pick: candidate for candidate in candidates}

        self.assertIn("Vainqueur 1", by_pick)
        self.assertIn("Total +1,5", by_pick)
        self.assertIn("Total +2,5", by_pick)
        self.assertIn("Total -3,5", by_pick)
        self.assertIn("Double Chance 1X", by_pick)
        self.assertIn("Double Chance X2", by_pick)
        self.assertIn("Double Chance 12", by_pick)
        self.assertEqual(by_pick["Vainqueur 1"].bookmaker_count, 3)
        self.assertGreater(by_pick["Vainqueur 1"].probability, 0.6)

    def test_odds_limits_include_the_boundary_values(self):
        event = event_fixture()
        for bookmaker in event["bookmakers"]:
            for outcome in bookmaker["markets"][0]["outcomes"]:
                if outcome["name"] == "Home FC":
                    outcome["price"] = 1.18
                elif outcome["name"] == "Away FC":
                    outcome["price"] = 1.75
            for outcome in bookmaker["markets"][1]["outcomes"]:
                if outcome["name"] == "Over" and outcome["point"] == 2.5:
                    outcome["price"] = 1.18
            for outcome in bookmaker["markets"][2]["outcomes"]:
                if outcome["name"] == "Over" and outcome["point"] == 1.5:
                    outcome["price"] = 1.18
                elif outcome["name"] == "Under" and outcome["point"] == 3.5:
                    outcome["price"] = 1.75

        candidates = quote_candidates(event, "soccer_epl")

        by_pick = {candidate.pick: candidate for candidate in candidates}
        self.assertEqual(by_pick["Vainqueur 1"].odds, 1.18)
        self.assertEqual(by_pick["Vainqueur 2"].odds, 1.75)
        self.assertEqual(by_pick["Total +1,5"].odds, 1.18)
        self.assertEqual(by_pick["Total -3,5"].odds, 1.75)

    def test_selected_quote_checks_only_requested_outcome_and_line(self):
        pick = StatisticalPick(
            event={},
            sport_key="soccer_epl",
            pick="Total -3,5",
            market="alternate_totals",
            outcome="under",
            point=3.5,
            confidence=0.8,
        )
        event = {
            "home_team": "Home FC",
            "away_team": "Away FC",
            "bookmakers": [
                {
                    "markets": [
                        {
                            "key": "alternate_totals",
                            "outcomes": [
                                {"name": "Under", "point": 2.5, "price": 1.25},
                                {"name": "Under", "point": 3.5, "price": 1.20},
                                {"name": "Over", "point": 3.5, "price": 1.75},
                            ],
                        }
                    ]
                }
            ],
        }

        self.assertEqual(selected_market_quote(event, pick), (1.20, 1))

    def test_selected_quote_derives_double_chance_from_h2h(self):
        pick = StatisticalPick(
            event={},
            sport_key="soccer_epl",
            pick="Double Chance 1X",
            market="double_chance",
            outcome="home_or_draw",
            point=None,
            confidence=0.8,
        )
        event = {
            "home_team": "Home FC",
            "away_team": "Away FC",
            "bookmakers": [
                {
                    "markets": [
                        {
                            "key": "h2h",
                            "outcomes": [
                                {"name": "Home FC", "price": 1.25},
                                {"name": "Draw", "price": 5.0},
                                {"name": "Away FC", "price": 4.0},
                            ],
                        }
                    ]
                }
            ],
        }

        quote = selected_market_quote(event, pick)

        self.assertIsNotNone(quote)
        self.assertGreaterEqual(quote[0], 1.18)
        self.assertLessEqual(quote[0], 1.75)
        self.assertEqual(quote[1], 1)

    def test_selected_quote_prefers_direct_double_chance_market(self):
        pick = StatisticalPick(
            event={},
            sport_key="soccer_epl",
            pick="Double Chance 1X",
            market="double_chance",
            outcome="home_or_draw",
            point=None,
            confidence=0.8,
        )
        event = {
            "home_team": "Home FC",
            "away_team": "Away FC",
            "bookmakers": [
                {
                    "markets": [
                        {
                            "key": "double_chance",
                            "outcomes": [
                                {"name": "Home/Draw", "price": 1.18},
                            ],
                        },
                        {
                            "key": "h2h",
                            "outcomes": [
                                {"name": "Home FC", "price": 1.30},
                                {"name": "Draw", "price": 4.0},
                                {"name": "Away FC", "price": 5.0},
                            ],
                        },
                    ]
                }
            ],
        }

        self.assertEqual(selected_market_quote(event, pick), (1.18, 1))


class StatisticalAnalysisTests(unittest.TestCase):
    def test_dry_run_without_statistics_key_exits_without_api_requests(self):
        with patch.dict("os.environ", {}, clear=True), patch(
            "sys.argv", ["generate_pronos.py", "--dry-run"]
        ), patch("generate_pronos.football_data_get") as statistics_api, patch(
            "generate_pronos.api_get"
        ) as odds_api:
            result = main()

        self.assertEqual(result, 0)
        statistics_api.assert_not_called()
        odds_api.assert_not_called()

    def test_uses_the_five_most_recent_results_for_team_form(self):
        standings = {
            "standings": [
                {
                    "type": "TOTAL",
                    "table": [
                        {
                            "position": 1,
                            "points": 30,
                            "team": {"id": 10},
                        }
                    ],
                }
            ]
        }
        matches = []
        for day in range(1, 7):
            matches.append(
                {
                    "utcDate": f"2026-11-{day:02d}T12:00:00Z",
                    "homeTeam": {"id": 10},
                    "awayTeam": {"id": 20},
                    "score": {
                        "fullTime": {
                            "home": 2 if day >= 2 else 0,
                            "away": 0 if day >= 2 else 1,
                        }
                    },
                }
            )

        stats = team_statistics(standings, matches)[10]

        self.assertEqual((stats.wins, stats.draws, stats.losses), (5, 0, 0))
        self.assertEqual((stats.goals_for, stats.goals_against), (2, 0))

    def test_analyzes_fixture_into_one_of_the_supported_markets(self):
        from generate_pronos import TeamStats

        home = TeamStats(1, 1, 30, 2.2, 0.6, 4, 1, 0)
        away = TeamStats(2, 16, 10, 0.6, 2.0, 1, 1, 3)
        fixture = {
            "homeTeam": {"name": "Home FC"},
            "awayTeam": {"name": "Away FC"},
        }

        pick = analyze_match(fixture, "soccer_epl", home, away, 20)

        self.assertIn(
            (pick.pick, pick.market),
            {
                ("Total +1,5", "alternate_totals"),
                ("Total +2,5", "totals"),
                ("Total -3,5", "alternate_totals"),
                ("Vainqueur 1", "h2h"),
                ("Vainqueur 2", "h2h"),
                ("Double Chance 1X", "double_chance"),
                ("Double Chance X2", "double_chance"),
                ("Double Chance 12", "double_chance"),
            },
        )
        self.assertGreaterEqual(pick.confidence, 0)
        self.assertLessEqual(pick.confidence, 1)

    def test_soft_event_matching_checks_team_names_and_kickoff_time(self):
        pick = StatisticalPick(
            event={
                "utcDate": "2026-11-26T17:00:00Z",
                "homeTeam": {"name": "Manchester United FC"},
                "awayTeam": {"name": "Chelsea FC"},
            },
            sport_key="soccer_epl",
            pick="Vainqueur 1",
            market="h2h",
            outcome="home",
            point=None,
            confidence=0.8,
        )

        score = event_match_score(
            pick,
            {
                "home_team": "Manchester United",
                "away_team": "Chelsea",
                "commence_time": "2026-11-26T17:30:00Z",
            },
        )

        self.assertIsNotNone(score)

    def test_soft_event_matching_removes_common_club_name_markers(self):
        examples = [
            ("Venezia FC", "Venezia"),
            ("Bologna FC 1909", "Bologna"),
            ("AC Milan", "Milan"),
            ("1899 Hoffenheim", "Hoffenheim"),
            ("AS Roma", "Roma"),
            ("Sporting SC", "Sporting"),
            ("Olympique de Marseille", "Marseille"),
            ("OGC Nice", "Nice"),
            ("Parma Calcio 1913", "Parma"),
            ("GD Chaves", "Chaves"),
            ("RCD Espanyol", "Espanyol"),
            ("UD Almeria", "Almeria"),
            ("Dynamo Dresden '05", "Dynamo Dresden"),
        ]
        for football_data_name, odds_name in examples:
            with self.subTest(football_data_name=football_data_name):
                pick = StatisticalPick(
                    event={
                        "utcDate": "2026-11-26T17:00:00Z",
                        "homeTeam": {"name": football_data_name},
                        "awayTeam": {"name": football_data_name},
                    },
                    sport_key="soccer_italy_serie_a",
                    pick="Vainqueur 1",
                    market="h2h",
                    outcome="home",
                    point=None,
                    confidence=0.8,
                )
                score = event_match_score(
                    pick,
                    {
                        "home_team": odds_name,
                        "away_team": odds_name,
                        "commence_time": "2026-11-26T17:00:00Z",
                    },
                )

                self.assertIsNotNone(score)

    def test_football_data_requests_wait_at_least_six_seconds(self):
        response = MagicMock()
        response.__enter__.return_value.read.return_value = b"{}"
        with patch("generate_pronos._FOOTBALL_DATA_LAST_REQUEST_AT", None), patch(
            "generate_pronos.time.monotonic", side_effect=[10.0, 11.0, 11.0]
        ), patch("generate_pronos.time.sleep") as sleep, patch(
            "generate_pronos.urlopen", return_value=response
        ):
            football_data_get("/test", {}, "test-key")
            football_data_get("/test", {}, "test-key")

        sleep.assert_called_once_with(5.1)

    def test_verifies_twelve_top_matches_across_required_markets(self):
        day = date(2026, 11, 26)
        picks = []
        events = []
        for index in reversed(range(14)):
            event = {
                "utcDate": f"2026-11-26T17:{index:02d}:00Z",
                "homeTeam": {"name": f"Home {index}"},
                "awayTeam": {"name": f"Away {index}"},
            }
            events.append(
                {
                    "id": f"odds-{index}",
                    "home_team": f"Home {index}",
                    "away_team": f"Away {index}",
                    "commence_time": f"2026-11-26T17:{index:02d}:00Z",
                }
            )
            picks.extend(
                [
                    StatisticalPick(
                        event=event,
                        sport_key="soccer_epl",
                        pick="Double Chance 1X",
                        market="double_chance",
                        outcome="home_or_draw",
                        point=None,
                        confidence=0.90 - index * 0.01,
                    ),
                    StatisticalPick(
                        event=event,
                        sport_key="soccer_epl",
                        pick="Total +1,5",
                        market="alternate_totals",
                        outcome="over",
                        point=1.5,
                        confidence=0.80 - index * 0.01,
                    ),
                    StatisticalPick(
                        event=event,
                        sport_key="soccer_epl",
                        pick="Total +2,5",
                        market="totals",
                        outcome="over",
                        point=2.5,
                        confidence=0.70 - index * 0.01,
                    ),
                    StatisticalPick(
                        event=event,
                        sport_key="soccer_epl",
                        pick="Total -3,5",
                        market="alternate_totals",
                        outcome="under",
                        point=3.5,
                        confidence=0.60 - index * 0.01,
                    ),
                    StatisticalPick(
                        event=event,
                        sport_key="soccer_epl",
                        pick="Vainqueur 1",
                        market="h2h",
                        outcome="home",
                        point=None,
                        confidence=0.50 - index * 0.01,
                    ),
                ]
            )

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            if path.endswith("/events"):
                return events, {}
            event_id = path.rsplit("/", 2)[-2]
            event = next(event for event in events if event["id"] == event_id)
            return {
                **event,
                "bookmakers": [
                    {
                        "markets": [
                            {
                                "key": "double_chance",
                                "outcomes": [
                                    {"name": "Home/Draw", "price": 1.40},
                                    {"name": "Draw/Away", "price": 1.40},
                                    {"name": "Home/Away", "price": 1.40},
                                ],
                            },
                            {
                                "key": "alternate_totals",
                                "outcomes": [
                                    {"name": "Over", "point": 1.5, "price": 1.40},
                                    {"name": "Under", "point": 3.5, "price": 1.40},
                                ],
                            },
                            {
                                "key": "totals",
                                "outcomes": [
                                    {"name": "Over", "point": 2.5, "price": 1.40},
                                ],
                            },
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": event["home_team"], "price": 1.40},
                                    {"name": "Draw", "price": 4.0},
                                    {"name": event["away_team"], "price": 4.0},
                                ],
                            },
                        ]
                    }
                ],
            }, {}

        with patch("generate_pronos.api_get", side_effect=fake_api_get) as api_get:
            selections, _, odds_requests = verify_statistical_picks(
                "odds-key",
                picks,
                [day],
                datetime(2026, 11, 25, 12, tzinfo=timezone.utc),
                {"soccer_epl": ("Football", "Premier League")},
            )

        odds_calls = [
            call for call in api_get.call_args_list
            if "/odds" in call.args[0]
        ]
        self.assertEqual(len(selections[day]), 12)
        self.assertEqual(odds_requests, 12)
        self.assertEqual(len(odds_calls), 12)
        self.assertTrue(
            all("/events/" in call.args[0] for call in odds_calls)
        )
        self.assertTrue(
            all(call.args[1]["markets"] == "h2h,double_chance,totals,alternate_totals"
                for call in odds_calls)
        )
        self.assertEqual(
            len({fixture_key(item.home, item.away) for item in selections[day]}),
            12,
        )
        daily_types = {}
        for item in selections[day]:
            key = market_type(item.pick)
            daily_types[key] = daily_types.get(key, 0) + 1
        self.assertTrue(all(count <= 4 for count in daily_types.values()))
        panels = build_daily_panels(selections[day], {})
        self.assertEqual([len(panel.selections) for panel in panels], [4, 4, 4])
        self.assertTrue(
            all(call.args[1]["markets"] == "h2h,double_chance,totals,alternate_totals"
                for call in odds_calls)
        )

    def test_http_error_for_one_event_does_not_stop_later_candidates(self):
        day = date(2026, 11, 26)
        picks = []
        events = []
        for index in range(2):
            event = {
                "id": f"event-{index}",
                "home_team": f"Home {index}",
                "away_team": f"Away {index}",
                "commence_time": "2026-11-26T17:00:00Z",
            }
            events.append(event)
            picks.append(
                StatisticalPick(
                    event={
                        "utcDate": event["commence_time"],
                        "homeTeam": {"name": event["home_team"]},
                        "awayTeam": {"name": event["away_team"]},
                    },
                    sport_key="soccer_epl",
                    pick="Vainqueur 1",
                    market="h2h",
                    outcome="home",
                    point=None,
                    confidence=0.9 - index * 0.1,
                )
            )

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            if path.endswith("/events"):
                return events, {}
            event_id = path.rsplit("/", 2)[-2]
            event = next(item for item in events if item["id"] == event_id)
            if event_id == "event-0":
                raise RuntimeError("The Odds API a renvoyé HTTP 422")
            return {
                **event,
                "bookmakers": [
                    {
                        "markets": [
                            {
                                "key": "h2h",
                                "outcomes": [
                                    {"name": event["home_team"], "price": 1.30},
                                    {"name": "Draw", "price": 4.0},
                                    {"name": event["away_team"], "price": 4.0},
                                ],
                            }
                        ]
                    }
                ],
            }, {}

        with patch("generate_pronos.api_get", side_effect=fake_api_get):
            selections, _, odds_requests = verify_statistical_picks(
                "odds-key",
                picks,
                [day],
                datetime(2026, 11, 25, 12, tzinfo=timezone.utc),
                {"soccer_epl": ("Football", "Premier League")},
            )

        self.assertEqual(odds_requests, 2)
        self.assertEqual([item.event_id for item in selections[day]], ["event-1"])

    def test_global_budget_prioritizes_today_before_tomorrow(self):
        days = [date(2026, 11, 26), date(2026, 11, 27)]
        picks = []
        events = []
        today_event_ids = set()
        for day_index, match_date in enumerate(days):
            for index in range(12):
                event_id = f"day-{day_index}-{index}"
                commence_time = f"{match_date.isoformat()}T17:{index:02d}:00Z"
                event = {
                    "utcDate": commence_time,
                    "homeTeam": {"name": f"Home {event_id}"},
                    "awayTeam": {"name": f"Away {event_id}"},
                }
                picks.append(
                    StatisticalPick(
                        event=event,
                        sport_key="soccer_epl",
                        pick="Vainqueur 1",
                        market="h2h",
                        outcome="home",
                        point=None,
                        confidence=0.8,
                    )
                )
                events.append(
                    {
                        "id": event_id,
                        "home_team": f"Home {event_id}",
                        "away_team": f"Away {event_id}",
                        "commence_time": commence_time,
                    }
                )
                if day_index == 0:
                    today_event_ids.add(event_id)

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            if path.endswith("/events"):
                return events, {}
            event_id = path.rsplit("/", 2)[-2]
            event = next(item for item in events if item["id"] == event_id)
            return {**event, "bookmakers": []}, {}

        with patch("generate_pronos.api_get", side_effect=fake_api_get) as api_get:
            _, _, odds_requests = verify_statistical_picks(
                "odds-key",
                picks,
                days,
                datetime(2026, 11, 25, 12, tzinfo=timezone.utc),
                {"soccer_epl": ("Football", "Premier League")},
            )

        odds_calls = [
            item for item in api_get.call_args_list if "/odds" in item.args[0]
        ]
        verified_event_ids = {
            item.args[0].rsplit("/", 2)[-2] for item in odds_calls
        }
        self.assertEqual(odds_requests, 12)
        self.assertEqual(verified_event_ids, today_event_ids)


class FallbackTests(unittest.TestCase):
    def test_fallback_prioritizes_active_leagues_until_panels_are_filled(self):
        days = [date(2026, 11, 26)]
        now = datetime(2026, 11, 26, 8, tzinfo=timezone.utc)
        priority = [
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
        ]
        sports = {
            key: ("Football", key) for key in reversed(priority)
        }
        events_by_sport = {}
        for sport_key in priority[:3]:
            events = []
            for index in range(4):
                event = event_fixture()
                event_id = f"{sport_key}-{index}"
                home = f"Home {event_id}"
                away = f"Away {event_id}"
                event.update(
                    id=event_id,
                    sport_key=sport_key,
                    home_team=home,
                    away_team=away,
                    commence_time="2026-11-26T17:00:00Z",
                )
                for bookmaker in event["bookmakers"]:
                    for market in bookmaker["markets"]:
                        for outcome in market["outcomes"]:
                            if outcome["name"] == "Home FC":
                                outcome["name"] = home
                            elif outcome["name"] == "Away FC":
                                outcome["name"] = away
                events.append(event)
            events_by_sport[sport_key] = events

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            sport_key = path.split("/")[2]
            if path.endswith("/events"):
                return events_by_sport.get(sport_key, []), {}
            event_id = path.rsplit("/", 2)[-2]
            event = next(
                event
                for event in events_by_sport[sport_key]
                if event["id"] == event_id
            )
            return event, {"x-requests-remaining": "10"}

        with patch("generate_pronos.active_sports", return_value=sports), patch(
            "generate_pronos.api_get", side_effect=fake_api_get
        ) as api_get:
            selections, remaining, request_count = fetch_fallback_selections(
                "odds-key", days, now, max_odds_requests=12
            )

        odds_calls = [
            item for item in api_get.call_args_list
            if item.args[0].endswith("/odds")
        ]
        self.assertEqual(request_count, 12)
        self.assertEqual(
            [item.args[0].split("/")[2] for item in odds_calls],
            [priority[index // 4] for index in range(12)],
        )
        self.assertTrue(
            all(
                item.args[1]["markets"]
                == "h2h,double_chance,totals,alternate_totals"
                for item in odds_calls
            )
        )
        self.assertTrue(all("/events/" in item.args[0] for item in odds_calls))
        self.assertEqual(sum(map(len, selections.values())), 12)
        self.assertEqual(set(selections), {days[0]})
        self.assertTrue(
            all(
                1.18 <= item.odds <= 1.75
                for day in selections.values()
                for item in day
            )
        )
        self.assertEqual(remaining, ["10"] * 12)

    def test_fallback_never_exceeds_twelve_paid_odds_requests(self):
        day = date(2026, 11, 26)
        now = datetime(2026, 11, 26, 8, tzinfo=timezone.utc)
        sports = {
            key: ("Football", key)
            for key in (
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
        }
        event = {
            "id": "event",
            "home_team": "Home",
            "away_team": "Away",
            "commence_time": "2026-11-26T17:00:00Z",
        }

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            return ([event], {}) if path.endswith("/events") else ([], {})

        with patch("generate_pronos.active_sports", return_value=sports), patch(
            "generate_pronos.api_get", side_effect=fake_api_get
        ) as api_get:
            _, _, request_count = fetch_fallback_selections(
                "odds-key", [day], now, max_odds_requests=20
            )

        self.assertEqual(request_count, 12)
        self.assertEqual(
            sum(
                call.args[0].endswith("/odds")
                for call in api_get.call_args_list
            ),
            12,
        )

    def test_main_triggers_fallback_when_a_day_has_no_statistical_matches(self):
        output = StringIO()
        with patch.dict(
            "os.environ",
            {
                "FOOTBALL_DATA_API_KEY": "statistics-key",
                "ODDS_API_KEY": "odds-key",
            },
        ), patch("sys.argv", ["generate_pronos.py", "--dry-run"]), patch(
            "generate_pronos.fetch_statistical_picks", return_value=[]
        ), patch(
            "generate_pronos.verify_statistical_picks",
            return_value=({}, [], 0),
        ) as verify, patch(
            "generate_pronos.fetch_fallback_selections",
            return_value=({}, [], 0),
        ) as fallback, redirect_stdout(output):
            result = main()

        self.assertEqual(result, 0)
        self.assertEqual(fallback.call_args.args[1], verify.call_args.args[2])
        self.assertEqual(verify.call_args.kwargs["max_odds_requests"], 12)
        self.assertEqual(fallback.call_args.kwargs["max_odds_requests"], 12)
        self.assertIn("Mode de secours", output.getvalue())

    def test_main_reserves_paid_requests_for_filling_incomplete_panels(self):
        pick = StatisticalPick(
            event={"utcDate": datetime.now(timezone.utc).isoformat()},
            sport_key="soccer_epl",
            pick="Vainqueur 1",
            market="h2h",
            outcome="home",
            point=None,
            confidence=0.8,
        )
        with patch.dict(
            "os.environ",
            {
                "FOOTBALL_DATA_API_KEY": "statistics-key",
                "ODDS_API_KEY": "odds-key",
            },
        ), patch("sys.argv", ["generate_pronos.py", "--dry-run"]), patch(
            "generate_pronos.fetch_statistical_picks", return_value=[pick]
        ), patch(
            "generate_pronos.verify_statistical_picks",
            return_value=({}, [], 7),
        ) as verify, patch(
            "generate_pronos.fetch_fallback_selections",
            return_value=({}, [], 0),
        ) as fallback, redirect_stdout(StringIO()):
            result = main()

        self.assertEqual(result, 0)
        self.assertEqual(verify.call_args.kwargs["max_odds_requests"], 12)
        self.assertEqual(fallback.call_args.kwargs["max_odds_requests"], 5)

    def test_main_skips_fallback_when_pronostics_exist_today(self):
        output = StringIO()
        today = datetime.now(timezone.utc).astimezone(TIMEZONE).date()
        tomorrow = today + timedelta(days=1)
        selections = {
            today: diverse_selections("today", 12),
            tomorrow: diverse_selections("tomorrow", 12),
        }
        with patch.dict(
            "os.environ",
            {
                "FOOTBALL_DATA_API_KEY": "statistics-key",
                "ODDS_API_KEY": "odds-key",
            },
        ), patch("sys.argv", ["generate_pronos.py", "--dry-run"]), patch(
            "generate_pronos.fetch_statistical_picks", return_value=[]
        ), patch(
            "generate_pronos.verify_statistical_picks",
            return_value=(selections, [], 1),
        ), patch(
            "generate_pronos.fetch_fallback_selections"
        ) as fallback, redirect_stdout(output):
            result = main()

        self.assertEqual(result, 0)
        fallback.assert_not_called()


class ResultTests(unittest.TestCase):
    def test_evaluates_winners_double_chance_and_totals(self):
        self.assertEqual(evaluate_pick("Vainqueur 1", 2, 1), "Gagné")
        self.assertEqual(evaluate_pick("Double Chance 2", 2, 1), "Perdu")
        self.assertEqual(evaluate_pick("Double chance 1X", 1, 1), "Gagné")
        self.assertEqual(evaluate_pick("Total +2,5", 2, 1), "Gagné")
        self.assertEqual(evaluate_pick("Total -2,5", 2, 1), "Perdu")

    def test_evaluates_half_goal_totals_on_both_sides_of_the_line(self):
        self.assertEqual(evaluate_pick("Total +1,5", 1, 0), "Perdu")
        self.assertEqual(evaluate_pick("Total +1,5", 1, 1), "Gagné")
        self.assertEqual(evaluate_pick("Total +1.5", 1, 1), "Gagné")
        self.assertEqual(evaluate_pick("Total -3,5", 2, 1), "Gagné")
        self.assertEqual(evaluate_pick("Total -3.5", 2, 2), "Perdu")

    def test_updates_completed_scores_only_for_present_competitions(self):
        class FakeWorksheet:
            title = "Matchs"

            def __init__(self):
                self.values = [
                    [
                        "Date", "Type de Case", "Statut global", "Discipline",
                        "Compétition", "Match", "Prono", "Cote", "Heure",
                        "Cote totale", "Résultat", "Score",
                    ],
                    [
                        "2026-11-23", "1", "À venir", "Football", "Premier League",
                        "Home FC - Away FC", "Vainqueur 1", "1,30", "17:00",
                        "1,30", "", "",
                    ],
                ]

            def get_all_values(self):
                return self.values

            def update(self, values, range_name, value_input_option):
                self.values = values

        worksheet = FakeWorksheet()
        scores = [
            {
                "id": "event-1",
                "sport_key": "soccer_epl",
                "completed": True,
                "home_team": "Home FC",
                "away_team": "Away FC",
                "scores": [
                    {"name": "Home FC", "score": "2"},
                    {"name": "Away FC", "score": "1"},
                ],
            }
        ]
        with patch("generate_pronos.open_google_worksheet", return_value=worksheet), patch(
            "generate_pronos.api_get", return_value=(scores, {})
        ) as api_get:
            changed = update_sheet_results("test-key")

        self.assertEqual(changed, 1)
        api_get.assert_called_once_with(
            "/sports/soccer_epl/scores",
            {"daysFrom": "2", "dateFormat": "iso"},
            "test-key",
        )
        self.assertEqual(worksheet.values[1][10:12], ["Gagné", "2 - 1"])
        self.assertEqual(worksheet.values[1][2], "Gagné")

    def test_publishes_a_valid_partial_day(self):
        class FakeWorksheet:
            title = "Matchs"

            def __init__(self):
                self.values = []

            def get_all_values(self):
                return self.values

            def update(self, values, range_name, value_input_option):
                self.values = values

        worksheet = FakeWorksheet()
        rows = [
            list(SHEET_HEADERS),
            [
                "2026-11-24", "1", "À venir", "Football",
                "Premier League", "Home FC - Away FC", "Double Chance 1X",
                "1,35", "17:00", "1,35", "", "",
            ],
        ]

        write_google_sheet(
            rows,
            datetime(2026, 11, 24, 8, tzinfo=timezone.utc),
            worksheet,
        )

        self.assertEqual(len(worksheet.values), 2)


class PanelTests(unittest.TestCase):
    def test_panels_are_unique_and_basketball_requires_high_confidence(self):
        football = [selection(f"f-{i}", probability=0.8 - i * 0.01) for i in range(12)]
        basketball = [
            selection("b-weak", sport="Basketball", probability=0.70, odds=1.40),
            selection("b-expensive", sport="Basketball", probability=0.80, odds=1.61),
            selection("b-strong", sport="Basketball", probability=0.76, odds=1.30),
        ]
        panels = build_panels(football + basketball)

        all_selections = [item for panel in panels for item in panel.selections]
        self.assertEqual(len(all_selections), 12)
        self.assertEqual(len({item.event_id for item in all_selections}), 12)
        self.assertNotIn("b-weak", {item.event_id for item in all_selections})
        self.assertNotIn("b-expensive", {item.event_id for item in all_selections})
        self.assertIn("b-strong", {item.event_id for item in all_selections})
        self.assertTrue(all(len(panel.selections) == 4 for panel in panels))

    def test_panels_use_four_football_picks_without_high_confidence_basketball(self):
        panels = build_panels(
            [selection(f"f-{i}") for i in range(12)]
            + [selection("b-weak", sport="Basketball", probability=0.70, odds=1.25)]
        )

        self.assertTrue(all(len(panel.selections) == 4 for panel in panels))
        self.assertTrue(
            all(sum(item.sport == "Football" for item in panel.selections) == 4 for panel in panels)
        )

    def test_active_sports_discovers_active_soccer_and_supported_basketball(self):
        response = [
            {"key": "soccer_new_league", "group": "Soccer", "title": "New League", "active": True},
            {"key": "soccer_epl", "group": "Soccer", "title": "Premier League", "active": True},
            {"key": "soccer_italy_serie_b", "group": "Soccer", "title": "Serie B", "active": True},
            {"key": "soccer_inactive", "group": "Soccer", "title": "Inactive", "active": False},
            {"key": "soccer_fifa_world_cup", "group": "Soccer", "title": "World Cup", "active": True},
            {"key": "soccer_uefa_nations_league", "group": "Soccer", "title": "Nations League", "active": False},
            {"key": "basketball_nba", "group": "Basketball", "title": "NBA", "active": True},
            {"key": "basketball_euroleague", "group": "Basketball", "title": "EuroLeague", "active": True},
            {"key": "basketball_ncaab", "group": "Basketball", "title": "NCAAB", "active": True},
            {"key": "americanfootball_nfl", "group": "Soccer", "title": "NFL", "active": True},
            {"key": "baseball_mlb", "group": "Basketball", "title": "MLB", "active": True},
            {"key": "football_soccer_league", "group": "Soccer", "title": "Wrong prefix", "active": True},
        ]
        with patch("generate_pronos.api_get", return_value=(response, {})) as api_get:
            sports = active_sports("test-key")

        self.assertEqual(
            list(sports),
            [
                "soccer_epl", "basketball_nba", "basketball_euroleague",
                "soccer_fifa_world_cup",
            ],
        )
        self.assertNotIn("soccer_italy_serie_b", sports)
        self.assertNotIn("soccer_uefa_nations_league", sports)
        api_get.assert_called_once_with("/sports", {}, "test-key")

    def test_active_sports_prioritizes_weekend_and_midweek_competitions(self):
        priority = [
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
        ]
        response = [
            {"key": key, "title": key, "active": True}
            for key in reversed(priority)
        ]

        with patch("generate_pronos.api_get", return_value=(response, {})):
            sports = active_sports("test-key")

        self.assertEqual(list(sports), priority)

    def test_sheet_date_requires_three_complete_unique_panels(self):
        panel_rows = {
            "1": [["2026-11-24", "1", "", "", "", f"Home {i} - Away {i}"] for i in range(4)],
            "2": [["2026-11-24", "2", "", "", "", f"Home {i + 4} - Away {i + 4}"] for i in range(4)],
            "3": [["2026-11-24", "3", "", "", "", f"Home {i + 8} - Away {i + 8}"] for i in range(4)],
        }

        self.assertTrue(date_is_complete(panel_rows))
        panel_rows["3"].pop()
        self.assertFalse(date_is_complete(panel_rows))

    def test_daily_panels_fill_only_missing_slots_for_incomplete_dates(self):
        existing = {
            "1": [["2026-11-24", "1", "À venir", "Football", "Test",
                   "Home existing - Away existing"]],
            "2": [],
            "3": [],
        }
        candidates = [
            selection("existing", probability=0.9),
            *diverse_selections("new", 12, probability=0.8),
        ]
        candidates[0] = replace(
            candidates[0], home="Home existing", away="Away existing"
        )

        panels = build_daily_panels(candidates, existing)

        self.assertEqual([len(panel.selections) for panel in panels], [3, 4, 4])
        self.assertNotIn(
            "existing",
            {item.event_id for panel in panels for item in panel.selections},
        )

    def test_daily_panels_use_two_basketball_picks_when_football_is_sparse(self):
        candidates = diverse_selections("f", 6)
        candidates.extend(
            diverse_selections("b", 6, sport="Basketball", probability=0.80, odds=1.30)
        )

        panels = build_daily_panels(candidates, {})

        self.assertTrue(all(len(panel.selections) == 4 for panel in panels))
        self.assertTrue(
            all(
                sum(item.sport == "Basketball" for item in panel.selections) == 2
                for panel in panels
            )
        )
        self.assertEqual(
            len({item.event_id for panel in panels for item in panel.selections}),
            12,
        )

    def test_daily_fetch_keeps_available_picks_and_warns_after_sport_stats(self):
        match_date = datetime(2026, 11, 24, 12, tzinfo=timezone.utc).date()
        event = event_fixture()
        event["commence_time"] = "2026-11-24T17:00:00Z"

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            return ([event], {}) if path.endswith("/events") else ([event], {})

        output = StringIO()
        with patch("generate_pronos.api_get", side_effect=fake_api_get), redirect_stdout(output):
            panels_by_date, _, _ = fetch_daily_panels(
                "test-key",
                [match_date],
                datetime(2026, 11, 24, 8, tzinfo=timezone.utc),
                {"soccer_epl": ("Football", "Premier League")},
                [],
            )

        self.assertEqual(
            [len(panel.selections) for panel in panels_by_date[match_date]],
            [1, 0, 0],
        )
        log = output.getvalue()
        self.assertLess(log.index("sélection(s) admissible(s)"), log.index("Avertissement"))
        self.assertIn("seront tout de même publiés", log)

    def test_daily_fetch_stops_after_twelve_picks_for_date(self):
        match_date = datetime(2026, 11, 24, 12, tzinfo=timezone.utc).date()
        events = []
        for index in range(12):
            event = event_fixture()
            event["id"] = f"event-{index}"
            event["home_team"] = f"Home {index}"
            event["away_team"] = f"Away {index}"
            event["commence_time"] = f"2026-11-24T{12 + index % 8:02}:00:00Z"
            for bookmaker in event["bookmakers"]:
                for outcome in bookmaker["markets"][0]["outcomes"]:
                    if outcome["name"] == "Home FC":
                        outcome["name"] = event["home_team"]
                    elif outcome["name"] == "Away FC":
                        outcome["name"] = event["away_team"]
            events.append(event)

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            return (events, {}) if path.endswith("/events") else (events, {"x-requests-remaining": "499"})

        with patch("generate_pronos.api_get", side_effect=fake_api_get) as api_get:
            panels_by_date, remaining, request_count = fetch_daily_panels(
                "test-key",
                [match_date],
                datetime(2026, 11, 24, 8, tzinfo=timezone.utc),
                {"soccer_epl": ("Football", "Premier League")},
                [],
            )

        self.assertTrue(all(len(panel.selections) == 4 for panel in panels_by_date[match_date]))
        self.assertEqual(request_count, 1)
        self.assertEqual(remaining, ["499"])
        self.assertEqual(api_get.call_count, 2)
        odds_call = next(
            request for request in api_get.call_args_list
            if request.args[0].endswith("/odds")
        )
        self.assertEqual(odds_call.args[1]["markets"], "h2h,totals")

    def test_daily_fetch_skips_any_date_already_present_in_sheets(self):
        match_date = datetime(2026, 11, 24, 12, tzinfo=timezone.utc).date()
        existing = [
            list(SHEET_HEADERS),
            [
                "2026-11-24", "1", "En cours", "Football",
                "Premier League", "Locked - Match", "Vainqueur 1",
                "1,30", "07:00", "1,30", "", "",
            ],
        ]
        output = StringIO()

        with patch("generate_pronos.api_get") as api_get, redirect_stdout(output):
            panels_by_date, _, request_count = fetch_daily_panels(
                "test-key",
                [match_date],
                datetime(2026, 11, 24, 8, tzinfo=timezone.utc),
                {"soccer_epl": ("Football", "Premier League")},
                existing,
            )

        self.assertEqual(panels_by_date, {})
        self.assertEqual(request_count, 0)
        api_get.assert_not_called()
        self.assertIn("aucun appel API ni modification", output.getvalue())

    def test_daily_fetch_caps_odds_requests_across_dates(self):
        target_dates = [
            datetime(2026, 11, 24, 12, tzinfo=timezone.utc).date(),
            datetime(2026, 11, 25, 12, tzinfo=timezone.utc).date(),
        ]
        sports = {
            f"soccer_competition_{index}": ("Football", f"Competition {index}")
            for index in range(14)
        }
        event = event_fixture()

        def fake_api_get(path, params, api_key, retry_rate_limit=True):
            return ([event], {}) if path.endswith("/events") else ([], {})

        with patch("generate_pronos.api_get", side_effect=fake_api_get) as api_get:
            _, _, request_count = fetch_daily_panels(
                "test-key",
                target_dates,
                datetime(2026, 11, 24, 8, tzinfo=timezone.utc),
                sports,
                [],
            )

        odds_calls = [
            request
            for request in api_get.call_args_list
            if request.args[0].endswith("/odds")
        ]
        self.assertEqual(request_count, 12)
        self.assertEqual(len(odds_calls), 12)

    def test_sheet_merge_keeps_recent_history_and_locked_matches(self):
        now = datetime(2026, 11, 24, 8, tzinfo=timezone.utc)
        header = [
            "Date", "Type de Case", "Statut global", "Discipline",
            "Compétition", "Match", "Prono", "Cote", "Heure",
            "Cote totale", "Résultat", "Score",
        ]
        existing = [
            header,
            ["2026-11-13", "1", "Gagné", "Football", "Premier League", "Old - Match",
             "Vainqueur 1", "1,30", "12:00", "1,30", "Gagné", "1 - 0"],
            ["2026-11-24", "1", "En cours", "Football", "Premier League", "Locked - Match",
             "Vainqueur 1", "1,30", "07:00", "1,30", "", ""],
        ]
        generated = [
            header,
            ["2026-11-24", "1", "À venir", "Football", "Premier League", "Locked - Match",
             "Vainqueur 1", "1,30", "07:00", "1,30", "", ""],
            ["2026-11-25", "2", "À venir", "Football", "Premier League", "New - Match",
             "Vainqueur 1", "1,30", "12:00", "1,30", "", ""],
        ]

        merged = merge_sheet_rows(existing, generated, now)

        self.assertEqual(len(merged), 3)
        self.assertEqual(merged[1][5], "Locked - Match")
        self.assertEqual(merged[2][5], "New - Match")

    def test_sheet_merge_preserves_full_days_and_accepts_after_tomorrow(self):
        now = datetime(2026, 11, 24, 8, tzinfo=timezone.utc)
        header = [
            "Date", "Type de Case", "Statut global", "Discipline",
            "Compétition", "Match", "Prono", "Cote", "Heure",
            "Cote totale", "Résultat", "Score",
        ]
        existing = [header]
        for panel in ("1", "2", "3"):
            for index in range(4):
                number = (int(panel) - 1) * 4 + index
                existing.append(
                    [
                        "2026-11-24", panel, "À venir", "Football", "Premier League",
                        f"Home {number} - Away {number}", "Vainqueur 1", "1,30",
                        "18:00", "1,30", "", "",
                    ]
                )
        generated = [
            header,
            ["2026-11-24", "1", "À venir", "Football", "Premier League",
             "Replacement - Match", "Vainqueur 1", "1,30", "19:00", "1,30", "", ""],
            ["2026-11-26", "1", "À venir", "Football", "Premier League",
             "New Day - Match", "Vainqueur 1", "1,30", "19:00", "1,30", "", ""],
            ["2026-11-27", "1", "À venir", "Football", "Premier League",
             "Outside Window - Match", "Vainqueur 1", "1,30", "19:00", "1,30", "", ""],
        ]

        merged = merge_sheet_rows(existing, generated, now)

        self.assertEqual(len(merged), 14)
        self.assertEqual(merged[1:], existing[1:] + [generated[2]])

    def test_sheet_merge_replaces_only_an_incomplete_day_with_twelve_new_picks(self):
        day = date(2026, 11, 23)
        now = datetime(2026, 11, 23, 0, tzinfo=timezone.utc)
        existing = [
            list(SHEET_HEADERS),
            [
                day.isoformat(), "1", "À venir", "Football", "Premier League",
                "Old - Match", "Vainqueur 1", "1,30", "20:00",
                "1,30", "", "",
            ],
        ]
        picks = diverse_selections("replacement", 12)
        panels = build_daily_panels(picks, {})
        generated = panels_to_sheet_rows(panels)

        merged = merge_sheet_rows(
            existing, generated, now, replace_dates={day}
        )

        self.assertEqual(len(merged), 13)
        self.assertNotIn("Old - Match", [row[5] for row in merged[1:]])
        self.assertEqual(
            [sum(row[1] == panel for row in merged[1:]) for panel in ("1", "2", "3")],
            [4, 4, 4],
        )

    def test_sheet_merge_keeps_old_rows_when_replacement_is_still_incomplete(self):
        day = date(2026, 11, 23)
        now = datetime(2026, 11, 23, 0, tzinfo=timezone.utc)
        existing = [
            list(SHEET_HEADERS),
            [
                day.isoformat(), "1", "À venir", "Football", "Premier League",
                "Old - Match", "Vainqueur 1", "1,30", "20:00",
                "1,30", "", "",
            ],
        ]
        generated = panels_to_sheet_rows(
            [Panel(number=1, selections=diverse_selections("new", 1))]
        )

        merged = merge_sheet_rows(
            existing, generated, now, replace_dates={day}
        )

        self.assertIn("Old - Match", [row[5] for row in merged[1:]])
        self.assertIn("Home new-0 - Away new-0", [row[5] for row in merged[1:]])

    def test_sheet_rows_match_pwa_columns_and_time_format(self):
        panels = [Panel(number=1, selections=[selection("f-1")]),
                  Panel(number=2, selections=[]),
                  Panel(number=3, selections=[])]

        rows = panels_to_sheet_rows(panels)

        self.assertEqual(
            rows[0],
            [
                "Date", "Type de Case", "Statut global", "Discipline",
                "Compétition", "Match", "Prono", "Cote", "Heure",
                "Cote totale", "Résultat", "Score",
            ],
        )
        self.assertEqual(rows[1][8], "18:00")
        self.assertEqual(rows[1][5], "Home f-1 - Away f-1")

    def test_locked_incomplete_date_is_reported_without_failing_or_writing(self):
        class FakeWorksheet:
            title = "Matchs"

            def __init__(self):
                self.values = [
                    list(SHEET_HEADERS),
                    [
                        "2026-11-24", "1", "En cours", "Football",
                        "Premier League", "Locked - Match", "Vainqueur 1",
                        "1,30", "07:00", "1,30", "", "",
                    ],
                ]
                self.updates = 0

            def get_all_values(self):
                return self.values

            def update(self, **kwargs):
                self.updates += 1

        worksheet = FakeWorksheet()
        rows = [list(SHEET_HEADERS)]
        for panel in ("1", "2", "3"):
            for index in range(4):
                rows.append(
                    [
                        "2026-11-24", panel, "À venir", "Football",
                        "Premier League", f"Home {panel}-{index} - Away {panel}-{index}",
                        "Vainqueur 1", "1,30", "18:00", "1,30", "", "",
                    ]
                )
        output = StringIO()

        with redirect_stdout(output):
            write_google_sheet(
                rows,
                datetime(2026, 11, 24, 8, tzinfo=timezone.utc),
                worksheet,
                [
                    datetime(2026, 11, 24).date(),
                    datetime(2026, 11, 25).date(),
                ],
            )

        self.assertIn("Information :", output.getvalue())
        self.assertIn("verrouillés", output.getvalue())
        self.assertEqual(worksheet.updates, 0)


if __name__ == "__main__":
    unittest.main()
