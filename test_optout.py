#!/usr/bin/env python3
import io
import tempfile
import unittest
from argparse import Namespace
from datetime import date
from pathlib import Path

import optout

HERE = Path(__file__).resolve().parent
TODAY = date(2026, 12, 1)

CFG = {
    "sender": {"address": "task@gmail.com", "msmtp_account": "acct"},
    "person": [
        {"id": "aa", "name": "Ann Alpha", "state": "Oregon",
         "emails": ["a1@example.com", "a2@example.com"], "phones": [],
         "addresses": ["1 Main St"]},
        {"id": "bb", "name": "Bob Beta", "state": "Oregon", "emails": ["b@example.com"]},
    ],
}
BROKERS = [
    {"id": "mail-co", "name": "Mail Co", "email": "privacy@mail.example",
     "category": "marketing", "channel": "email"},
    {"id": "form-co", "name": "Form Co", "email": "privacy@form.example",
     "category": "people-search", "channel": "webform",
     "opt_out_url": "https://form.example/optout"},
]


def send_args(**overrides):
    args = dict(send=True, show=False, template="oregon", person=None, broker=None,
                category=None, limit=None, resend_days=90, delay=0,
                templates=HERE / "templates")
    args.update(overrides)
    return Namespace(**args)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db = optout.open_db(Path(self.tmp.name) / "h.db")
        self.addCleanup(self.db.close)
        self.sent = []
        self.fail_send = False

    def mailer(self, msg, account, to):
        self.sent.append((msg, account, to))
        return "boom" if self.fail_send else None

    def send(self, today=TODAY, **overrides):
        out = io.StringIO()
        optout.cmd_send(send_args(**overrides), CFG, BROKERS, self.db,
                        mailer=self.mailer, today=today, out=out)
        return out.getvalue()

    def rows(self):
        return self.db.execute("SELECT * FROM requests ORDER BY id").fetchall()


class RenderTest(unittest.TestCase):
    def test_every_template_renders(self):
        for path in (HERE / "templates").glob("*.txt"):
            subject, body = optout.render(path.read_text(), CFG["person"][0], BROKERS[0], TODAY)
            self.assertTrue(subject)
            self.assertIn("Ann Alpha", body)
            self.assertIn("Mail Co", body)
            self.assertIn("- a1@example.com\n- a2@example.com", body)
            self.assertNotIn("$", body)

    def test_empty_identifier_lists_are_omitted(self):
        text = optout.identifiers(CFG["person"][0])
        self.assertNotIn("Phone", text)
        self.assertIn("Postal addresses:\n- 1 Main St", text)

    def test_template_without_subject_is_rejected(self):
        with self.assertRaises(ValueError):
            optout.render("Hello $name", CFG["person"][0], BROKERS[0], TODAY)

    def test_message_headers(self):
        msg = optout.build_message("task@gmail.com", CFG["person"][0], BROKERS[0],
                                   "Subj", "Body", "AA-0001")
        self.assertEqual(msg["From"], "Ann Alpha <task@gmail.com>")
        self.assertEqual(msg["Reply-To"], "Ann Alpha <task+aa@gmail.com>")
        self.assertEqual(msg["To"], "privacy@mail.example")
        self.assertEqual(msg["Subject"], "Subj [Ref AA-0001]")
        self.assertTrue(msg["Date"] and msg["Message-ID"])


