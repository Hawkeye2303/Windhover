"""Session summary and overlay text (no Qt needed)."""
import unittest

from tests.test_tracker import Script
from windhover.tracker import summarize
from windhover.ui.view_model import OverlayNote, build_view, format_duration


class SummaryTests(unittest.TestCase):
    def test_summary_counts_maps_and_averages_finished_ones(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1)         # 4 min
        s.died(1)
        s.enter(4, "HideoutCanal")
        s.enter(6, "MapBluff", seed=2)         # 6 min
        s.enter(12, "HideoutCanal")
        s.enter(13, "ExpeditionLogBook_Atoll", seed=3)
        s.enter(20, "HideoutCanal")
        s.enter(30, "MapPort", seed=4)         # open: not in the average
        summary = summarize(s.tracker.session, s.at(60))
        self.assertEqual(summary.maps, 3)
        self.assertEqual(summary.maps_per_hour, 3.0)
        self.assertEqual(summary.avg_map_seconds, 300)
        self.assertEqual(summary.median_map_seconds, 300)
        self.assertEqual(summary.deaths, 1)
        self.assertEqual(summary.runs_by_type, {"map": 3, "expedition_logbook": 1})


    def test_time_away_between_visits_is_paused_by_default(self):
        """v0.79.18 (the first-install test, item 5): one rule for the hideout, towns and the
        Well of Souls: the time away between two visits of a map is left out of its time
        and of maps per hour (it still counts in the session); off, both include it."""
        for hub in ("HideoutCanal", "G1_town", "Abyss_Hub"):
            with self.subTest(hub=hub):
                s = Script()
                s.start(0)
                s.enter(0, "MapCrypt", seed=1)     # 4 min inside
                s.enter(4, hub)                    # 6 min away, then back
                s.enter(10, "MapCrypt", seed=1)    # 2 min more
                s.enter(12, "HideoutCanal")
                s.enter(14, "MapBluff", seed=2)    # ends Crypt (last inside at 12)
                crypt = s.runs[0]
                self.assertEqual(crypt.seconds, 6 * 60)            # only the time inside
                self.assertEqual(crypt.paused_seconds, 6 * 60)
                self.assertEqual(crypt.shown_seconds(True), 6 * 60)
                self.assertEqual(crypt.shown_seconds(False), 12 * 60)
                on = summarize(s.tracker.session, s.at(30))
                off = summarize(s.tracker.session, s.at(30), pause=False)
                self.assertEqual(on.duration_seconds, off.duration_seconds)   # the session
                self.assertEqual(on.median_map_seconds, 6 * 60)
                self.assertEqual(off.median_map_seconds, 12 * 60)
                self.assertAlmostEqual(on.maps_per_hour, 2 / (24 / 60))       # 30 - 6 min
                self.assertAlmostEqual(off.maps_per_hour, 2 / (30 / 60))

    def test_the_live_timer_pauses_away_from_the_map_or_runs_on(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1)
        s.enter(4, "HideoutCanal")
        tracker = s.tracker
        self.assertEqual(tracker.current_run_seconds(s.at(7)), 4 * 60)      # paused
        self.assertEqual(tracker.current_run_paused(s.at(7)), 0)   # not between visits yet
        tracker.pause_in_hubs = False
        self.assertEqual(tracker.current_run_seconds(s.at(7)), 7 * 60)      # runs on
        tracker.pause_in_hubs = True
        s.enter(9, "MapCrypt", seed=1)                                      # back inside
        self.assertEqual(tracker.current_run_seconds(s.at(10)), 5 * 60)
        self.assertEqual(tracker.current_run_paused(s.at(10)), 5 * 60)     # 4 → 9
        on = summarize(tracker.session, s.at(10), True, tracker.current_run_paused(s.at(10)))
        self.assertAlmostEqual(on.maps_per_hour, 1 / (5 / 60))
        view = build_view(tracker, s.at(10))
        self.assertEqual(view.run_timer, "5:00")
        tracker.pause_in_hubs = False
        self.assertEqual(build_view(tracker, s.at(10)).run_timer, "10:00")

    def test_a_stored_runs_shown_time_follows_the_switch(self):
        from windhover.ui.history_view import run_row, stored_run_seconds
        row = {"id": 1, "started_at": "2026-12-14 20:00:00", "ended_at": "2026-12-14 20:12:00",
               "area_name": "Crypt", "area_id": "MapCrypt", "run_type": "map",
               "area_level": 80, "seconds": 300.0, "sub_area_seconds": 60.0,
               "sub_area_count": 1, "sub_area_types": "abyss", "deaths": 0,
               "end_reason": "new_run", "follows_run_id": None, "follow_up_id": None,
               "league": "Conquerors of Wraeclast"}
        self.assertEqual(stored_run_seconds(row), 360)
        self.assertEqual(stored_run_seconds(row, pause=False), 720)
        self.assertEqual(run_row(row)[5], "6:00")
        self.assertEqual(run_row(row, pause=False)[5], "12:00")
        self.assertEqual(stored_run_seconds(dict(row, ended_at=None), pause=False), 360)

    def test_a_reliquary_vault_is_never_a_map(self):
        """v0.38.0: not in the number of maps, per hour, the median, fastest or slowest."""
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1)               # 4 min
        s.enter(4, "HideoutCanal")
        s.enter(5, "MapVoidReliquary", seed=7, level=65)   # 0:30
        s.enter(5.5, "HideoutCanal")
        s.enter(6, "MapBluff", seed=2)               # 6 min
        s.enter(12, "HideoutCanal")
        s.enter(13, "MapVoidReliquary", seed=8, level=65)  # ends Bluff; running: no ring
        summary = summarize(s.tracker.session, s.at(60))
        self.assertEqual((summary.maps, summary.maps_per_hour, summary.median_map_seconds),
                         (2, 2.0, 300))
        self.assertEqual(summary.runs_by_type, {"map": 2, "reliquary_vault": 2})
        view = build_view(s.tracker, s.at(13.5))
        self.assertEqual(view.run_detail, "Reliquary vault · level 65")
        self.assertIsNone(view.progress)
        self.assertIn("2 maps", view.session)

    def test_a_special_area_is_never_a_map(self):
        """v0.39.0: Moment of Zen, Hilda's Campsite and the claimable hideouts, like the
        vault: not in the number of maps, per hour, the median; no ring."""
        s = Script()
        s.start(0)
        s.enter(0, "MapCrypt", seed=1)               # 4 min
        s.enter(4, "HideoutCanal")
        s.enter(5, "MapUniqueMerchant03_Raft", seed=7, level=65)   # 0:30
        s.enter(5.5, "HideoutCanal")
        s.enter(6, "MapBluff", seed=2)               # 6 min
        s.enter(12, "HideoutCanal")
        s.enter(12.5, "Map_HildaCampsite", seed=9, level=65)       # 0:30
        s.enter(13, "HideoutCanal")
        s.enter(14, "MapHideoutCanal_Claimable", seed=8, level=65)  # running: no ring
        summary = summarize(s.tracker.session, s.at(60))
        self.assertEqual((summary.maps, summary.maps_per_hour, summary.median_map_seconds),
                         (2, 2.0, 300))
        self.assertEqual(summary.runs_by_type, {"map": 2, "special_area": 3})
        view = build_view(s.tracker, s.at(14.5))
        self.assertEqual(view.run_detail, "Special area · level 65")
        self.assertIsNone(view.progress)
        self.assertIn("2 maps", view.session)


