import unittest
from unittest import mock

from app.cytb import schedule


class Schedule(unittest.TestCase):
    def test_weekly_task_for_the_chosen_day_and_time(self):
        with mock.patch.object(schedule, "app_command", return_value=["C:\\Program Files\\CYT\\CleanYourTVBetter 1.0.0.exe"]):
            args = schedule.schtasks_args({"weekly_check": True, "check_day": "Friday", "check_time": "21:00"})
        self.assertEqual(args[:5], ["schtasks", "/Create", "/TN", schedule.TASK, "/TR"])
        self.assertEqual(args[5], '"C:\\Program Files\\CYT\\CleanYourTVBetter 1.0.0.exe" --weekly-check')
        self.assertEqual(args[6:], ["/SC", "WEEKLY", "/D", "FRI", "/ST", "21:00", "/IT", "/F"])

    def test_turning_it_off_deletes_the_task(self):
        self.assertEqual(schedule.schtasks_args({"weekly_check": False}), ["schtasks", "/Delete", "/TN", schedule.TASK, "/F"])

    def test_odd_values_fall_back_to_sunday_morning(self):
        args = schedule.schtasks_args({"weekly_check": True, "check_day": "Caturday", "check_time": "25:99"})
        self.assertIn("SUN", args)
        self.assertIn("09:00", args)

    def test_task_run_fits_schtasks_limit(self):
        with mock.patch.object(schedule, "app_command", return_value=["C:\\Users\\Some Long Name\\AppData\\Local\\x.exe"]):
            self.assertLessEqual(len(schedule.task_run()), 262)