class SendTest(Base):
    def test_dry_run_sends_and_records_nothing(self):
        out = self.send(send=False)
        self.assertIn("DRY RUN", out)
        self.assertIn("EMAIL   aa -> mail-co", out)
        self.assertEqual(self.sent, [])
        self.assertEqual(self.rows(), [])

    def test_send_records_email_and_webform_per_person(self):
        self.send()
        self.assertEqual([to for _, _, to in self.sent], ["privacy@mail.example"] * 2)
        self.assertEqual(self.sent[0][1], "acct")
        rows = self.rows()
        self.assertEqual([(r["person_id"], r["broker_id"], r["status"]) for r in rows], [
            ("aa", "mail-co", "sent"), ("aa", "form-co", "webform_todo"),
            ("bb", "mail-co", "sent"), ("bb", "form-co", "webform_todo")])
        self.assertEqual(rows[0]["ref"], "AA-0001")
        self.assertEqual(rows[0]["due_at"], "2027-01-15")
        self.assertIn("[Ref AA-0001]", self.sent[0][0]["Subject"])

    def test_resend_window(self):
        self.send()
        self.send()
        self.assertEqual(len(self.rows()), 4)
        self.send(today=date(2027, 4, 1))
        self.assertEqual(len(self.rows()), 8)

    def test_failed_send_is_recorded_and_retried(self):
        self.fail_send = True
        out = self.send(person=["aa"], broker=["mail-co"])
        self.assertIn("FAILED", out)
        self.assertEqual(self.rows()[0]["status"], "failed")
        self.assertEqual(self.rows()[0]["notes"], "boom")
        self.fail_send = False
        self.send(person=["aa"], broker=["mail-co"])
        self.assertEqual([r["status"] for r in self.rows()], ["failed", "sent"])

    def test_dead_address_blocks_broker_for_everyone(self):
        self.send(person=["aa"], broker=["mail-co"])
        optout.cmd_mark(Namespace(ref="AA-0001", status="dead_address", note="bounced"),
                        BROKERS, self.db, out=io.StringIO())
        later = date(2028, 1, 1)
        out = self.send(today=later, broker=["mail-co"])
        self.assertNotIn("mail-co", out)
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(len(self.rows()), 1)
        optout.cmd_mark(Namespace(ref="AA-0001", status="failed", note="address fixed"),
                        BROKERS, self.db, out=io.StringIO())
        self.send(today=later, broker=["mail-co"])
        self.assertEqual(len(self.sent), 3)

    def test_no_send_broker_is_never_sent(self):
        brokers = BROKERS + [{"id": "bureau", "name": "Bureau", "email": "p@bureau.example",
                              "category": "marketing", "channel": "email", "no_send": True}]
        out = io.StringIO()
        optout.cmd_send(send_args(), CFG, brokers, self.db, mailer=self.mailer,
                        today=TODAY, out=out)
        self.assertNotIn("bureau", out.getvalue())
        self.assertNotIn("bureau", [r["broker_id"] for r in self.rows()])
        out = io.StringIO()
        optout.cmd_send(send_args(broker=["bureau"]), CFG, brokers, self.db,
                        mailer=self.mailer, today=TODAY, out=out)
        self.assertEqual(out.getvalue(), "NO_SEND bureau: no_send is set in brokers.json\n")
        self.assertEqual(len(self.sent), 2)

    def test_filters_and_limit(self):
        self.send(person=["bb"], category=["marketing"])
        self.assertEqual([(r["person_id"], r["broker_id"]) for r in self.rows()],
                         [("bb", "mail-co")])
        out = self.send(limit=1)
        self.assertIn("Limit of 1 reached", out)
        self.assertEqual(len(self.rows()), 2)