class ViewTests(unittest.TestCase):
    def test_format_duration(self):
        self.assertEqual([format_duration(x) for x in (0, 65, 3600, 3725.9)],
                         ["0:00", "1:05", "1:00:00", "1:02:05"])

    def test_active_run_with_live_timer_and_sub_area(self):
        s = Script()
        s.start(0)
        s.enter(0, "MapAlpineRidge", seed=1)
        s.loading(0, "Alpine Ridge")
        s.enter(2, "Abyss_Depths1", seed=9)
        s.enter(3, "MapAlpineRidge", seed=1)
        view = build_view(s.tracker, s.at(4.5))
        self.assertEqual((view.run_title, view.run_detail), ("Alpine Ridge", "Map · level 80"))
        self.assertEqual(view.run_timer, "4:30")              # includes the ongoing visit
        self.assertEqual(view.sub_detail, "incl. 1:00 in league areas")
        self.assertTrue(view.can_end_run)
        self.assertEqual(view.session, "Session 4:30 · 1 map · 13.3/h · 0 deaths")

    def test_overlay_figures_and_the_rings_progress(self):
        """v0.35.0: the session's figures as a row, the running map's share of the median."""
        s = Script()
        s.start(0)
        for i, minutes in enumerate((4, 6)):
            s.enter(10 * i, "HideoutCanal")
            s.enter(10 * i + 1, "MapBluff", seed=10 + i)
            s.enter(10 * i + 1 + minutes, "HideoutCanal")
        s.died(21.5)
        s.enter(21, "MapBluff", seed=99)
        view = build_view(s.tracker, s.at(23.5))
        self.assertEqual(view.stats, (("23:30", "session", ""), ("3", "maps", ""),
                                      ("7.7", "per hour", ""), ("5:00", "median", ""),
                                      ("1", "death", "bad")))
        self.assertEqual(view.progress, 0.5)                  # 2:30 of the 5:00 median
        first = Script()
        first.start(0)
        first.enter(0, "MapBluff", seed=1)
        view = build_view(first.tracker, first.at(1))
        self.assertIsNone(view.progress)                      # no median yet: no arc
        self.assertEqual(view.stats[-1], ("0", "deaths", ""))

    def test_hideout_without_run(self):
        s = Script()
        s.enter(0, "HideoutCanal")
        s.loading(0.1, "Canal Hideout")
        view = build_view(s.tracker, s.at(1))
        self.assertEqual((view.run_title, view.location, view.can_end_run),
                         ("No active run", "Hideout: Canal Hideout", False))

    def test_game_closed_and_not_tracking(self):
        s = Script()
        s.enter(0, "HideoutCanal")
        s.close(1)
        self.assertEqual(build_view(s.tracker, s.at(2)).location, "Game not running")
        note = OverlayNote("Client.txt not found", "Client.txt not found. Set its path …")
        view = build_view(None, s.at(2), (note,))
        self.assertEqual((view.run_title, view.notes), ("Not tracking", (note,)))


