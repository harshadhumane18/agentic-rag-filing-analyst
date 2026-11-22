# Golden v2: numeric answers against the printed filings

A **machine** check, not a human one: each question's input XBRL facts are looked for in the printed tables of the filings that report them (a cell that shows the value at the table's scale). The owner's hand check of 40 answers is a separate worksheet.

| Status | Questions | Meaning |
|---|---|---|
| found | 399 | every input is printed in a table of its filing |
| not_found | 57 | an input is in XBRL but no printed cell shows it |
| no_table | 0 | the filing's tables weren't parsed |
| no_filing | 0 | the fact comes from a filing outside the corpus |

**Not found, by company** (a comparison counts for both):

- OXY: 22
- USB: 18
- WFC: 16
- C: 4
- GS: 3
- MS: 3
- TGT: 2
- PNC: 2
- JPM: 2
- BAC: 2
- MPC: 2
- EOG: 2
- PSX: 2
- XOM: 2
- COP: 2
- CVX: 1
- SLB: 1

## Reading (2026-11-02)

- **399 of 456 numeric questions (87.5%) are confirmed against print:** every XBRL input is
  shown, at the table's scale, in a printed table of the filing that reports it.
- **None of the 57 others shows XBRL disagreeing with a printed figure.** All of them have one
  of two causes, and both are about what we can read, not about the gold values:
  1. **The statements aren't in the ingested document** (USB, WFC: 34 questions). These banks
     file their financial statements in Exhibit 13 (the annual report). Ingestion reads the
     primary document only, which has 1–4 tables for them, so their printed figures can't be
     checked here, or retrieved by the agent.
  2. **Table scale detection misses a header-cell scale** (OXY, TGT, and comparisons with them:
     23 questions). Their tables say "millions" in a header cell, not the caption, and ingestion
     records the scale as units. "$21,284" then doesn't match 21,284,000,000. This also hides
     their figures from gold-evidence location and from the verifier's table matching. It is
     queued for M13 (13.3, chunking and tables).
- **This is a machine check.** It catches XBRL facts that disagree with the printed statements,
  and parsing gaps. It cannot catch a question whose template asks for the wrong thing. That is
  what the owner's 40-answer hand check is for (`scripts.evals handcheck`), and it is pending.

## Not found

