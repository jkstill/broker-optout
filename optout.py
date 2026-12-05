#!/usr/bin/env python3
"""broker-optout: send and track data broker removal requests.

One dedicated sender address is used for every request. The addresses,
phone numbers and postal addresses to be removed are data in the letter.
"""

import argparse
import json
import sqlite3
import subprocess
import sys
import time
import tomllib
from datetime import date, timedelta
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path
from string import Template

HERE = Path(__file__).resolve().parent
RESPONSE_DAYS = 45
STATUSES = ["sent", "failed", "needs_verification", "webform_todo", "confirmed", "denied",
            "dead_address", "ignored"]
OPEN_STATUSES = ("sent", "needs_verification", "webform_todo")

SCHEMA = """
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    person_id TEXT NOT NULL,
    broker_id TEXT NOT NULL,
    template TEXT,
    channel TEXT NOT NULL,
    ref TEXT UNIQUE,
    sent_at TEXT NOT NULL,
    due_at TEXT,
    status TEXT NOT NULL,
    notes TEXT
)
"""


def load_config(path):
    with open(path, "rb") as f:
        return tomllib.load(f)


def load_brokers(path):
    with open(path) as f:
        return json.load(f)


def open_db(path):
    db = sqlite3.connect(path)
    db.row_factory = sqlite3.Row
    db.execute(SCHEMA)
    return db


def identifiers(person):
    """Text block listing everything the broker should match on. Empty lists are omitted."""
    sections = [
        ("Email addresses", person.get("emails")),
        ("Phone numbers", person.get("phones")),
        ("Postal addresses", person.get("addresses")),
    ]
    blocks = []
    for title, items in sections:
        if items:
            blocks.append(title + ":\n" + "\n".join(f"- {item}" for item in items))
    return "\n\n".join(blocks)


def render(template_text, person, broker, today):
    """Return (subject, body). The first line of a template is 'Subject: ...'."""
    text = Template(template_text).substitute(
        name=person["name"],
        state=person.get("state", ""),
        identifiers=identifiers(person),
        broker_name=broker["name"],
        date=today.strftime("%B %d, %Y"),
    )
    first, _, body = text.partition("\n")
    if not first.startswith("Subject:"):
        raise ValueError("template must start with a 'Subject:' line")
    return first[len("Subject:"):].strip(), body.lstrip("\n")


def reply_address(sender, person_id):
    local, domain = sender.split("@")
    return f"{local}+{person_id}@{domain}"


def build_message(sender, person, broker, subject, body, ref):
    msg = EmailMessage()
    msg["From"] = formataddr((person["name"], sender))
    msg["To"] = broker["email"]
    msg["Reply-To"] = formataddr((person["name"], reply_address(sender, person["id"])))
    msg["Subject"] = f"{subject} [Ref {ref}]"
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[1])
    msg.set_content(body)
    return msg


def send_mail(msg, account, to):
    """Hand the message to msmtp. Returns an error string, or None on success."""
    proc = subprocess.run(
        ["msmtp", "-a", account, "--", to],
        input=msg.as_bytes(),
        capture_output=True,
    )
    if proc.returncode != 0:
        return proc.stderr.decode(errors="replace").strip() or f"msmtp exit {proc.returncode}"
    return None


def recently_requested(db, person_id, broker_id, today, days):
    cutoff = (today - timedelta(days=days)).isoformat()
    row = db.execute(
        "SELECT 1 FROM requests WHERE person_id = ? AND broker_id = ?"
        " AND status != 'failed' AND sent_at >= ?",
        (person_id, broker_id, cutoff),
    ).fetchone()
    return row is not None


def new_request(db, person_id, broker_id, template, channel, today, status, due_at=None):
    """Insert a row and return (rowid, ref). The ref is derived from the rowid."""
    cur = db.execute(
        "INSERT INTO requests (person_id, broker_id, template, channel, sent_at, due_at, status)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (person_id, broker_id, template, channel, today.isoformat(), due_at, status),
    )
    ref = f"{person_id.upper()}-{cur.lastrowid:04d}"
    db.execute("UPDATE requests SET ref = ? WHERE id = ?", (ref, cur.lastrowid))
    db.commit()
    return cur.lastrowid, ref


