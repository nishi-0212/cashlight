"""Downloadable sample CSV so a new user can try the product without connecting anything.
Dates are generated relative to today. The data is synthetic and clearly labelled as a sample."""
from __future__ import annotations

import datetime as dt
import io

CUSTOMERS = {
    # name: (typical delay pattern in days after due date)
    "Northwind Retail Pvt Ltd": [2, 4, 3, 5, 6, 3],
    "Sunrise Logistics LLP": [12, 18, 25, 15, 20, 30],
    "Kaveri Textiles": [0, 0, 5, 0, 2, 0],
    "Orbit Software Services": [8, 10, 6, 14, 9, 12],
}


def make_sample_invoices_csv(today: dt.date | None = None) -> str:
    today = today or dt.date.today()
    out = io.StringIO()
    out.write("Invoice No,Customer Name,Invoice Date,Due Date,Total,Balance Due,Status,Paid Date\n")
    n = 1
    # paid history: invoices due every ~30 days in the past six months
    for cust, delays in CUSTOMERS.items():
        for k, delay in enumerate(delays):
            due = today - dt.timedelta(days=30 * (len(delays) - k) + 10)
            issued = due - dt.timedelta(days=30)
            paid = due + dt.timedelta(days=delay)
            amt = 120000 + 35000 * ((n * 7) % 5)
            out.write(f"SAMPLE-{n:03d},{cust},{issued:%d/%m/%Y},{due:%d/%m/%Y},{amt},0,Paid,{paid:%d/%m/%Y}\n")
            n += 1
    # open receivables
    open_items = [
        ("Northwind Retail Pvt Ltd", 6, 340000), ("Sunrise Logistics LLP", 12, 520000),
        ("Kaveri Textiles", 25, 275000), ("Orbit Software Services", 18, 410000),
        ("Sunrise Logistics LLP", 40, 380000), ("Northwind Retail Pvt Ltd", 45, 290000),
    ]
    for cust, in_days, amt in open_items:
        due = today + dt.timedelta(days=in_days)
        issued = due - dt.timedelta(days=30)
        out.write(f"SAMPLE-{n:03d},{cust},{issued:%d/%m/%Y},{due:%d/%m/%Y},{amt},{amt},Sent,\n")
        n += 1
    return out.getvalue()