- `calculation-047`: Revenues FY2024 FY = 27455000000: no printed cell shows it; Revenues FY2022 FY = 24302000000: no printed cell shows it
- `calculation-049`: RevenuesNetOfInterestExpense FY2023 FY = 82597000000: no printed cell shows it; RevenuesNetOfInterestExpense FY2022 FY = 73785000000, 74368000000: no printed cell shows it
- `calculation-051`: RevenuesNetOfInterestExpense FY2024 FY = 82296000000: no printed cell shows it; RevenuesNetOfInterestExpense FY2022 FY = 73785000000, 74368000000: no printed cell shows it
- `calculation-054`: Revenues FY2023 FY = 28144000000: no printed cell shows it; Revenues FY2022 FY = 24302000000: no printed cell shows it
- `calculation-057`: NetIncomeLoss FY2024 FY = 19722000000: no printed cell shows it; NetIncomeLoss FY2023 FY = 19142000000: no printed cell shows it
- `calculation-058`: RevenuesNetOfInterestExpense FY2024 FY = 82296000000: no printed cell shows it; RevenuesNetOfInterestExpense FY2023 FY = 82597000000: no printed cell shows it
- `calculation-068`: NetIncomeLoss FY2023 FY = 5429000000: no printed cell shows it; NetIncomeLoss FY2022 FY = 5825000000: no printed cell shows it
- `calculation-069`: NetIncomeLoss FY2024 FY = 6299000000: no printed cell shows it; NetIncomeLoss FY2023 FY = 5429000000: no printed cell shows it
- `calculation-070`: NetIncomeLoss FY2023 FY = 19142000000: no printed cell shows it; NetIncomeLoss FY2022 FY = 13182000000, 13677000000: no printed cell shows it
- `calculation-089`: NetCashProvidedByUsedInOperatingActivities FY2024 FY = 7367000000: no printed cell shows it; PaymentsToAcquirePropertyPlantAndEquipment FY2024 FY = 2891000000: no printed cell shows it
- `calculation-123`: NetIncomeLoss FY2023 FY = 4696000000: no printed cell shows it; NetIncomeLoss FY2022 FY = 13304000000: no printed cell shows it
- `calculation-125`: RevenueFromContractWithCustomerExcludingAssessedTax FY2024 FY = 27413000000: no printed cell shows it; RevenueFromContractWithCustomerExcludingAssessedTax FY2022 FY = 36234000000: no printed cell shows it
- `calculation-129`: NetCashProvidedByUsedInOperatingActivities FY2023 FY = 12308000000: no printed cell shows it; PaymentsToAcquirePropertyPlantAndEquipment FY2023 FY = 6270000000: no printed cell shows it
- `calculation-133`: RevenueFromContractWithCustomerExcludingAssessedTax FY2023 FY = 28325000000: no printed cell shows it; RevenueFromContractWithCustomerExcludingAssessedTax FY2022 FY = 36234000000: no printed cell shows it
- `calculation-150`: NetCashProvidedByUsedInOperatingActivities FY2022 FY = 16810000000: no printed cell shows it; PaymentsToAcquirePropertyPlantAndEquipment FY2022 FY = 4497000000: no printed cell shows it
- `calculation-152`: NetCashProvidedByUsedInOperatingActivities FY2024 FY = 11439000000: no printed cell shows it; PaymentsToAcquirePropertyPlantAndEquipment FY2024 FY = 7018000000: no printed cell shows it
- `comparison-039`: NetIncomeLoss FY2023 FY = 5429000000: no printed cell shows it; ProfitLoss FY2023 FY: printed in 12 table chunk(s)
- `comparison-041`: Revenues FY2023 FY: printed in 14 table chunk(s); Revenues FY2023 FY = 28144000000: no printed cell shows it
- `comparison-042`: Revenues FY2024 FY: printed in 4 table chunk(s); RevenuesNetOfInterestExpense FY2024 FY = 82296000000: no printed cell shows it
- `comparison-045`: Revenues FY2022 FY: printed in 15 table chunk(s); RevenuesNetOfInterestExpense FY2022 FY = 73785000000, 74368000000: no printed cell shows it
- `comparison-048`: Revenues FY2024 FY: printed in 5 table chunk(s); Revenues FY2024 FY = 27455000000: no printed cell shows it
- `comparison-052`: Revenues FY2023 FY = 28144000000: no printed cell shows it; Revenues FY2023 FY: printed in 4 table chunk(s)
- `comparison-053`: NetIncomeLoss FY2022 FY: printed in 38 table chunk(s); NetIncomeLoss FY2022 FY = 5825000000: no printed cell shows it
- `comparison-054`: RevenuesNetOfInterestExpense FY2022 FY: printed in 18 table chunk(s); Revenues FY2022 FY = 24302000000: no printed cell shows it
- `comparison-057`: NetIncomeLoss FY2024 FY: printed in 9 table chunk(s); NetIncomeLoss FY2024 FY = 6299000000: no printed cell shows it
- `comparison-061`: NetIncomeLoss FY2023 FY: printed in 18 table chunk(s); NetIncomeLoss FY2023 FY = 19142000000: no printed cell shows it
- `comparison-063`: RevenuesNetOfInterestExpense FY2024 FY: printed in 5 table chunk(s); Revenues FY2024 FY = 27455000000: no printed cell shows it
- `comparison-065`: NetIncomeLoss FY2022 FY: printed in 29 table chunk(s); NetIncomeLoss FY2022 FY = 5825000000: no printed cell shows it
- `comparison-067`: RevenuesNetOfInterestExpense FY2024 FY = 82296000000: no printed cell shows it; RevenuesNetOfInterestExpense FY2024 FY: printed in 6 table chunk(s)
- `comparison-069`: RevenuesNetOfInterestExpense FY2023 FY: printed in 10 table chunk(s); Revenues FY2023 FY = 28144000000: no printed cell shows it
- `comparison-071`: Revenues FY2022 FY: printed in 13 table chunk(s); RevenuesNetOfInterestExpense FY2022 FY = 73785000000, 74368000000: no printed cell shows it
- `comparison-075`: RevenuesNetOfInterestExpense FY2023 FY = 82597000000: no printed cell shows it; RevenuesNetOfInterestExpense FY2023 FY: printed in 10 table chunk(s)
- `comparison-076`: RevenuesNetOfInterestExpense FY2024 FY = 82296000000: no printed cell shows it; Revenues FY2024 FY = 27455000000: no printed cell shows it
- `comparison-118`: RevenueFromContractWithCustomerExcludingAssessedTax FY2022 FY = 36234000000: no printed cell shows it; RevenueFromContractWithCustomerExcludingAssessedTax FY2022 FY: printed in 12 table chunk(s)
- `comparison-122`: NetIncomeLoss FY2022 FY: printed in 13 table chunk(s); NetIncomeLoss FY2022 FY = 13304000000: no printed cell shows it
- `comparison-123`: RevenueFromContractWithCustomerExcludingAssessedTax FY2024 FY = 27413000000: no printed cell shows it; RevenueFromContractWithCustomerExcludingAssessedTax FY2024 FY: printed in 3 table chunk(s)
- `comparison-127`: RevenueFromContractWithCustomerExcludingAssessedTax FY2023 FY: printed in 6 table chunk(s); RevenueFromContractWithCustomerExcludingAssessedTax FY2023 FY = 28325000000: no printed cell shows it
- `comparison-133`: RevenueFromContractWithCustomerExcludingAssessedTax FY2023 FY: printed in 10 table chunk(s); RevenueFromContractWithCustomerExcludingAssessedTax FY2023 FY = 28325000000: no printed cell shows it
- `comparison-139`: Revenues FY2023 FY: printed in 3 table chunk(s); RevenueFromContractWithCustomerExcludingAssessedTax FY2023 FY = 28325000000: no printed cell shows it
- `comparison-140`: Revenues FY2024 FY: printed in 2 table chunk(s); RevenueFromContractWithCustomerExcludingAssessedTax FY2024 FY = 27413000000: no printed cell shows it
- `comparison-142`: RevenueFromContractWithCustomerExcludingAssessedTax FY2024 FY = 27413000000: no printed cell shows it; RevenueFromContractWithCustomerExcludingAssessedTax FY2024 FY: printed in 4 table chunk(s)
- `comparison-147`: NetIncomeLoss FY2024 FY: printed in 8 table chunk(s); ProfitLoss FY2024 FY = 3078000000: no printed cell shows it
- `comparison-149`: NetIncomeLoss FY2024 FY: printed in 5 table chunk(s); ProfitLoss FY2024 FY = 3078000000: no printed cell shows it
- `comparison-150`: RevenueFromContractWithCustomerExcludingAssessedTax FY2022 FY = 36234000000: no printed cell shows it; RevenueFromContractWithCustomerExcludingAssessedTax FY2022 FY: printed in 9 table chunk(s)
- `comparison-151`: NetIncomeLoss FY2023 FY: printed in 14 table chunk(s); NetIncomeLoss FY2023 FY = 4696000000: no printed cell shows it
- `lookup-042`: NetIncomeLoss FY2024 FY = 19722000000: no printed cell shows it
- `lookup-046`: Revenues FY2024 FY = 27455000000: no printed cell shows it
- `lookup-048`: NetCashProvidedByUsedInOperatingActivities FY2023 FY = 8447000000: no printed cell shows it
- `lookup-057`: EarningsPerShareDiluted FY2023 FY = 4.83: no printed cell shows it
- `lookup-065`: NetCashProvidedByUsedInOperatingActivities FY2023 FY = 40358000000: no printed cell shows it
- `lookup-074`: NetCashProvidedByUsedInOperatingActivities FY2022 FY = 21119000000: no printed cell shows it
- `lookup-075`: NetIncomeLoss FY2023 FY = 19142000000: no printed cell shows it
- `lookup-104`: Assets FY2023 FY = 55356000000: no printed cell shows it
- `lookup-118`: NetCashProvidedByUsedInOperatingActivities FY2023 FY = 12308000000: no printed cell shows it
- `lookup-124`: NetIncomeLoss FY2022 FY = 13304000000: no printed cell shows it
- `lookup-130`: RevenueFromContractWithCustomerExcludingAssessedTax FY2023 Q2 = 6601000000: no printed cell shows it
- `lookup-142`: NetCashProvidedByUsedInOperatingActivities FY2024 FY = 11439000000: no printed cell shows it
