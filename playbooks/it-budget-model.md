# IT budget model: structure and logic

*This is a method, not a report. It contains no figures from any organization.*

## Purpose

I want a budget that leadership can read in two minutes, that I can defend line by line, and that compares cleanly year over year. It also gives IT a way to explain cost in terms the business already understands.

**Use it on your own data:** the [budget and contract workbook](../kits/budget-and-contracts/README.md) applies this method, with a filled example and empty sheets. This page explains the reasoning.

## Structure

Split every line two ways: by OPEX (running costs) or CAPEX (investments), and by category.

| Category | What it contains |
|---|---|
| Managed services | Provider fees for hosting, security operations, support |
| Licences and subscriptions | Productivity suite, security, ERP and database licences, maintenance |
| Hardware and refresh | Laptops, network devices, planned replacement |
| Projects | Approved initiatives with their own business case |
| People and training | Team development, certifications, contractors |
| Contingency | Reserve for unplanned work, held centrally |

There is no typical share per category here. The split depends on what you run yourself and what you buy as a service, so compare with your own last two years instead.

## Logic

1. Start with the baseline. That is last year's actuals plus contractual changes such as price indexation, renewals and user counts.
2. Tie lines to drivers, not guesses. Write every line as price times quantity; drivers are employees, devices, users and sites. A new hire adds a licence set and a device. A new site adds connectivity and support. Without both numbers, an overspend cannot be explained later.
3. Every project needs a case. Each project line carries its purpose, cost, benefit, the risk of not doing it, and an owner.
4. Compare vendors on total cost over the contract period, not the year-one price.
5. Show contingency openly. Hidden padding destroys trust, and a visible reserve builds it.

## Contracts drive the calendar

The date to watch is not the end date. Count back from it:

- Notice deadline = end date - notice days.
- Start by = notice deadline - days needed for offers, for legal, finance and purchasing, and for the preparation that must be finished before notice is safe.

A contract that renews by itself is a decision taken by nobody, so the calendar also records what happens if nobody acts: renewal at a new price, or the end of the service.

## Compare options over the whole term

Compare at least three: stay as is, renew smaller, change provider. Use the same term for each and add what a quote leaves out: migration, clean-up, exit fees, and the months in which both providers are paid. Then calculate the break-even in months of parallel running. If the plan is close to that number, the decision rests on the migration schedule, not on the price.

## Explain a variance by its cause

| Effect | Calculation | Who acts |
|---|---|---|
| Price | (actual price - planned price) x actual quantity | Contract owner |
| Volume | (actual quantity - planned quantity) x planned price | Department that uses the service |
| Timing | (months charged - months planned) x planned monthly cost | IT, in the forecast |

A late start is timing, not a saving. Decide for each case whether the amount is still paid this year; if it is, keep it in the forecast. A price or volume change that lasts goes into the forecast for the rest of the year and into the next baseline.

## Forecast

Forecast = actuals of the closed months + the remaining plan + price changes from renewals + lasting variances + amounts that only moved to a later month. Keep the original budget and log each approved change with its date, reason and approver, so that forecast, current budget and original budget are never mixed up.

## Unit economics worth tracking

- IT cost per employee.
- IT cost per device.
- Share of OPEX vs CAPEX.
- Cost of each major service per user (mail, endpoint, security, support).

## Negotiation levers

- Multi-year commitment for lower unit prices, with exit and price-cap clauses.
- Bundling services with one provider where it simplifies operations.
- An independent review of the infrastructure before renewal, so the request is based on need.
- A renewal calendar, so no contract auto-renews unseen.

## Cadence

- Monthly: actual vs budget by line, with each variance above the threshold explained by cause.
- Quarterly: forecast update, project status, and the contracts that must start in the next quarter.
- Yearly: next budget built from the baseline, drivers and approved projects.

## What leadership sees

One page with the total and the forecast, the OPEX/CAPEX split, the five largest variances with their cause, the contracts to decide soon, projects with status, and the decisions needed. The workbook produces this page, except project status.
