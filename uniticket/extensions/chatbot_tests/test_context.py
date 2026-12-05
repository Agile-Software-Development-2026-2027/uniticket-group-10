from unittest.mock import Mock, patch
from types import SimpleNamespace
from django.test import SimpleTestCase
from extensions.assistant.context import _get_identifier, get_user_context


class UserContextTest(SimpleTestCase):

    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_employee_identifier(self):
        user = Mock()
        user.employee_id = "12345"

        identifier, is_employee = _get_identifier(user)

        self.assertEqual(identifier, 12345)
        self.assertTrue(is_employee)

    @patch("extensions.assistant.context.USER_ATTRIBUTE_NAME", "user_id")
    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_regular_user_identifier(self):
        user = Mock()
        user.employee_id = None
        user.user_id = "67890"

        identifier, is_employee = _get_identifier(user)

        self.assertEqual(identifier, 67890)
        self.assertFalse(is_employee)

    @patch("extensions.assistant.context.USER_ATTRIBUTE_NAME", "user_id")
    @patch("extensions.assistant.context.EMPLOYEE_ATTRIBUTE_NAME", "employee_id")
    def test_missing_identifier(self):
        user = Mock()
        user.employee_id = None
        user.user_id = None

        with self.assertRaises(Exception):
            _get_identifier(user)

    def test_get_user_context_without_authenticated_user(self):
        request = Mock()
        request.user = None

        result = get_user_context(request)

        self.assertEqual(result, {})

    @patch("extensions.assistant.context._get_identifier", return_value=(12345, True))
    def test_context_contains_decoded_taxpayer_data(self, identifier):
        request = SimpleNamespace(user=SimpleNamespace(
            first_name="Fabio", last_name="Caccamo", email="fabio@example.com",
            taxpayer_id="CCCFBA85D03L219P",
        ))
        result = get_user_context(request)
        self.assertNotIn("taxpayer_id", result)
        self.assertEqual(result["taxpayer_data"]["taxpayer_id"], "CCCFBA85D03L219P")
        self.assertEqual(result["taxpayer_data"]["country"], "Italia")

    @patch("extensions.assistant.context._get_identifier", return_value=(12345, True))
    def test_invalid_taxpayer_id_preserves_other_user_data(self, identifier):
        for code in (None, "", "invalid"):
            with self.subTest(code=code):
                request = SimpleNamespace(user=SimpleNamespace(
                    first_name="Fabio", last_name="Caccamo", email="fabio@example.com",
                    taxpayer_id=code,
                ))
                result = get_user_context(request)
                self.assertEqual(result["first_name"], "Fabio")
                self.assertIsNone(result["taxpayer_data"])
