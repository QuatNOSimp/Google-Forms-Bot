from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

from survey_bot import form_inspector
from survey_bot.errors import InspectionError
from survey_bot.models import Question, QuestionType


class InspectFormTest(unittest.TestCase):
    def test_allows_intro_page_with_next_button(self) -> None:
        question = Question(
            id="q1",
            title="Câu hỏi đầu tiên",
            type=QuestionType.SHORT_ANSWER,
        )
        state = {
            "captcha": False,
            "login_required": False,
            "closed": False,
            "items_present": False,
            "has_next": True,
        }

        with TemporaryDirectory() as tmp:
            settings = SimpleNamespace(
                questions_path=Path(tmp) / "questions.json",
                page_load_timeout=10,
            )
            with (
                patch.object(
                    form_inspector.br,
                    "chrome_driver",
                    return_value=nullcontext(object()),
                ),
                patch.object(form_inspector.br, "open_form", return_value=state),
                patch.object(form_inspector.br, "form_title", return_value="Form test"),
                patch.object(form_inspector.br, "iter_pages", return_value=iter([1, 2])),
                patch.object(
                    form_inspector.br,
                    "displayed_items",
                    side_effect=[[], [object()]],
                ),
                patch.object(form_inspector, "parse_item", return_value=question),
                patch.object(form_inspector.time, "sleep"),
            ):
                schema = form_inspector.inspect_form(
                    "https://docs.google.com/forms/d/e/test/viewform",
                    settings,
                )

        self.assertEqual(schema.form_title, "Form test")
        self.assertEqual(schema.questions, [question])

    def test_rejects_page_without_items_or_next_button(self) -> None:
        state = {
            "captcha": False,
            "login_required": False,
            "closed": False,
            "items_present": False,
            "has_next": False,
        }
        settings = SimpleNamespace(page_load_timeout=10)

        with (
            patch.object(
                form_inspector.br,
                "chrome_driver",
                return_value=nullcontext(object()),
            ),
            patch.object(form_inspector.br, "open_form", return_value=state),
            self.assertRaises(InspectionError),
        ):
            form_inspector.inspect_form(
                "https://docs.google.com/forms/d/e/test/viewform",
                settings,
            )


class ParseItemTest(unittest.TestCase):
    @staticmethod
    def _option(value: str) -> MagicMock:
        option = MagicMock()
        option.get_attribute.side_effect = lambda name: {
            "data-value": value,
            "aria-label": value,
        }.get(name)
        option.text = ""
        return option

    def test_other_text_does_not_override_radio_group(self) -> None:
        heading = MagicMock(text="Câu hỏi trắc nghiệm")
        group = MagicMock()
        group.find_elements.return_value = [
            self._option("Lựa chọn 1"),
            self._option("Lựa chọn 2"),
        ]
        item = MagicMock()

        def find_elements(by: str, selector: str) -> list[MagicMock]:
            values = {
                form_inspector.br.SEL_HEADING: [heading],
                form_inspector.br.SEL_REQUIRED: [],
                form_inspector.br.SEL_TEXTAREA: [],
                form_inspector.br.SEL_TEXT: [MagicMock()],
                form_inspector.br.SEL_LISTBOX: [],
                form_inspector.br.SEL_RADIOGROUP: [group],
                form_inspector.br.SEL_CHECKBOX: [],
                '[role="button"]': [],
                'input[type="date"], input[type="time"], input[type="file"]': [],
            }
            return values.get(selector, [])

        item.find_elements.side_effect = find_elements
        question = form_inspector.parse_item(MagicMock(), item, "q1")

        self.assertIsNotNone(question)
        self.assertEqual(question.type, QuestionType.MULTIPLE_CHOICE)
        self.assertEqual(question.options, ["Lựa chọn 1", "Lựa chọn 2"])

    def test_other_text_does_not_override_checkbox_group(self) -> None:
        heading = MagicMock(text="Câu hỏi checkbox")
        item = MagicMock()
        checkbox_values = [
            self._option("Đáp án 1"),
            self._option("Đáp án 2"),
        ]

        def find_elements(by: str, selector: str) -> list[MagicMock]:
            values = {
                form_inspector.br.SEL_HEADING: [heading],
                form_inspector.br.SEL_REQUIRED: [],
                form_inspector.br.SEL_TEXTAREA: [],
                form_inspector.br.SEL_TEXT: [MagicMock()],
                form_inspector.br.SEL_LISTBOX: [],
                form_inspector.br.SEL_RADIOGROUP: [],
                form_inspector.br.SEL_CHECKBOX: checkbox_values,
                '[role="button"]': [],
                'input[type="date"], input[type="time"], input[type="file"]': [],
            }
            return values.get(selector, [])

        item.find_elements.side_effect = find_elements
        question = form_inspector.parse_item(MagicMock(), item, "q1")

        self.assertIsNotNone(question)
        self.assertEqual(question.type, QuestionType.CHECKBOXES)
        self.assertEqual(question.options, ["Đáp án 1", "Đáp án 2"])

    def test_section_heading_is_not_a_question(self) -> None:
        heading = MagicMock(text="PHẦN 1. VỀ BẠN")
        heading.get_attribute.return_value = "2"
        item = MagicMock()
        item.find_elements.side_effect = lambda by, selector: (
            [heading] if selector == form_inspector.br.SEL_HEADING else []
        )

        question = form_inspector.parse_item(MagicMock(), item, "q1")

        self.assertIsNone(question)


class DisplayedItemsTest(unittest.TestCase):
    def test_excludes_nested_option_listitems(self) -> None:
        top_item = MagicMock()
        top_item.is_displayed.return_value = True
        top_item.find_elements.return_value = []
        nested_item = MagicMock()
        nested_item.is_displayed.return_value = True
        nested_item.find_elements.return_value = [top_item]
        driver = MagicMock()
        driver.find_elements.return_value = [top_item, nested_item]

        items = form_inspector.br.displayed_items(driver)

        self.assertEqual(items, [top_item])


if __name__ == "__main__":
    unittest.main()