class StatusMarkTest(Base):
    def status(self, today, **flags):
        out = io.StringIO()
        args = Namespace(all=False, overdue=False, status=None)
        vars(args).update(flags)
        optout.cmd_status(args, BROKERS, self.db, today=today, out=out)
        return out.getvalue()

    def test_status_hides_pending_and_flags_overdue(self):
        self.send(person=["aa"])
        early = self.status(TODAY)
        self.assertNotIn("AA-0001", early)
        self.assertIn("https://form.example/optout", early)
        self.assertIn("2 open, 0 overdue", early)
        self.assertIn("AA-0001", self.status(TODAY, all=True))
        late = self.status(date(2027, 2, 1), overdue=True)
        self.assertIn("AA-0001", late)
        self.assertIn("OVERDUE", late)
        self.assertNotIn("form.example", late)

    def test_status_all_includes_closed_requests(self):
        self.send(person=["aa"])
        optout.cmd_mark(Namespace(ref="AA-0001", status="confirmed", note=None),
                        BROKERS, self.db, out=io.StringIO())
        self.assertNotIn("AA-0001", self.status(TODAY))
        text = self.status(TODAY, all=True)
        self.assertRegex(text, r"AA-0001\s+confirmed")
        self.assertIn("1 open, 0 overdue", text)

    def test_status_lists_named_statuses_with_notes(self):
        self.send(person=["aa"])
        optout.cmd_mark(Namespace(ref="AA-0001", status="failed", note="bad address"),
                        BROKERS, self.db, out=io.StringIO())
        optout.cmd_mark(Namespace(ref="AA-0001", status="failed", note="second note"),
                        BROKERS, self.db, out=io.StringIO())
        text = self.status(TODAY, status=[["failed"]])
        self.assertIn("AA-0001", text)
        self.assertIn("Mail Co", text)
        self.assertIn("           bad address\n           second note\n", text)
        self.assertNotIn("AA-0002", text)
        self.assertIn("1 listed", text)
        both = self.status(TODAY, status=[["failed"], ["webform_todo"]])
        self.assertIn("AA-0002", both)
        self.assertIn("2 listed", both)

    def test_status_option_accepts_commas_and_rejects_unknown(self):
        self.assertEqual(optout.status_list("failed,confirmed"), ["failed", "confirmed"])
        with self.assertRaises(optout.argparse.ArgumentTypeError):
            optout.status_list("failed,bogus")

    def test_mark(self):
        self.send(person=["aa"], broker=["mail-co"])
        out = io.StringIO()
        rc = optout.cmd_mark(Namespace(ref="AA-0001", status="confirmed", note="done"),
                             BROKERS, self.db, out=out)
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "AA-0001 (aa, Mail Co) marked confirmed\n")
        row = self.rows()[0]
        self.assertEqual((row["status"], row["notes"]), ("confirmed", "done"))
        self.assertEqual(optout.cmd_mark(
            Namespace(ref="ZZ-9999", status="denied", note=None), BROKERS, self.db), 1)

    def test_ignored_request_is_closed(self):
        self.send(person=["aa"], broker=["mail-co"])
        optout.cmd_mark(Namespace(ref="AA-0001", status="ignored", note="credit bureau"),
                        BROKERS, self.db, out=io.StringIO())
        out = io.StringIO()
        optout.cmd_status(Namespace(all=True, overdue=False, status=None), BROKERS, self.db,
                          today=date(2028, 1, 1), out=out)
        self.assertIn("0 open, 0 overdue", out.getvalue())
        out = io.StringIO()
        optout.cmd_status(Namespace(status=[optout.status_list("ignored")]), BROKERS, self.db,
                          out=out)
        self.assertIn("AA-0001", out.getvalue())

    def test_mark_webform_sent_sets_due_date(self):
        self.send(person=["aa"], broker=["form-co"])
        optout.cmd_mark(Namespace(ref="AA-0001", status="sent", note="form submitted"),
                        BROKERS, self.db, today=TODAY, out=io.StringIO())
        self.assertEqual(self.rows()[0]["due_at"], "2027-01-15")
        out = io.StringIO()
        optout.cmd_status(Namespace(all=True, overdue=False, status=None), BROKERS, self.db,
                          today=TODAY, out=out)
        self.assertIn("AA-0001", out.getvalue())
        self.assertIn("due 2027-01-15", out.getvalue())

    def test_due_sets_date(self):
        self.send(person=["aa"], broker=["mail-co"])
        out = io.StringIO()
        rc = optout.cmd_due(Namespace(ref="AA-0001", date=date(2026, 12, 16)),
                            BROKERS, self.db, out=out)
        self.assertEqual(rc, 0)
        self.assertEqual(out.getvalue(), "AA-0001 (aa, Mail Co) due 2026-12-16\n")
        self.assertEqual(self.rows()[0]["due_at"], "2026-12-16")
        self.assertEqual(optout.cmd_due(
            Namespace(ref="ZZ-9999", date=date(2026, 12, 16)), BROKERS, self.db), 1)

    def test_due_rejects_a_bad_date(self):
        with self.assertRaises(SystemExit):
            optout.main(["due", "AA-0001", "12/16/2026"])


if __name__ == "__main__":
    unittest.main()
