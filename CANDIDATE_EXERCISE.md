# Data Reliability Exercise — Table Anomaly Detection

We're much more interested in **how you approach an open-ended problem** — how you
research, interpret what you find, and design a solution — than in a polished, finished
product.

Please read through the whole exercise before you start; there are a few important
guidelines at the end.

---

## Background

- At Elementary, one of our main missions is to give our users **visibility into the state
  of their data** and to **surface problems automatically**.
- One of our core approaches is **anomaly detection** — catching data issues automatically
  and surfacing them clearly, before they reach the people who rely on the data.
- Two of the most common ways data quietly breaks are:
  - a table **stops updating** as often as it should, and
  - a table's **volume** (how many rows it holds) changes in a way that doesn't make sense.

<!-- TODO: add/adjust any extra company or team context you'd like the candidate to have. -->

---

## Goal

You'll be given **read-only access to a customer's Snowflake account** and **a list of
tables** to monitor.

Your goal is to build a system that detects **anomalies** in those tables along two
dimensions:

1. **How often each table is updated** — its refresh cadence over time.
2. **Its volume** — how many rows the table holds over time.

The output is the product the end user actually sees, so it should be **indicative, not
just a flag**. Rather than "there's an anomaly," a useful report makes clear *where* it is,
*what* the anomaly is, *what was expected* versus what happened, and *how significant* it
is. There's no required format — just keep in mind that a user should be able to understand
the issue from your output alone.

That's the whole brief. **What data to look at, how to interpret it, what to take into
account, and how to design the solution is entirely up to you.**

---

## Keep in mind

- **You're observing the customer's environment**, not one you own or control.
- Keep in mind this is a **small example** — in reality these tables can hold far more data
  than what you see here.
- Ideally it should work with **as little manual, per-table configuration as possible** —
  the less a user has to tell it up front, the more valuable and scalable it is.

---

## Technical Guidelines

- Use **any programming language, framework, or libraries** you're comfortable with — don't
  reinvent the wheel.
- Read the **Snowflake connection details from environment variables** (don't hardcode them).

---

## General Guidelines

- **Done is better than perfect** — aim for a working end-to-end solution first, then improve.
  We'd suggest starting with the **update-frequency (freshness)** dimension and expanding to
  volume if you have time; a solid solution for one is worth more than a shallow attempt at both.
- Keep a **clear design** with good separation of concerns.
- **Using AI is more than encouraged.** Please feel free to reach for any AI-native tool
  you like, for any part of the exercise — research, exploring the data, design, writing
  code, or writing up your results. We use these tools every day and are genuinely
  interested in how you work with them.
- If something isn't clear, **ask** — no prior Snowflake experience is expected.

---

## Submission Guidelines

Send us the following (a git repo or a zip is fine):

- Your **code**, with brief instructions to run it.
- An **example run and its output** — the anomalies your solution surfaces.
- A short **write-up** of how you approached the problem, the key decisions you made, and
  what you'd change or improve with more time.
- Your thoughts on **what it would take to go from this MVP/POC to production-ready** — what
  you'd need to think about, add, or change.
- A short note on **how you used AI tools** during the exercise — what you used them for,
  where they helped, and where they didn't (or where you had to correct them).
- Please **keep credentials out of your submission.**

We'll follow up with a short conversation where you walk us through your thinking.

---

## Snowflake Environment

You'll get **read-only credentials** to the customer's Snowflake account. Connection details:

| Setting | Value |
|---|---|
| Account | `AWFWPNZ-TESTS` |
| User | `MONITORING_SVC` |
| Role | `MONITORING_RO` |
| Warehouse | `DEV_WH` |
| Database | `DEMO_DB` |
| Schema | `MIKA_JAFFLE_SHOP_ONLINE` |
| Auth | key-pair (`snowflake_jwt`) |

Authentication is via **key-pair**. The private key is in this shared 1Password item
(which also includes a copy of the details above):
[**Snowflake credentials (1Password)**](https://share.1password.com/s#N4IgHdTBEtCRikx6dRt8SB1EbEOFT7tOYgg3bbidtVw)

Pass the **role** and **warehouse** explicitly when you connect. All the objects to monitor
live in `DEMO_DB.MIKA_JAFFLE_SHOP_ONLINE`.

The tables to monitor:

```
AGG_SESSIONS
ATTRIBUTION_TOUCHES
CPA_AND_ROAS
MARKETING_ADS
RAW_CUSTOMERS_TRAINING
RAW_CUSTOMERS_VALIDATION
RAW_ORDERS_TRAINING
RAW_ORDERS_VALIDATION
RAW_PAYMENTS_TRAINING
RAW_PAYMENTS_VALIDATION
RAW_SIGNUPS_TRAINING
RAW_SIGNUPS_VALIDATION
STG_APP_SESSIONS
STG_FACEBOOK_ADS
STG_GOOGLE_ADS
STG_INSTAGRAM_ADS
STG_WEBSITE_SESSIONS
```

> _Keep the private key out of your submission — treat it like any other secret._
