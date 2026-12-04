
Search `brokers.json` with jq
=============================

## Structure of `brokers.json`

The `no_send` is optional.

```json
{
  "id": "33across",
  "name": "33ACROSS Inc",
  "email": "privacy@33across.com",
  "website": "https://www.33across.com/",
  "opt_out_url": "https://www.33across.com/wp-content/uploads/2020/04/33Across-CCPA-Notice-Collection-Policy_US.pdf",
  "region": "us",
  "category": "marketing",
  "channel": "email",
  "no_send": true
}
```

## Example Queries

The following examples assume the `jq` (JSON Query) command is installed.

### Find all brokers where the id starts with a string.

```bash
$  jq -r '.[] | select ( .id | startswith("33"))' brokers.json
{
  "id": "33across",
  "name": "33ACROSS Inc",
  "email": "privacy@33across.com",
  "website": "https://www.33across.com/",
  "opt_out_url": "https://www.33across.com/wp-content/uploads/2020/04/33Across-CCPA-Notice-Collection-Policy_US.pdf",
  "region": "us",
  "category": "marketing",
  "channel": "email"
}
{
  "id": "33-mile-radius",
  "name": "33 MILE RADIUS LLC",
  "email": "legal@evercommerce.com",
  "website": "https://www.remodeling.com/",
  "opt_out_url": "https://remodeling.com/do-not-sell/",
  "region": "us",
  "category": "marketing",
  "channel": "email"
}

```
### Get a count of the category of brokers.

```bash
$ jq -r '.[] | .category' brokers.json | sort | uniq -c
      1 analytics
      1 marketing
      1 other
```

### Get a count of the region of brokers.

```bash
$  jq -r '.[] | .region' brokers.json | sort | uniq -c
     13 global
    751 us
```

### Get a count of the channel of brokers.

```bash
$  jq -r '.[] | .channel' brokers.json | sort | uniq -c
    735 email
     29 webform
```

### List the id, name and email of all brokers where the channel is email.

```bash
$  jq -r '.[] | select ( .channel == "email") | {id, name, email}' brokers.json
{
  "id": "33across",
  "name": "33ACROSS Inc",
  "email": "
```

Flattend to single line with `-c`:

```bash
$  jq -rc '.[] | select ( .channel == "email") | {id, name, email}' brokers.json| head
{"id":"publicrecordsnow","name":"PublicRecordsNow","email":"privacy@publicrecordsnow.com"}
{"id":"publicrecords360","name":"PublicRecords360","email":"custserv@publicrecords360.com"}
{"id":"acxiom","name":"Acxiom","email":"consumeradvo@acxiom.com"}
...
```

Flatten to single line with `@csv`:

```bash
$  jq -r '.[] | select ( .channel == "email") | [.id, .name, .email] | @csv' brokers.json | head -10
"publicrecordsnow","PublicRecordsNow","privacy@publicrecordsnow.com"
"publicrecords360","PublicRecords360","custserv@publicrecords360.com"
"acxiom","Acxiom","consumeradvo@acxiom.com"
"epsilon","Epsilon Data Management","privacy@epsilon.com"
"corelogic","CoreLogic","privacy@corelogic.com"
"nielsen","Nielsen","privacy.department@nielsen.com"
"liveramp","LiveRamp","privacy@liveramp.com"
"lotame","Lotame","privacy@lotame.com"
"checkr","Checkr","privacy@checkr.com"
"goodhire","GoodHire","privacy@goodhire.com"
...
```