def cmd_send(args, cfg, brokers, db, mailer=send_mail, today=None, out=sys.stdout):
    today = today or date.today()
    sender = cfg["sender"]["address"]
    account = cfg["sender"].get("msmtp_account", "default")
    template_text = (Path(args.templates) / f"{args.template}.txt").read_text()

    people = [p for p in cfg["person"] if not args.person or p["id"] in args.person]
    # A dead address is a fact about the broker, so it blocks sends for every person.
    dead = {row[0] for row in db.execute(
        "SELECT DISTINCT broker_id FROM requests WHERE status = 'dead_address'")}
    selected = [
        b for b in brokers
        if (not args.broker or b["id"] in args.broker)
        and (not args.category or b["category"] in args.category)
        and b["id"] not in dead
        and not b.get("no_send")
    ]
    for b in brokers:
        if b.get("no_send") and args.broker and b["id"] in args.broker:
            print(f"NO_SEND {b['id']}: no_send is set in brokers.json", file=out)
    if not args.send:
        print("DRY RUN: nothing is sent or recorded. Use --send to send.", file=out)

    done = 0
    for person in people:
        for broker in selected:
            if args.limit is not None and done >= args.limit:
                print(f"Limit of {args.limit} reached.", file=out)
                return done
            if recently_requested(db, person["id"], broker["id"], today, args.resend_days):
                continue
            label = f"{person['id']} -> {broker['id']}"

            if broker.get("channel") == "webform":
                if args.send:
                    _, ref = new_request(db, person["id"], broker["id"], None, "webform",
                                         today, "webform_todo")
                    label = f"{ref} {label}"
                print(f"WEBFORM {label}: {broker.get('opt_out_url', '')}", file=out)
                done += 1
                continue

            subject, body = render(template_text, person, broker, today)
            if not args.send:
                msg = build_message(sender, person, broker, subject, body, "DRYRUN")
                print(f"EMAIL   {label}: {broker['email']}", file=out)
                if args.show:
                    print(msg.as_string(), file=out)
                done += 1
                continue

            if done:
                time.sleep(args.delay)
            due = (today + timedelta(days=RESPONSE_DAYS)).isoformat()
            rowid, ref = new_request(db, person["id"], broker["id"], args.template, "email",
                                     today, "sent", due)
            msg = build_message(sender, person, broker, subject, body, ref)
            error = mailer(msg, account, broker["email"])
            if error:
                db.execute("UPDATE requests SET status = 'failed', notes = ? WHERE id = ?",
                           (error, rowid))
                db.commit()
                print(f"FAILED  {ref} {label}: {error}", file=out)
            else:
                print(f"SENT    {ref} {label}: {broker['email']}", file=out)
            done += 1
    return done


def status_list(text):
    """argparse type for --status: one status, or several separated by commas."""
    names = text.split(",")
    for name in names:
        if name not in STATUSES:
            raise argparse.ArgumentTypeError(
                f"unknown status '{name}' (choose from {', '.join(STATUSES)})")
    return names


def cmd_status(args, brokers, db, today=None, out=sys.stdout):
    today = today or date.today()
    by_id = {b["id"]: b for b in brokers}
    for status, count in db.execute(
            "SELECT status, COUNT(*) FROM requests GROUP BY status ORDER BY status"):
        print(f"{count:6d}  {status}", file=out)

    if args.status:
        wanted = [name for group in args.status for name in group]
        marks = ",".join("?" * len(wanted))
        rows = db.execute(
            f"SELECT * FROM requests WHERE status IN ({marks}) ORDER BY id", wanted).fetchall()
        for row in rows:
            broker = by_id.get(row["broker_id"], {})
            detail = broker.get("opt_out_url", "") if row["status"] == "webform_todo" \
                else f"sent {row['sent_at']}"
            print(f"{row['ref']:10s} {row['status']:18s} {row['person_id']}"
                  f"  {broker.get('name', row['broker_id'])}  {detail}", file=out)
            for line in (row["notes"] or "").splitlines():
                print(f"           {line}", file=out)
        print(f"{len(rows)} listed", file=out)
        return

    marks = ",".join("?" * len(OPEN_STATUSES))
    where = "" if args.all else f"WHERE status IN ({marks})"
    rows = db.execute(
        f"SELECT * FROM requests {where} ORDER BY due_at IS NULL, due_at, id",
        () if args.all else OPEN_STATUSES,
    ).fetchall()
    overdue = 0
    open_count = 0
    for row in rows:
        open_count += row["status"] in OPEN_STATUSES
        is_overdue = row["status"] == "sent" and row["due_at"] < today.isoformat()
        overdue += is_overdue
        if args.overdue and not is_overdue:
            continue
        if not args.overdue and not args.all and row["status"] == "sent" and not is_overdue:
            continue
        broker = by_id.get(row["broker_id"], {})
        if row["status"] == "webform_todo":
            detail = broker.get("opt_out_url", "")
        elif row["status"] in OPEN_STATUSES:
            detail = f"due {row['due_at']}"
        else:
            detail = f"sent {row['sent_at']}"
        flag = " OVERDUE" if is_overdue else ""
        print(f"{row['ref']:10s} {row['status']:18s} {broker.get('name', row['broker_id'])}"
              f"  {detail}{flag}", file=out)
    print(f"{open_count} open, {overdue} overdue", file=out)


