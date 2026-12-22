"""Reference data: stores, suppliers, ingredients, menu items and recipes.

All of it is invented. Prices are in Australian cents.
"""

from __future__ import annotations

import pandas as pd

# store_id, name, size (multiplier on daily orders)
STORES = [
    ("S1", "Fitzroy", 1.00),
    ("S2", "Carlton", 0.85),
    ("S3", "Richmond", 1.15),
    ("S4", "Docklands", 0.75),
]

# supplier_id, name, delivery weekdays (0 = Monday)
SUPPLIERS = [
    ("SUP1", "Northside Dairy", (0, 1, 2, 3, 4, 5, 6)),
    ("SUP2", "Laneway Roasters", (0, 3)),
    ("SUP3", "Crust Bakehouse", (0, 1, 2, 3, 4, 5, 6)),
    ("SUP4", "Market Fresh Produce", (0, 2, 4)),
    ("SUP5", "Pantry Wholesale", (1, 4)),
    ("SUP6", "Butcher & Deli Co", (0, 2, 4)),
]

# ingredient_id, name, unit, cost per unit (cents), supplier_id, waste rate
INGREDIENTS = [
    ("I01", "Full cream milk", "L", 290, "SUP1", 0.02),
    ("I02", "Oat milk", "L", 580, "SUP1", 0.01),
    ("I03", "Cream", "L", 1090, "SUP1", 0.03),
    ("I04", "Butter", "kg", 2295, "SUP1", 0.01),
    ("I05", "Eggs", "each", 95, "SUP1", 0.02),
    ("I06", "Cheddar", "kg", 2975, "SUP1", 0.01),
    ("I07", "Feta", "kg", 3315, "SUP1", 0.02),
    ("I08", "Coffee beans", "kg", 6290, "SUP2", 0.005),
    ("I09", "Chai mix", "kg", 4250, "SUP2", 0.005),
    ("I10", "Sourdough loaf", "each", 885, "SUP3", 0.06),
    ("I11", "Croissant", "each", 230, "SUP3", 0.08),
    ("I12", "Muffin", "each", 195, "SUP3", 0.08),
    ("I13", "Banana bread loaf", "each", 1155, "SUP3", 0.05),
    ("I14", "Avocado", "each", 265, "SUP4", 0.07),
    ("I15", "Tomato", "kg", 1005, "SUP4", 0.06),
    ("I16", "Spinach", "kg", 1955, "SUP4", 0.10),
    ("I17", "Mushroom", "kg", 1835, "SUP4", 0.06),
    ("I18", "Lemon", "each", 80, "SUP4", 0.04),
    ("I19", "Orange", "kg", 665, "SUP4", 0.04),
    ("I20", "Bacon", "kg", 2685, "SUP6", 0.02),
    ("I21", "Ham", "kg", 2535, "SUP6", 0.02),
    ("I22", "Chicken breast", "kg", 2195, "SUP6", 0.03),
    ("I23", "Sugar", "kg", 325, "SUP5", 0.0),
    ("I24", "Flour", "kg", 240, "SUP5", 0.0),
    ("I25", "Hot chocolate powder", "kg", 2515, "SUP5", 0.0),
]

CATEGORIES = ("coffee", "bakery", "breakfast", "lunch", "drinks")

