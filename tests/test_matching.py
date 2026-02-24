import unittest

from matching import MatchEngine, normalize_existing_contact, is_dummy_contact
from models import ContactRecord
from utils import normalize_phone, normalize_text


class TestNormalization(unittest.TestCase):
    def test_normalize_text(self):
        self.assertEqual(normalize_text("  John   Doe "), "john doe")
        self.assertEqual(normalize_text("TEST@EXAMPLE.COM"), "test@example.com")

    def test_normalize_phone(self):
        self.assertEqual(normalize_phone("+1 (555) 123-4567"), "15551234567")
        self.assertEqual(normalize_phone("555-1234"), "5551234")


class TestDummyFilter(unittest.TestCase):
    def test_dummy_match(self):
        c = ContactRecord(source_row=2, display_name="Test Patient", first_name="Test", last_name="Patient")
        self.assertTrue(is_dummy_contact(c, ["test", "duplicate"]))

    def test_dummy_no_match(self):
        c = ContactRecord(source_row=2, display_name="John Doe", first_name="John", last_name="Doe")
        self.assertFalse(is_dummy_contact(c, ["test", "duplicate"]))


class TestMatching(unittest.TestCase):
    def _incoming(self, display_name: str, email: str, phone: str) -> ContactRecord:
        c = ContactRecord(source_row=2, display_name=display_name, email=email, main_phone=phone)
        c.norm_display_name = normalize_text(display_name)
        c.norm_email = normalize_text(email)
        c.norm_main_phone = normalize_phone(phone)
        return c

    def test_match_by_display_name(self):
        existing = normalize_existing_contact(
            {
                "contact_id": "abc",
                "display_name": "John Doe",
                "email": "old@example.com",
                "phone_numbers": ["1112223333"],
            }
        )
        engine = MatchEngine([existing])
        inc = self._incoming("John Doe", "new@example.com", "9998887777")
        d = engine.decide(inc, [])
        self.assertEqual(d.action, "update")
        self.assertEqual(d.reason, "match_display_name")
        self.assertEqual(d.existing.contact_id, "abc")

    def test_match_by_email(self):
        existing = normalize_existing_contact(
            {
                "contact_id": "def",
                "display_name": "Jane Smith",
                "email": "jane@example.com",
                "phone_numbers": ["1112223333"],
            }
        )
        engine = MatchEngine([existing])
        inc = self._incoming("Different Name", "jane@example.com", "0000000000")
        d = engine.decide(inc, [])
        self.assertEqual(d.action, "update")
        self.assertEqual(d.reason, "match_email")

    def test_create_no_match(self):
        existing = normalize_existing_contact({"contact_id": "x1", "display_name": "A", "email": "a@x.com"})
        engine = MatchEngine([existing])
        inc = self._incoming("B", "b@x.com", "123")
        d = engine.decide(inc, [])
        self.assertEqual(d.action, "create")
        self.assertEqual(d.reason, "no_match")


if __name__ == "__main__":
    unittest.main()
