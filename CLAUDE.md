# broker-optout

Sends and tracks data broker removal requests for more than one person. Written from scratch in Python (stdlib only, Python 3.12) after rejecting the Go tool in `../eraser`, which hardcoded templates, supported one person, and could not use local mail.

## Decisions made by the owner

- One dedicated Gmail account sends every request and receives every reply. The sender address is never one of the addresses being removed.
- Each person's emails, phones and postal addresses are listed in the letter as identifiers. One request per person per broker.
- Replies are routed with Gmail plus-addressing: Reply-To is `local+<person id>@gmail.com`, and each subject carries `[Ref XX-NNNN]`.
- Mail goes out by piping to `msmtp` (already configured on this host). No SMTP code or credentials in this tool.
- Both people are Oregon residents, so `templates/oregon.txt` is the default template.
- Date of birth is deliberately not collected or sent.
- No web UI, browser automation, CAPTCHA handling or inbox parsing. Replies are read by hand and recorded with `mark`.

## Layout

- `optout.py`: the whole tool. Commands: `send` (dry run unless `--send`), `status`, `mark`, `due`.
- `templates/*.txt`: first line is `Subject: ...`. Variables: `$name`, `$state`, `$identifiers`, `$broker_name`, `$date`.
- `brokers.json`: converted once from `../eraser/data/brokers.yaml` (764 entries, California-derived, dated January 2026). `channel` is `email` or `webform`. Optional `"no_send": true` keeps an entry but makes `send` skip it (set on the credit bureaus).
- `config.toml`: personal data, ignored by git. See `config.example.toml`.
- `history.db`: sqlite, ignored by git. One row per person per broker per request.

## Commands

```bash
python3 -m unittest -q                              # tests
python3 optout.py send --person aa --broker acxiom --show   # preview one letter
python3 optout.py send --send --category people-search      # send for real
python3 optout.py status                            # webform todos, verification, overdue
python3 optout.py mark AA-0001 confirmed "note"
python3 optout.py due AA-0001 2026-12-16            # change when a request counts as overdue
```

## Open items

- `channel = webform` was assigned by rule (people-search or background-check with an opt-out URL), not checked per broker.
- The Oregon legal text in `templates/oregon.txt` has not been checked against current statute.
- Gmail limits sending to about 500 messages per day. Use `--limit`.
