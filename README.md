# broker-optout

Send data broker removal requests by email for one or more people, and track what happened to each one.

It is a single Python script with no dependencies outside the standard library. Mail is handed to `msmtp`, history is kept in a local SQLite file, and replies are read by a human.

## How it works

- One dedicated mail account sends every request and receives every reply. It should not be one of the addresses you want removed.
- Each person's email addresses, phone numbers and postal addresses are listed in the letter as identifiers, so one request per person per broker covers all of them.
- Every request gets a reference such as `AA-0001`, which is added to the subject line as `[Ref AA-0001]`.
- Replies are routed per person with plus-addressing: the Reply-To is `local+<person id>@domain`.
- Brokers that only accept a web form are not emailed. They are listed with their opt-out URL so you can do them by hand.
- Nothing reads the inbox. You read each reply and record the outcome with the `mark` command.

## Requirements

- Python 3.11 or later (developed on 3.12).
- [msmtp](https://marlam.de/msmtp/), installed and configured with an account for the sender address.
- A mail account that supports plus-addressing, such as Gmail.

## Setup

```bash
git clone https://github.com/jkstill/broker-optout.git
cd broker-optout
cp config.example.toml config.toml
```

Edit `config.toml`:

```toml
[sender]
address = "removal.task@gmail.com"   # the dedicated account
msmtp_account = "dataprivacy"        # account name in your msmtp configuration

[[person]]
id = "aa"                            # short, used in references and the reply address
name = "Full Legal Name"
state = "Oregon"
emails = ["old@example.com", "current@example.com"]
phones = ["503-555-0100"]
addresses = ["123 Main St, Portland, OR 97201"]
```

`address` must be the real mail address, the same as the `from` line of that msmtp account. The script does not look it up from the msmtp configuration, and it builds the Reply-To from `address`, so a wrong value sends broker replies to the wrong mailbox.

Add one `[[person]]` block per person. `config.toml` and `history.db` hold personal data: do not commit them.

Check that msmtp works on its own before sending anything:

```bash
printf 'Subject: test\n\ntest\n' | msmtp -a dataprivacy you@example.com
```

## Usage

```
python3 optout.py [--config FILE] [--brokers FILE] [--db FILE] [--templates DIR] COMMAND
```

| Command | Purpose |
|---|---|
| `send` | Send requests. This is a dry run unless `--send` is given. |
| `status` | Show web forms to do, requests needing verification, and overdue requests. With `--status`, list requests in any status, with their notes. |
| `mark` | Record the outcome of a request. |
| `due` | Set the due date of a request. |

### send

| Option | Meaning |
|---|---|
| `--send` | Actually send and record. Without it, nothing is sent or written. |
| `--show` | In a dry run, print the full message. |
| `--person ID` | Limit to this person. Repeatable. |
| `--broker ID` | Limit to this broker. Repeatable. |
| `--category NAME` | Limit to `people-search`, `background-check` or `marketing`. Repeatable. |
| `--template NAME` | Template in `templates/`, without `.txt`. Default `oregon`. |
| `--limit N` | Stop after N requests. |
| `--delay S` | Seconds between emails. Default 2. |
| `--resend-days N` | Skip brokers contacted within N days. Default 90. |

### status

| Option | Meaning |
|---|---|
| `--all` | List every request, including those not yet due and those already closed (`confirmed`, `denied`, `failed` and so on). |
| `--overdue` | List only overdue requests. |
| `--status STATUS` | List requests in this status, with their notes. Repeatable, or give several separated by commas. |

A request is overdue when it is still `sent` after its due date, which is 45 days after sending unless changed with `due`.

Without `--status`, only open requests are listed. `--status` accepts any of the statuses listed under `mark` below.

### mark

```
python3 optout.py mark REF STATUS [NOTE]
```

A note is appended to any earlier notes on that request. `mark` prints the person and broker that the reference belongs to, so a mistyped reference is easy to spot:

```console
$ python3 optout.py mark AA-0007 confirmed "deleted, confirmed by email"
AA-0007 (aa, Acxiom) marked confirmed
```

### due

```
python3 optout.py due REF YYYY-MM-DD
```

Sets the date after which `status` reports a `sent` request as overdue. `send` sets it to 45 days after an email goes out, and so does `mark` when a web form request is marked `sent`. Use `due` when a broker states a different reply time:

```console
$ python3 optout.py due AA-0021 2026-12-16
AA-0021 (aa, LexisNexis Risk Solutions) due 2026-12-16
```

### Statuses

| Status | Meaning | Effect on later `send` runs |
|---|---|---|
| `sent` | Emailed, waiting for a reply. Set by `send`. | Broker skipped for this person for `--resend-days` (default 90). |
| `webform_todo` | A web form to fill in by hand. Set by `send`. | Same as `sent`. |
| `needs_verification` | The broker asked for something more. | Same as `sent`. |
| `confirmed` | The broker confirmed the removal. | Same as `sent`. |
| `denied` | The broker declined, or found no records. | Same as `sent`. |
| `failed` | The request did not get through. Set by `send` when msmtp reports an error, or by you. | Sent again on the next run, under a new reference. |
| `dead_address` | The broker's address does not work at all. | Broker skipped for every person, with no time limit. |
| `ignored` | You decided not to pursue this request. It is no longer listed as open or overdue. | Same as `sent`. To stop later sends for good, set `no_send` on the broker. |

`dead_address` is the only status that applies to the whole broker instead of one person's request. One mark is enough, and it holds until you change that request to another status.

## Examples

See what would be sent, without sending:

```console
$ python3 optout.py send --person aa --broker acxiom --broker spokeo
DRY RUN: nothing is sent or recorded. Use --send to send.
WEBFORM aa -> spokeo: https://www.spokeo.com/optout
EMAIL   aa -> acxiom: consumeradvo@acxiom.com
```

Read one complete letter before sending anything:

```bash
python3 optout.py send --person aa --broker acxiom --show
```

Send to the people-search and background-check brokers first. These are the ones that publish personal details:

```bash
python3 optout.py send --send --category people-search --category background-check
```

Send to one broker for one person, using the generic template:

```bash
python3 optout.py send --send --person bb --broker acxiom --template generic
```

See what needs attention:

```bash
python3 optout.py status             # web forms, verification requests, overdue
python3 optout.py status --all       # every request, open or closed
python3 optout.py status --overdue   # only overdue
```

List requests by status, with their notes:

```console
$ python3 optout.py status --status failed,confirmed
     1  confirmed
     1  failed
     2  sent
AA-0001    confirmed          aa  Spokeo  sent 2026-11-30
           web form submitted, confirmed by email
AA-0004    failed             aa  PublicRecords360  sent 2026-12-01
           wrong address, broker gave a new one
2 listed
```

Record what a broker said:

```bash
python3 optout.py mark AA-0007 needs_verification "wants a reply from the listed address"
python3 optout.py mark AA-0007 confirmed "deleted, confirmed by email"
python3 optout.py mark BB-0012 denied "says no records found"
python3 optout.py mark AA-0001 confirmed "web form submitted"
python3 optout.py mark AA-0022 dead_address "domain no longer exists"
```

Record a submitted web form that is waiting for a reply, and when to expect it:

```bash
python3 optout.py mark AA-0021 sent "form submitted, reply by mail in 10 days"
python3 optout.py due AA-0021 2026-12-16
```

## Handling replies

Nothing reads the inbox, so each reply is handled by hand. These are the common cases.

**The broker confirms, declines, or asks for more.** Take the reference from the subject line and record it:

```bash
python3 optout.py mark AA-0007 confirmed "deleted, confirmed by email"
```

**The broker says to use a different address.** Correct the `email` value for that broker in `brokers.json`, mark the old request `failed`, and send again. The resend gets a new reference.

```bash
python3 optout.py mark AA-0019 failed "wrong address, told to use custserv@example.com"
python3 optout.py send --send --person aa --broker publicrecords360
```

If the same request went out for other people, mark each of theirs `failed` as well. Running `send --send` without `--person` then resends to all of them.

**The address bounces and there is no replacement.** Mark one request `dead_address`. No further mail goes to that broker for anyone:

```bash
python3 optout.py mark AA-0022 dead_address "domain no longer exists"
```

If a working address turns up later, correct it in `brokers.json` and mark that request `failed` to send again.

**You marked the wrong request.** Check the person and broker that `mark` printed. Run `mark` again on the same reference to set it back, then mark the right one. Notes are appended, never replaced, so add a note saying what happened.

**You need to find a request again.** List by status, with notes:

```bash
python3 optout.py status --status failed
python3 optout.py status --status confirmed,denied
python3 optout.py status --status dead_address
```

## Throttling and daily runs

The broker list has about 760 entries, about 740 of which are emailed. That is about 740 emails per person. Gmail allows about 500 messages in a rolling 24 hours, and a new account that sends hundreds of similar messages can be suspended well below that figure.

Use `--limit` and `--delay`, and run the same command every day:

```bash
python3 optout.py send --send --limit 100 --delay 30
```

Each run skips every person and broker pair already contacted in the last 90 days, so the next run continues where the last one stopped. When a run prints no `SENT` lines, the job is finished.

To run it from cron and keep a log in `logs/`, create the directory once with `mkdir -p logs`, then add:

```
0 9 * * * cd /path/to/broker-optout && python3 optout.py send --send --limit 100 --delay 30 >> logs/send.log 2>&1
```

Things to know:

- People are processed in the order they appear in `config.toml`, and the first person is finished before the second starts. To split a day between two people, run each separately: `--person aa --limit 50` and `--person bb --limit 50`.
- `--limit` counts web form entries as well as emails.
- A failed send is recorded as `failed` and tried again on the next run under a new reference. A run does not stop when sends start failing.

## Templates

Templates are plain text files in `templates/`. The first line must be `Subject: ...`, and the rest is the body.

| Variable | Value |
|---|---|
| `$name` | The person's name |
| `$state` | The person's state |
| `$identifiers` | The lists of email addresses, phone numbers and postal addresses |
| `$broker_name` | The broker's name |
| `$date` | Today's date |

Two templates are included:

- `oregon.txt`: cites the Oregon Consumer Privacy Act. This is the default.
- `generic.txt`: cites no specific law.

To add one, copy a file to `templates/yourstate.txt`, edit it, and pass `--template yourstate`.

## Broker list

`brokers.json` has about 760 entries. Nearly all are in the `marketing` category, and the rest are `people-search` or `background-check`. It was converted from `data/brokers.yaml` in [Eraser](https://github.com/digisamroc/eraser) (MIT license). That list is derived from the California data broker registry and dates from January 2026.

Each entry has a `channel` of `email` or `webform`. The 22 `webform` entries were assigned by rule (a people-search or background-check broker that has an opt-out URL) and were not checked one by one.

An entry may also have `"no_send": true`. `send` never sends to such a broker, even when it is named with `--broker`, and prints a `NO_SEND` line in that case. The entry stays in the list for reference. It is set on the credit bureau entries (`experian-marketing`, `equifax-marketing`, `transunion-marketing` and `experian-data`) and on three subsidiaries that use the bureaus' opt-out forms (`hd-information`, `neustar` and `tapad`). Remove the field to send to that broker again.

## Files

| File | Purpose |
|---|---|
| `optout.py` | The whole tool |
| `test_optout.py` | Tests |
| `templates/*.txt` | Letter templates |
| `brokers.json` | Broker list |
| `config.example.toml` | Example configuration |
| `config.toml` | Your configuration (do not commit) |
| `history.db` | Request history, created on first run (do not commit) |
| `logs/` | Log files from scheduled runs |

`history.db` has one table, `requests`, with one row per person per broker per request. It records the reference, dates, status and notes. It does not store the text of the letter. To look at it directly:

```bash
sqlite3 history.db "select ref, broker_id, sent_at, status from requests order by id"
```

## Tests

```bash
python3 -m unittest -q
```

## Limitations

- No web form automation, CAPTCHA handling or inbox parsing.
- Date of birth is not collected or sent.
- The legal text in `templates/oregon.txt` has not been checked against the current statute. This tool is not legal advice.
- Broker addresses change. Expect some bounces.

## License

MIT. See [LICENSE](LICENSE).