# product_id, name, category, price (cents), popularity within its category, recipe
PRODUCTS = [
    ("P01", "Flat white", "coffee", 520, 10, {"I01": 0.20, "I08": 0.020}),
    ("P02", "Latte", "coffee", 520, 9, {"I01": 0.25, "I08": 0.020}),
    ("P03", "Cappuccino", "coffee", 520, 6, {"I01": 0.20, "I08": 0.020}),
    ("P04", "Long black", "coffee", 450, 5, {"I08": 0.020}),
    ("P05", "Espresso", "coffee", 400, 2, {"I08": 0.018}),
    ("P06", "Oat latte", "coffee", 590, 5, {"I02": 0.25, "I08": 0.020}),
    ("P07", "Mocha", "coffee", 600, 2, {"I01": 0.22, "I08": 0.020, "I25": 0.020}),
    ("P08", "Chai latte", "coffee", 560, 3, {"I01": 0.22, "I09": 0.025}),
    ("P09", "Hot chocolate", "coffee", 550, 2, {"I01": 0.25, "I25": 0.030}),
    ("P10", "Iced latte", "coffee", 620, 2, {"I01": 0.20, "I08": 0.020}),
    ("P11", "Croissant", "bakery", 550, 6, {"I11": 1}),
    ("P12", "Ham and cheese croissant", "bakery", 950, 4, {"I11": 1, "I21": 0.04, "I06": 0.02}),
    ("P13", "Muffin", "bakery", 550, 4, {"I12": 1}),
    ("P14", "Banana bread", "bakery", 650, 5, {"I13": 0.10, "I04": 0.010}),
    ("P15", "Sourdough toast", "bakery", 900, 3, {"I10": 0.12, "I04": 0.015}),
    (
        "P16",
        "Smashed avocado",
        "breakfast",
        2100,
        8,
        {"I10": 0.15, "I14": 1, "I07": 0.03, "I18": 0.25},
    ),
    (
        "P17",
        "Big breakfast",
        "breakfast",
        2600,
        5,
        {"I05": 2, "I20": 0.08, "I10": 0.12, "I17": 0.06, "I15": 0.08, "I16": 0.03},
    ),
    ("P18", "Eggs on toast", "breakfast", 1600, 5, {"I05": 2, "I10": 0.12, "I04": 0.010}),
    ("P19", "Bacon and egg roll", "breakfast", 1500, 6, {"I05": 1, "I20": 0.06, "I10": 0.10}),
    (
        "P20",
        "Mushroom toast",
        "breakfast",
        1900,
        3,
        {"I17": 0.12, "I10": 0.12, "I16": 0.03, "I07": 0.03},
    ),
    (
        "P21",
        "Pancakes",
        "breakfast",
        1800,
        3,
        {"I24": 0.12, "I05": 1, "I01": 0.15, "I04": 0.02, "I23": 0.03, "I03": 0.03},
    ),
    (
        "P22",
        "Chicken sandwich",
        "lunch",
        1700,
        6,
        {"I22": 0.10, "I10": 0.12, "I15": 0.05, "I16": 0.02},
    ),
    ("P23", "Ham and cheese toastie", "lunch", 1300, 6, {"I21": 0.06, "I06": 0.04, "I10": 0.12}),
    (
        "P24",
        "Chicken salad",
        "lunch",
        1900,
        4,
        {"I22": 0.12, "I16": 0.06, "I15": 0.06, "I07": 0.03, "I18": 0.25},
    ),
    (
        "P25",
        "Veggie toastie",
        "lunch",
        1200,
        3,
        {"I15": 0.06, "I16": 0.03, "I06": 0.04, "I10": 0.12, "I17": 0.04},
    ),
    ("P26", "Soup of the day", "lunch", 1400, 3, {"I15": 0.15, "I03": 0.03, "I10": 0.06}),
    ("P27", "Fresh orange juice", "drinks", 700, 4, {"I19": 0.35}),
    ("P28", "Lemonade", "drinks", 550, 2, {"I18": 2, "I23": 0.03}),
    ("P29", "Iced chocolate", "drinks", 650, 3, {"I01": 0.25, "I25": 0.030, "I03": 0.02}),
]

# Trading hours are 07:00 to 16:00. Share of the day's orders that start in each hour.
HOURS = list(range(7, 16))
HOUR_WEIGHTS = [0.10, 0.16, 0.15, 0.12, 0.11, 0.14, 0.11, 0.07, 0.04]

# Chance that an order line is from each category, by hour (rows follow HOURS,
# columns follow CATEGORIES).
CATEGORY_BY_HOUR = [
    [0.62, 0.18, 0.15, 0.00, 0.05],
    [0.55, 0.15, 0.25, 0.00, 0.05],
    [0.50, 0.14, 0.30, 0.01, 0.05],
    [0.48, 0.16, 0.26, 0.04, 0.06],
    [0.40, 0.14, 0.16, 0.22, 0.08],
    [0.30, 0.10, 0.08, 0.42, 0.10],
    [0.30, 0.12, 0.05, 0.42, 0.11],
    [0.42, 0.22, 0.02, 0.20, 0.14],
    [0.48, 0.26, 0.00, 0.10, 0.16],
]

# Orders on an average day at a size-1.0 store, and the weekday pattern (Mon..Sun).
BASE_ORDERS = 330
WEEKDAY_FACTOR = [0.90, 0.92, 0.95, 1.00, 1.10, 1.30, 1.20]

WASTE_REASONS = ("expired", "damaged", "overproduction", "dropped")
UNITS = ("kg", "L", "each")


def stores_frame() -> pd.DataFrame:
    return pd.DataFrame(STORES, columns=["store_id", "store_name", "size"])


def suppliers_frame() -> pd.DataFrame:
    rows = [(s, n, "".join(str(d) for d in days)) for s, n, days in SUPPLIERS]
    return pd.DataFrame(rows, columns=["supplier_id", "supplier_name", "delivery_weekdays"])


def ingredients_frame() -> pd.DataFrame:
    return pd.DataFrame(
        INGREDIENTS,
        columns=["ingredient_id", "ingredient_name", "unit", "cost_cents", "supplier_id", "waste"],
    ).drop(columns="waste")


def products_frame() -> pd.DataFrame:
    rows = [(p, n, c, price) for p, n, c, price, _, _ in PRODUCTS]
    return pd.DataFrame(rows, columns=["product_id", "product_name", "category", "price_cents"])


def recipes_frame() -> pd.DataFrame:
    rows = [(p, ing, qty) for p, _, _, _, _, recipe in PRODUCTS for ing, qty in recipe.items()]
    return pd.DataFrame(rows, columns=["product_id", "ingredient_id", "qty_per_item"])