class HistoryViewTests(unittest.TestCase):
    def test_session_view_current_session_with_time_per_location(self):
        from windhover.ui.history_view import build_session_view
        s = Script()
        s.start(0)
        s.enter(1, "HideoutCanal")             # 1 min at login / character select
        s.enter(10, "MapCrypt", seed=1)
        s.loading(10.05, "Crypt")              # 3 s loading
        s.focus(15, False)                     # 2 min alt-tabbed
        s.focus(17, True)
        s.enter(20, "HideoutCanal")
        s.enter(25, "ExpeditionLogBook_Atoll", seed=3)
        s.enter(26, "G1_town")
        s.enter(27, "ExpeditionLogBook_Atoll", seed=3)
        s.died(28)
        view = build_session_view(s.tracker, s.at(30))       # in the logbook
        self.assertEqual((view.title, view.badge, view.when),
                         ("Current session", "Live", "Tuesday 22 September 2026 · started 20:00"))
        tiles = {t.label: t for t in view.tiles}
        self.assertEqual([(t.label, t.value, t.note) for t in view.tiles],
                         [("Duration", "30:00", "26:57 playing"),
                          ("Maps", "1", "last: Crypt · 10:00"),
                          ("Maps per hour", "2.0", "27% of the time in maps"),
                          ("Median map", "10:00", "finished maps only"),
                          ("Deaths", "1", "1.00 per map"),
                          ("Bosses & league", "1", "1 Expedition logbook")])
        self.assertTrue(tiles["Deaths"].alert)
        self.assertEqual(len({t.icon for t in view.tiles}), 6)
        rows = [(t.key, t.time, t.percent, t.detail, t.playing) for t in view.time]
        self.assertEqual(rows, [("maps", "7:57", 27, "", True),
                                ("league", "4:00", 13, "", True),
                                ("hideout", "15:00", 50, "Hideout 14:00 · Town 1:00", True),
                                ("away", "2:00", 7, "", False), ("loading", "0:03", 0, "", False),
                                ("menus", "1:00", 3, "", False)])
        self.assertEqual(sum(t.seconds for t in view.time), 30 * 60)   # adds up to the duration
        # one part present: named after it, no sub-row; two: the split with their times
        self.assertEqual([t.label for t in view.time][:3],
                         ["Maps", "League areas", "Hideout & town"])
        self.assertEqual(view.time[2].parts, (("Hideout", "14:00"), ("Town", "1:00")))
        self.assertEqual(view.time[1].parts, ())

    def test_session_details_for_the_charts_and_lists(self):
        """v0.33.0: map times with deaths and the median, maps per hour after each map, the
        latest maps against the median, where the deaths were, bosses and league by kind."""
        from windhover.ui.history_view import build_session_view
        s = Script()
        s.start(0)
        s.enter(1, "HideoutCanal")
        for i, (start, length) in enumerate(((2, 5), (8, 7), (16, 6))):
            s.enter(start, f"MapCrypt{i}", seed=10 + i)
            s.loading(start + 0.05, f"Crypt {i + 1}")
            if i == 1:
                s.died(start + 3)
            s.enter(start + length, "HideoutCanal")
        s.enter(23, "ExpeditionLogBook_Atoll", seed=3)
        s.enter(25, "HideoutCanal")
        s.enter(26, "MapBluff", seed=20)
        s.loading(26.05, "Bluff")
        d = build_session_view(s.tracker, s.at(28)).details
        self.assertEqual(d.map_seconds[:3], (300.0, 420.0, 360.0))
        self.assertEqual(round(d.map_seconds[3]), 120)          # running: live seconds
        self.assertEqual((d.map_deaths, d.running, d.median), ((0, 1, 0, 0), True, 360.0))
        self.assertEqual((d.fastest, d.slowest), (300.0, 420.0))
        self.assertEqual(len(d.rate), 3)
        self.assertEqual(d.rate[-1], round(3 / (22 / 60), 2))   # 3 maps after 22 minutes
        self.assertEqual([(r.name, r.status, r.delta, r.sign) for r in d.latest],
                         [("Bluff", "running", "–", 0), ("Crypt 3", "", "±0:00", 0),
                          ("Crypt 2", "1 death", "+1:00", 1), ("Crypt 1", "", "−1:00", -1)])
        self.assertTrue(d.latest[2].bad_status)
        self.assertEqual([(r.label, r.detail) for r in d.deaths], [("Crypt 2", "map 2")])
        self.assertEqual([(r.label, r.detail) for r in d.others],
                         [("Expedition logbook", "2:00")])
        self.assertGreater(d.total, d.playing)

    def test_a_vault_stays_out_of_the_session_pages_map_figures(self):
        """v0.38.0: not in the map times chart, the latest maps or "vs median"; its time
        is under "League areas & bosses" and it is listed with the league content."""
        from windhover.ui.history_view import build_session_view
        s = Script()
        s.start(0)
        s.enter(1, "MapCrypt", seed=1)
        s.enter(6, "HideoutCanal")
        s.enter(7, "MapVoidReliquary", seed=7, level=65)
        s.loading(7.05, "The Reliquary Vault")
        s.enter(8, "HideoutCanal")
        s.enter(9, "MapBluff", seed=2)
        s.enter(15, "HideoutCanal")
        s.enter(15.5, "MapVoidReliquary", seed=8, level=65)   # ends Bluff
        view = build_session_view(s.tracker, s.at(16))
        d = view.details
        self.assertEqual(d.map_seconds, (300.0, 360.0))
        self.assertEqual((d.fastest, d.median, d.slowest), (300.0, 330.0, 360.0))
        self.assertEqual([r.name for r in d.latest], ["MapBluff", "MapCrypt"])
        self.assertEqual([(r.label, r.detail) for r in d.others],
                         [("Reliquary vault ×2", "1:00")])   # the open one's visit not yet
        league = [t for t in view.time if t.key == "league"]
        self.assertEqual([round(t.seconds) for t in league], [57])   # 3 s loading; the 2nd still loading
        self.assertEqual([t for t in view.tiles if t.label == "Maps"][0].value, "2")

    def test_session_view_after_close_and_empty_states(self):
        from windhover.ui.history_view import build_session_view
        s = Script()
        s.start(0)
        s.enter(0, "HideoutCanal")
        s.close(5)
        view = build_session_view(s.tracker, s.at(60))
        self.assertEqual((view.title, view.badge, view.when),
                         ("Last session", "Ended",
                          "Tuesday 22 September 2026 · 20:00–20:05, game closed"))
        self.assertEqual(view.tiles[0].value, "5:00")
        self.assertEqual(view.tiles[4].note, "")              # no maps: no per-map note
        for view in (build_session_view(None, s.at(60)),
                     build_session_view(Script().tracker, s.at(60))):
            self.assertTrue(view.is_empty and view.empty)
        self.assertEqual(build_session_view(None, s.at(60)).title, "Not tracking")

    def test_last_session_line(self):
        from windhover.ui.history_view import last_session_line
        row = {"started_at": "2026-10-25 15:39:00", "ended_at": "2026-10-25 18:19:45",
               "last_event_at": None, "maps": 8}
        self.assertEqual(last_session_line(row),
                         "Last session: Sunday 25 October 2026 · 8 maps · 2:40:45")
        self.assertEqual(last_session_line(None), "")

    def test_run_row(self):
        from windhover.ui.history_view import run_row
        row = {"started_at": "2026-12-04 21:03:07", "area_name": "Crypt", "area_id": "MapCrypt",
               "run_type": "map", "area_level": 80, "seconds": 240.0, "sub_area_seconds": 70.0,
               "sub_area_count": 1, "sub_area_types": "abyss", "deaths": 2,
               "end_reason": "new_run", "league": "Standard"}
        self.assertEqual(run_row(row), ("2026-12-04 21:03", "Crypt", "Map", "Standard", "80",
                                        "5:10", "2", "Abyss · 1:10"))
        three = row | {"sub_area_count": 3, "sub_area_types": "abyss,breach_domain,abyss"}
        self.assertEqual(run_row(three)[7], "Abyss ×2, Breach domain · 1:10")
        open_row = row | {"area_name": None, "end_reason": None, "deaths": 0, "sub_area_count": 0,
                          "sub_area_types": None, "sub_area_seconds": 0.0,
                          "run_type": "pinnacle_boss", "league": None}
        self.assertEqual(run_row(open_row), ("2026-12-04 21:03", "MapCrypt", "Pinnacle boss", "–",
                                             "80", "4:00 (ongoing)", "0", "–"))

    def test_follow_ups_sit_under_their_setup_with_the_pair_total(self):
        from windhover.ui.history_view import Role, arrange_runs, run_row

        def row(i, name, follows=None, follow_up=None, seconds=60.0):
            return {"id": i, "started_at": f"2026-10-25 12:{i:02d}:00", "area_name": name,
                    "area_id": name, "run_type": "map", "area_level": 80, "seconds": seconds,
                    "sub_area_seconds": 0.0, "sub_area_count": 0, "sub_area_types": None,
                    "deaths": 0, "end_reason": "new_run", "follows_run_id": follows,
                    "follow_up_id": follow_up, "league": "Forbidden Rites"}
        # newest first: Bluff, the follow-up (4) of Vaal City (3), Crypt
        rows = [row(5, "Bluff"), row(4, "Vaal City", follows=3, seconds=921.0),
                row(3, "Vaal City", follow_up=4, seconds=252.0), row(2, "Crypt")]
        arranged = arrange_runs(rows)
        self.assertEqual([(r["id"], role) for r, role, _ in arranged],
                         [(5, Role.PLAIN), (3, Role.SETUP), (4, Role.UNDER), (2, Role.PLAIN)])
        setup, under = arranged[1], arranged[2]
        self.assertEqual(run_row(*setup)[1], "Vaal City · setup")
        self.assertEqual(run_row(*under)[1], "    ↳ +1 level run")
        self.assertEqual(run_row(*under)[5], "15:21 (pair 19:33)")   # its own time, then both
        # only one of the pair loaded: labelled, not indented
        alone = arrange_runs(rows[:2])
        self.assertEqual([role for _, role, _ in alone], [Role.PLAIN, Role.FOLLOW_UP])
        self.assertEqual(run_row(*alone[1])[1], "Vaal City · +1 level run")
        self.assertEqual(arrange_runs(rows[2:3])[0][1], Role.SETUP)

    def test_overlay_marks_a_follow_up(self):
        from tests.test_tracker import Script
        s = Script()
        s.enter(0, "MapCrypt", seed=1, level=80)
        s.enter(2, "HideoutCanal")
        s.enter(3, "MapCrypt", seed=2, level=81)
        view = build_view(s.tracker, Script.at(4))
        self.assertEqual(view.run_detail, "Map · level 81 · +1 level run")


if __name__ == "__main__":
    unittest.main()
