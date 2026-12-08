"""Creates synthetic data/orders.csv (150 rows). No personal data."""
import random
from datetime import date, timedelta
import pandas as pd

random.seed(18)
CITIES = {"Chennai": .20, "Bengaluru": .22, "Mumbai": .35, "Delhi": .38, "Hyderabad": .18, "Kolkata": .32, "Pune": .15}
COURIERS = {"SwiftShip": .15, "QuickKart Logistics": .40, "RapidPost": .25, "EcoExpress": .12, "Delta Couriers": .45}
NOTES = [
    "{c} rider no-show, parcel stuck at hub",
    "Heavy rain in {city}, pickups skipped",
    "Customer unavailable, 2 attempts failed",
    "Wrong pin code on label",
    "Warehouse dispatch delayed, stock count mismatch",
    "{c} rider shortage during sale",
    "Truck breakdown on highway",
    "Parcel misrouted by {c}",
    "Festival traffic, hub congestion",
]
start = date(2026, 11, 1)
rows = []
for i in range(1, 151):
    city, courier = random.choice(list(CITIES)), random.choice(list(COURIERS))
    od = start + timedelta(days=random.randint(0, 36))
    pd_ = od + timedelta(days=random.randint(3, 6))
    p_late = (CITIES[city] + COURIERS[courier]) / 1.6
    r = random.random()
    reason = ""
    if r < p_late:                       # late
        dd = pd_ + timedelta(days=random.randint(1, 7))
        reason = random.choice(NOTES).format(c=courier, city=city)
    elif r < p_late + 0.08:              # early
        dd = pd_ - timedelta(days=random.randint(1, 2))
    else:                                # on time
        dd = pd_
    if dd > date(2026, 12, 7):           # not delivered yet
        dd = None
        reason = reason or random.choice(NOTES).format(c=courier, city=city)
    rows.append([f"ORD{1000+i}", city, courier, od, pd_, dd, reason])
pd.DataFrame(rows, columns=["order_id", "city", "courier", "order_date", "promised_date",
                            "delivered_date", "delay_reason"]).to_csv("data/orders.csv", index=False)