def cmd_mark(args, brokers, db, today=None, out=sys.stdout):
    row = db.execute("SELECT * FROM requests WHERE ref = ?", (args.ref,)).fetchone()
    if row is None:
        print(f"No request with ref {args.ref}", file=sys.stderr)
        return 1
    notes = "\n".join(filter(None, [row["notes"], args.note]))
    due_at = row["due_at"]
    if args.status == "sent" and due_at is None:
        # A webform request has no due date until the form is submitted.
        due_at = ((today or date.today()) + timedelta(days=RESPONSE_DAYS)).isoformat()
    db.execute("UPDATE requests SET status = ?, notes = ?, due_at = ? WHERE id = ?",
               (args.status, notes or None, due_at, row["id"]))
    db.commit()
    name = next((b["name"] for b in brokers if b["id"] == row["broker_id"]), row["broker_id"])
    print(f"{args.ref} ({row['person_id']}, {name}) marked {args.status}", file=out)
    return 0


def cmd_due(args, brokers, db, out=sys.stdout):
    row = db.execute("SELECT * FROM requests WHERE ref = ?", (args.ref,)).fetchone()
    if row is None:
        print(f"No request with ref {args.ref}", file=sys.stderr)
        return 1
    db.execute("UPDATE requests SET due_at = ? WHERE id = ?",
               (args.date.isoformat(), row["id"]))
    db.commit()
    name = next((b["name"] for b in brokers if b["id"] == row["broker_id"]), row["broker_id"])
    print(f"{args.ref} ({row['person_id']}, {name}) due {args.date.isoformat()}", file=out)
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", default=HERE / "config.toml")
    parser.add_argument("--brokers", default=HERE / "brokers.json")
    parser.add_argument("--db", default=HERE / "history.db")
    parser.add_argument("--templates", default=HERE / "templates")
    sub = parser.add_subparsers(dest="command", required=True)

    send = sub.add_parser("send", help="send requests (dry run unless --send)")
    send.add_argument("--send", action="store_true", help="actually send and record")
    send.add_argument("--show", action="store_true", help="in a dry run, print full messages")
    send.add_argument("--template", default="oregon")
    send.add_argument("--person", action="append", help="person id (repeatable)")
    send.add_argument("--broker", action="append", help="broker id (repeatable)")
    send.add_argument("--category", action="append", help="broker category (repeatable)")
    send.add_argument("--limit", type=int, help="stop after this many requests")
    send.add_argument("--resend-days", type=int, default=90,
                      help="skip brokers contacted within this many days (default 90)")
    send.add_argument("--delay", type=float, default=2.0,
                      help="seconds between emails (default 2)")

    status = sub.add_parser("status", help="show items needing attention")
    status.add_argument("--all", action="store_true", help="list every request, whatever its status")
    status.add_argument("--overdue", action="store_true", help="only overdue requests")
    status.add_argument("--status", action="append", type=status_list, metavar="STATUS",
                        help="list requests in this status, with notes (repeatable, or"
                             " comma-separated): " + ", ".join(STATUSES))

    mark = sub.add_parser("mark", help="record the outcome of a request")
    mark.add_argument("ref")
    mark.add_argument("status", choices=STATUSES)
    mark.add_argument("note", nargs="?")

    due = sub.add_parser("due", help="set the due date of a request",
                         description="Set the date after which status reports a sent"
                                     " request as overdue.")
    due.add_argument("ref", help="request reference, for example AA-0007")
    due.add_argument("date", type=date.fromisoformat, metavar="YYYY-MM-DD",
                     help="the new due date")

    args = parser.parse_args(argv)
    db = open_db(args.db)
    brokers = load_brokers(args.brokers)
    if args.command == "mark":
        return cmd_mark(args, brokers, db)
    if args.command == "due":
        return cmd_due(args, brokers, db)
    if args.command == "status":
        cmd_status(args, brokers, db)
    else:
        cmd_send(args, load_config(args.config), brokers, db)
    return 0


if __name__ == "__main__":
    sys.exit(main())
