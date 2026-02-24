import unittest

from matching import MatchEngine, is_dummy_contact, normalize_existing_contact
from models import ContactRecord
from utils import build_display_name, normalize_account_number, normalize_phone_match, normalize_text


class TestNormalization(unittest.TestCase):
    def test_normalize_text(self):
        self.assertEqual(normalize_text("  John   Doe "), "john doe")
        self.assertEqual(normalize_text("TEST@EXAMPLE.COM"), "test@example.com")

    def test_normalize_account(self):
        self.assertEqual(normalize_account_number("  ABC-123  "), "abc-123")

    def test_normalize_phone_match(self):
        self.assertEqual(normalize_phone_match("+1 (555) 123-4567"), "5551234567")
        self.assertEqual(normalize_phone_match("555-1234"), "5551234")


class TestDisplayName(unittest.TestCase):
    def test_build_display_name_with_nickname(self):
        self.assertEqual(build_display_name("John", "Smith", "Johnny"), 'John "Johnny" Smith')

    def test_build_display_name_without_nickname(self):
        self.assertEqual(build_display_name("John", "Smith", ""), "John Smith")

    def test_build_display_name_missing_last(self):
        self.assertEqual(build_display_name("John", "", "Johnny"), 'John "Johnny"')


class TestDummyFilter(unittest.TestCase):
    def test_dummy_match(self):
        c = ContactRecord(source_row=2, display_name="John Doe", first_name="John", last_name="Doe", nickname="duplicate")
        self.assertTrue(is_dummy_contact(c, ["test", "duplicate"]))

    def test_dummy_no_match(self):
        c = ContactRecord(source_row=2, display_name="John Doe", first_name="John", last_name="Doe")
        self.assertFalse(is_dummy_contact(c, ["test", "duplicate"]))


class TestMatchingAccountNumber(unittest.TestCase):
    def _incoming(self, acct: str, name: str = "", email: str = "", phone: str = "") -> ContactRecord:
        c = ContactRecord(source_row=2, display_name=name or "X", email=email, main_phone=phone, account_number=acct)
        c.norm_display_name = normalize_text(c.display_name)
        c.norm_email = normalize_text(c.email)
        c.norm_main_phone = normalize_phone_match(c.main_phone)
        c.norm_account_number = normalize_account_number(c.account_number)
        return c

    def test_update_by_account_number_only(self):
        existing = normalize_existing_contact(
            {"contact_id": "abc", "display_name": "John Old", "email": "old@example.com", "account_number": "A1"}
        )
        engine = MatchEngine([existing])
        inc = self._incoming("A1", name="New Name", email="new@example.com")
        d = engine.decide(inc, [], set())
        self.assertEqual(d.action, "update")
        self.assertEqual(d.reason, "match_account_number")
        self.assertEqual(d.existing.contact_id, "abc")

    def test_create_when_no_account_match_and_no_related(self):
        existing = normalize_existing_contact({"contact_id": "x1", "display_name": "A", "email": "a@x.com", "account_number": "A1"})
        engine = MatchEngine([existing])
        inc = self._incoming("B2", name="B", email="b@x.com")
        d = engine.decide(inc, [], set())
        self.assertEqual(d.action, "create")
        self.assertEqual(d.reason, "no_account_match")

    def test_missing_account_number_is_skip(self):
        engine = MatchEngine([])
        inc = self._incoming("", name="John")
        d = engine.decide(inc, [], set())
        self.assertEqual(d.action, "skip")
        self.assertIn("missing_account_number", d.reason)

    def test_duplicate_account_in_excel_is_conflict(self):
        engine = MatchEngine([])
        inc = self._incoming("A1", name="John")
        d = engine.decide(inc, [], {"a1"})
        self.assertEqual(d.action, "conflict")
        self.assertEqual(d.reason, "duplicate_account_number_in_excel")

    def test_duplicate_account_in_zoom_is_conflict(self):
        existing1 = normalize_existing_contact({"contact_id": "1", "display_name": "A", "account_number": "A1"})
        existing2 = normalize_existing_contact({"contact_id": "2", "display_name": "B", "account_number": "A1"})
        engine = MatchEngine([existing1, existing2])
        inc = self._incoming("A1", name="John")
        d = engine.decide(inc, [], set())
        self.assertEqual(d.action, "conflict")
        self.assertEqual(d.reason, "duplicate_account_number_in_zoom")
        self.assertEqual(len(d.candidates), 2)

    def test_soft_conflict_when_name_matches_but_account_differs(self):
        existing = normalize_existing_contact(
            {"contact_id": "z1", "display_name": "John Smith", "email": "john@example.com", "account_number": "OLD123"}
        )
        engine = MatchEngine([existing])
        inc = self._incoming("NEW123", name="John Smith", email="john@example.com")
        d = engine.decide(inc, [], set())
        self.assertEqual(d.action, "conflict")
        self.assertTrue(d.reason.startswith("soft_conflict"))
        self.assertEqual(len(d.candidates), 1)


if __name__ == "__main__":
    unittest.main()
