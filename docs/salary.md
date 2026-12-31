# What salary should I ask for?

JobHawk suggests an annual amount alongside a range when it has enough
evidence. You can see the estimate in a local [scout](platforms.md#preview-search-sources)
search, in a private [Autopilot report](autopilot.md) or by checking a
[profile](profile-dna.md) on your computer. You do not need a salary account,
API key or subscription.

## Check a role offline

Replace the file, role and location with your own. If you leave out
`--role`, JobHawk looks for a specific target or a clear job title in the
CV. Broad search categories can group different occupations, so they
do not set the wage benchmark. Give the city, province or state and
country when a location could refer to more than one place.

```sh
jobhawk profile "resume.docx" --role "Systems Analyst" --location "Ottawa, ON"
```

For that role in Ottawa, JobHawk uses Job Bank's information systems
specialists benchmark. At 40 hours a week for 52 weeks, the middle half
earns about **CAD 88,000 to 134,000** annually. Without further evidence
the suggested ask is around **CAD 112,000**, the median. Your results
can change with relevant experience, a different workweek or a posted
range. Add `--job "posting.txt"` to compare a saved description.
JobHawk labels a supplied description as unverified.

## Set your preferences

Everything here is optional. Save a private `salary.json` next to your CV
outside a public checkout. Use the same settings with `profile` or `scout`
by adding `--salary-profile "salary.json"`. For recurring searches, put
the object inside the appropriate [plan track](autopilot.md) under
`"salary"`. You can set different expectations for different careers.

```json
{
  "location": "Ottawa, ON",
  "years": 6,
  "hours_per_week": 37.5,
  "currency": "CAD",
  "minimum": 94000,
  "expected": 112000
}
```

* Set `expected` to choose the exact answer. Omit it to get a suggestion.
  Enter whole annual amounts and a supported currency code. Use the same
  currency as your employer's range when comparing the two.
* Set `minimum` for a floor. If an employer's maximum falls below it,
  JobHawk flags the conflict. Only set `allow_below_minimum` to `true`
  if you want the posted maximum suggested in that case. An explicit
  `expected` still wins.
* Use `years` for relevant experience in this role. Use `hours_per_week`
  to change the annual conversion of Canadian hourly benchmarks.
  `location` helps with missing or remote locations.

### Bring another market survey

You can supply an annual wage reference for a specific title and place,
including a different country. Use one consistent currency, pay basis and
source. The title and location must match the job, and the source label
must include a year. The figures below are fictional.

```json
{
  "market": {
    "role": "Systems Analyst",
    "location": "London, UK",
    "currency": "GBP",
    "low": 35000,
    "median": 48000,
    "high": 56000,
    "source": "Example salary survey, 2025"
  }
}
```

## How JobHawk picks an amount

1. Look for an explicit annual base salary band with a currency in the
   verified posting. A saved job description can also be used for private
   review. A lone dollar sign, bonus or monthly figure is insufficient.
2. Look up the occupation and market. In Canada, use a matching economic
   region, then a province or territory, then the national table where
   available. Remote alone does not identify a country.
3. Start with the market median. When only the posting supplies a usable
   range, use its midpoint. Do not mix currencies or convert exchange rates.
4. Use your stated years for the role, or a clear CV statement such as
   “8 years as a Systems Analyst.” Under three years shifts the suggestion
   halfway toward the low end. Seven or more shifts it halfway toward the
   high end. Otherwise the starting figure stays put. Without years,
   a junior or senior title can guide the same adjustment. These thresholds
   are JobHawk's negotiation rule. The surveys do not measure how much an
   extra year of experience is worth to an employer.
5. Keep the suggestion within a comparable employer band where possible,
   then apply your preferences. Without a reliable benchmark, clear band or
   personal amount, JobHawk leaves the answer open.

Keep the local plan and JSON reports private. These suggestions do not
affect fit, eligibility or ranking. JobHawk omits them from application
forms, outbound messages, MCP results, Sheets, CSV and Excel. If a form
asks for salary, review the amount yourself.

## Where the numbers come from

The [local wage snapshot](../jobhawk/examples/wages.json) contains the
25th percentile, median and 75th percentile for each available occupation
and market. Together the two quartiles describe the middle half of wages.
They do not predict what one employer will offer. Titles can cover several
occupations, so check the benchmark's occupation and region before relying
on it.

* **Canada** uses 731 published wage rows across 33 National Occupational
  Classification codes. These are hourly CAD rates from the
  [2026 Job Bank wage file](https://open.canada.ca/data/en/dataset/adad580f-76b0-4502-bd05-20c125de9116),
  revised November 18, 2026, with a 2024-2025 reference period. We retained
  rows with both quartiles and the median. The file's low and high wages
  are usually wider than these quartiles. See the
  [Job Bank methodology](https://www.jobbank.gc.ca/trend-analysis/search-wages/wage-methodology).
* **United States** uses annual USD wage quartiles and medians for 32
  occupations from the [Bureau of Labor Statistics, May 2025 OEWS](https://www.bls.gov/oes/tables.htm).
  These are national figures. Check the annual table on O*NET OnLine for
  the matching occupation, such as
  [Computer Systems Analysts](https://www.onetonline.org/link/localwages/15-1211.00?p=annual).
* **Other markets** can have different currencies, work schedules and pay
  conventions. Check the employer's own listing or a current local wage
  survey. If you consult Glassdoor, match location, job level, reporting
  date and base pay before choosing an amount. JobHawk does not sign in to
  Glassdoor or upload your CV to obtain pay data.

Contains information licensed under the
[Open Government Licence - Canada](https://open.canada.ca/en/open-government-licence-canada).
Source of Canadian wage data is Employment and Social Development Canada.
JobHawk selects occupations and regions, estimates annual amounts and
suggests negotiation targets independently.
