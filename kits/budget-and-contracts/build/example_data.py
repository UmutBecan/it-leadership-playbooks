"""The worked example. Every figure, date and service here is invented."""
from datetime import date

AS_OF = date(2027, 5, 10)
YEAR_START = date(2027, 1, 1)
CLOSED = 4  # months with final actuals
A, B = "Entity A", "Entity B"

# service, entity, budget line, owner, annual value, end date, notice days, auto-renews,
# offers days, approvals days, preparation days, price change %, change already in plan
CONTRACTS = [
    ("Hosting", A, "Hosting", "Infrastructure lead", 240000, date(2027, 12, 31), 90, "yes", 60, 50, 40, 8, "no"),
    ("Office licences, entity A", A, "Office licences A", "Service desk lead", 18691.20, date(2028, 1, 31), 30, "yes", 20, 25, 15, 4, "no"),
    ("Office licences, entity B", B, "Office licences B", "Service desk lead", 6480, date(2028, 1, 31), 30, "yes", 20, 25, 15, 4, "no"),
    ("Internet lines", A, "Internet lines", "Network lead", 23400, date(2027, 10, 31), 60, "yes", 30, 25, 20, 3, "no"),
    ("Endpoint protection", A, "Endpoint protection", "Security lead", 6528, date(2027, 6, 30), 90, "yes", 20, 25, 15, 6, "no"),
    ("Backup service", A, "Backup service", "Infrastructure lead", 15456, date(2027, 9, 30), 60, "no", 30, 25, 30, 5, "no"),
    ("Security monitoring", A, "Security monitoring", "Security lead", 28800, date(2028, 3, 31), 90, "yes", 45, 50, 30, 4, "no"),
    ("Printer service", B, "Printer service", "Service desk lead", 4560, date(2027, 12, 31), 30, "no", 15, 20, 10, 2, "no"),
    ("Service desk tool", B, "Service desk tool", "Service desk lead", 3360, date(2027, 8, 31), 30, "yes", 20, 20, 10, 5, "no"),
]

# line, category, type, entity, driver, unit price a month, quantity, first month, months charged, actuals
BUDGET = [
    ("Hosting", "Managed services", "OPEX", A, "fixed fee", 20000, 1, 1, 12, [20000] * 4),
    ("Office licences A", "Licences and subscriptions", "OPEX", A, "users", 12, 110, 1, 12, [1557.60] * 4),
    ("Office licences B", "Licences and subscriptions", "OPEX", B, "users", 12, 45, 1, 12, [540] * 4),
    ("Internet lines", "Managed services", "OPEX", A, "sites", 650, 3, 1, 12, [1950] * 4),
    ("Endpoint protection", "Licences and subscriptions", "OPEX", A, "devices", 3.40, 160, 1, 12, [544] * 4),
    ("Backup service", "Managed services", "OPEX", A, "TB stored", 28, 40, 1, 12, [1288] * 4),
    ("Security monitoring", "Managed services", "OPEX", A, "fixed fee", 2400, 1, 2, 11, [0, 0, 0, 2400]),
    ("Printer service", "Managed services", "OPEX", B, "fixed fee", 380, 1, 1, 12, [380] * 4),
    ("Service desk tool", "Licences and subscriptions", "OPEX", B, "agents", 35, 8, 1, 12, [280] * 4),
    ("Laptops", "Hardware and refresh", "CAPEX", A, "devices", 950, 24, 3, 1, [0] * 4),
    ("Network switches", "Hardware and refresh", "CAPEX", B, "devices", 1900, 7, 9, 1, [0] * 4),
    ("Training", "People and training", "OPEX", A, "people", 600, 6, 10, 1, [0] * 4),
    ("Contingency", "Contingency", "OPEX", A, "reserve", 1000, 1, 1, 12, [0] * 4),
]

# line: actual unit price, actual quantity, change continues, missing months still to pay this year, reason
VARIANCE = {
    "Hosting": (20000, 1, "", "", ""),
    "Office licences A": (13.20, 118, "yes", "", "New price list since January, and 8 users more than planned."),
    "Office licences B": (12, 45, "", "", ""),
    "Internet lines": (650, 3, "", "", ""),
    "Endpoint protection": (3.40, 160, "", "", ""),
    "Backup service": (28, 46, "yes", "", "6 TB more than planned. Ask for an archive rule before renewal."),
    "Security monitoring": (2400, 1, "", "no", "Started two months late. Timing, not a saving: next year is a full year."),
    "Printer service": (380, 1, "", "", ""),
    "Service desk tool": (35, 8, "", "", ""),
    "Laptops": (None, None, "", "yes", "Delivery moved from March to June."),
    "Network switches": (None, None, "", "", ""),
    "Training": (None, None, "", "", ""),
    "Contingency": (None, None, "", "yes", "Not used yet. Stays in the forecast until released."),
}
THRESHOLD = 500

# date, line, old year total, new year total, reason, approved by
REVISIONS = [
    (date(2027, 2, 15), "Network switches", 11400, 13300, "One more switch for the new meeting rooms.", "Finance director"),
    (date(2027, 3, 10), "Training", 4800, 3600, "Two people moved to next year.", "IT manager"),
    (date(2027, 3, 10), "Contingency", 10800, 12000, "The amount released from training goes to the reserve.", "Finance director"),
]

# The renewal options for one contract
OPTIONS = {
    "contract": "Hosting", "years": 3,
    "smaller": {"units": 15, "increase": 5, "one_off": 10000},
    "change": {"annual": 190000, "increase": 5, "one_off": 70000, "months": 3},
}

DECISIONS = [
    ("Approve the hosting renewal as 'renew smaller', and open the talks now.", date(2027, 5, 14), "Managing director"),
    ("Decide whether the backup service is renewed or replaced. It does not renew by itself.", date(2027, 5, 21), "IT manager"),
    ("Release the laptop order delayed from March.", date(2027, 5, 31), "Finance director"),
]
