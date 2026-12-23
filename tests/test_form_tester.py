from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from survey_bot import form_tester
from survey_bot import browser as br
from survey_bot.errors import BrowserError
from survey_bot.models import FormSchema, Question, QuestionType


class FormTesterTest(unittest.TestCase):
    def test_allows_intro_page_with_next_button(self) -> None:
        schema = FormSchema(
            form_url="https://docs.google.com/forms/d/e/test/viewform",
            form_title="Form test",
            source="INSPECTOR",
            inspected_at="2026-12-22T00:00:00+00:00",
            questions=[
                Question(
                    id="q1",
                    title="Câu hỏi",
                    type=QuestionType.SHORT_ANSWER,
                )
            ],
        )
        state = {
            "closed": False,
            "login_required": False,
            "captcha": False,
            "items_present": False,
            "has_next": True,
        }

        with TemporaryDirectory() as tmp:
            settings = SimpleNamespace(
                questions_path=Path(tmp) / "questions.json",
                form_url="",
                page_load_timeout=10,
                output_dir=Path(tmp),
            )
            with (
                patch.object(form_tester.FormSchema, "load", return_value=schema),
                patch.object(
                    form_tester.br,
                    "chrome_driver",
                    return_value=nullcontext(object()),
                ),
                patch.object(form_tester.br, "open_form", return_value=state),
                patch.object(form_tester.br, "iter_pages", return_value=iter([])),
            ):
                report = form_tester.test_form(settings)

        self.assertTrue(report["load_ok"])
        self.assertNotEqual(report["status"], "BLOCKED")


class FindButtonTest(unittest.TestCase):
    def test_normalizes_decomposed_vietnamese_submit_label(self) -> None:
        submit = MagicMock()
        submit.is_displayed.return_value = True
        submit.text = "G\u01b0\u0309i"
        submit.get_attribute.return_value = "G\u01b0\u0309i"
        driver = MagicMock()
        driver.find_elements.return_value = [submit]

        button = br.find_button(driver, br.SUBMIT_LABELS)

        self.assertIs(button, submit)


class RandomFillTest(unittest.TestCase):
    def test_randomizes_multiple_choice(self) -> None:
        radios = [MagicMock(), MagicMock()]
        for radio in radios:
            radio.is_enabled.return_value = True
        item = MagicMock()
        item.find_elements.return_value = radios
        question = MagicMock(type=form_tester.QuestionType.MULTIPLE_CHOICE)
        driver = MagicMock()

        with (
            patch.object(form_tester.random, "choice", return_value=radios[1]),
            patch.object(form_tester.br, "click_js") as click_js,
        ):
            form_tester._fill_random_item(driver, item, question)

        click_js.assert_called_once_with(driver, radios[1])

    def test_skips_short_answer(self) -> None:
        item = MagicMock()
        question = MagicMock(type=form_tester.QuestionType.SHORT_ANSWER)

        form_tester._fill_random_item(MagicMock(), item, question)

        item.find_elements.assert_not_called()


class TestSubmissionTest(unittest.TestCase):
    def test_submit_test_runs_five_independent_attempts(self) -> None:
        schema = FormSchema(
            form_url="https://docs.google.com/forms/d/e/test/viewform",
            form_title="Form test",
            source="INSPECTOR",
            inspected_at="2026-12-22T00:00:00+00:00",
            questions=[],
        )
        state = {
            "closed": False,
            "login_required": False,
            "captcha": False,
            "items_present": True,
            "has_next": False,
        }

        with TemporaryDirectory() as tmp:
            settings = SimpleNamespace(
                questions_path=Path(tmp) / "questions.json",
                form_url="",
                page_load_timeout=10,
                output_dir=Path(tmp),
            )
            with (
                patch.object(form_tester.FormSchema, "load", return_value=schema),
                patch.object(
                    form_tester.br,
                    "chrome_driver",
                    return_value=nullcontext(object()),
                ),
                patch.object(form_tester.br, "open_form", return_value=state),
                patch.object(form_tester.br, "iter_pages", return_value=iter([])),
                patch.object(
                    form_tester,
                    "_single_test_submission",
                    return_value={"performed": True, "confirmed": True},
                ) as submit,
            ):
                report = form_tester.test_form(settings, submit_test=True)

        self.assertEqual(submit.call_count, 5)
        self.assertEqual(report["test_submission"]["attempt_count"], 5)
        self.assertEqual(report["test_submission"]["confirmed_count"], 5)

    def test_required_short_answer_reports_clear_block_reason(self) -> None:
        schema = FormSchema(
            form_url="https://docs.google.com/forms/d/e/test/viewform",
            form_title="Form test",
            source="INSPECTOR",
            inspected_at="2026-12-22T00:00:00+00:00",
            questions=[
                Question(
                    id="q1",
                    title="Họ tên",
                    type=QuestionType.SHORT_ANSWER,
                    required=True,
                )
            ],
        )
        state = {
            "closed": False,
            "login_required": False,
            "captcha": False,
            "items_present": True,
            "has_next": True,
        }

        with TemporaryDirectory() as tmp:
            settings = SimpleNamespace(
                questions_path=Path(tmp) / "questions.json",
                form_url="",
                page_load_timeout=10,
                output_dir=Path(tmp),
            )
            with (
                patch.object(form_tester.FormSchema, "load", return_value=schema),
                patch.object(
                    form_tester.br,
                    "chrome_driver",
                    return_value=nullcontext(object()),
                ),
                patch.object(form_tester.br, "open_form", return_value=state),
                patch.object(form_tester.br, "iter_pages", side_effect=BrowserError("blocked")),
                patch.object(form_tester, "_probe_required", return_value="OK"),
            ):
                report = form_tester.test_form(settings, submit_test=True)

        self.assertEqual(report["status"], "FAIL")
        self.assertIn("Họ tên", report["test_submission"]["reason"])
        self.assertEqual(report["test_submission"]["attempt_count"], 0)


if __name__ == "__main__":
    unittest.main()
