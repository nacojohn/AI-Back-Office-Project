"""Vendors and customers. All names are fictional."""

from dataclasses import dataclass
from datetime import date


def usd(dollars: float) -> int:
    return round(dollars * 100)


@dataclass(frozen=True)
class Vendor:
    name: str
    prefix: str
    category: str
    low: int  # cents
    high: int  # cents
    kind: str = "bill"  # "bill" (Bill then BillPayment) or "expense" (direct Expense)
    method: str = "ACH"  # BillPayment or Expense payment method
    terms: int = 30
    weight: float = 1.0
    round_amounts: bool = False  # bills in round numbers (to the nearest $50)
    weekend_ok: bool = False  # charges or is paid on weekends as a matter of course
    start: date | None = None  # first possible transaction date; None = before the period
    ref_style: str = "dash"  # dash: MPP-88412, plain: NTM48812, year: PSF-2026-0412
    memos: tuple[str, ...] = ()

    @property
    def mean(self) -> int:
        return (self.low + self.high) // 2


INV = "Inventory Purchases"

# Variable vendors: transactions are drawn until each category reaches its monthly target.
VARIABLE_VENDORS = (
    Vendor(
        "Midwest Paper Products",
        "MPP",
        INV,
        usd(3000),
        usd(8500),
        weight=3,
        memos=(
            "Paper towels and tissue, PO {po}",
            "Copy paper and roll towels, PO {po}",
            "Center-pull towels, PO {po}, requested by Tyler Brooks",
        ),
    ),
    Vendor(
        "Northern Tissue Mills",
        "NTM",
        INV,
        usd(2800),
        usd(7200),
        weight=2,
        ref_style="plain",
        memos=("Bath tissue and napkins, PO {po}", "Jumbo roll tissue, PO {po}"),
    ),
    Vendor(
        "Great Lakes Chemical Supply",
        "GLC",
        INV,
        usd(1600),
        usd(5600),
        weight=2,
        memos=("Floor stripper and disinfectant, PO {po}", "Glass cleaner and degreaser, PO {po}"),
    ),
    Vendor(
        "ProShine Floor Care",
        "PSF",
        INV,
        usd(1300),
        usd(4200),
        weight=1.5,
        ref_style="year",
        memos=("Floor finish and burnishing pads, PO {po}", "Floor machine parts, PO {po}"),
    ),
    Vendor(
        "Hoosier Poly Bag Co.",
        "HPB",
        INV,
        usd(900),
        usd(2800),
        weight=1.5,
        memos=("Can liners, PO {po}", "Heavy-duty trash bags, PO {po}"),
    ),
    Vendor(
        "Summit Dispenser Systems",
        "SDS",
        INV,
        usd(1000),
        usd(3800),
        method="Check",
        ref_style="plain",
        memos=("Soap and towel dispensers, PO {po}", "Hand soap refills, PO {po}"),
    ),
    Vendor(
        "Lakeside Safety Supply",
        "LSS",
        INV,
        usd(600),
        usd(2300),
        memos=("Gloves and safety glasses, PO {po}", "Spill kits and gloves, PO {po}"),
    ),
    Vendor(
        "Prairie Packaging",
        "PRP",
        INV,
        usd(700),
        usd(2500),
        method="Check",
        ref_style="year",
        memos=("Shipping cartons and stretch wrap, PO {po}",),
    ),
    Vendor(
        "Keystone Cleaning Tools",
        "KCT",
        INV,
        usd(450),
        usd(1900),
        memos=("Mops, brooms and buckets, PO {po}", "Squeegees and dusters, PO {po}"),
    ),
    Vendor(
        "Ridgeview Mop Works",
        "RMW",
        INV,
        usd(400),
        usd(1400),
        weight=0.7,
        start=date(2025, 10, 6),
        memos=("Microfiber mops and pads, PO {po}",),
    ),
    Vendor(
        "Valley Glove Supply",
        "VGS",
        INV,
        usd(600),
        usd(1600),
        weight=0.8,
        start=date(2026, 2, 9),
        memos=("Nitrile gloves, PO {po}",),
    ),
    Vendor(
        "Brightline Janitorial Equipment",
        "BJE",
        INV,
        usd(1800),
        usd(3200),
        weight=0.8,
        start=date(2026, 11, 2),
        memos=("Vacuum and carpet extractor parts, PO {po}",),
    ),
    Vendor(
        "Crossroads Freight Lines",
        "CFL",
        "Freight and Delivery",
        usd(450),
        usd(1800),
        weight=2,
        memos=("LTL freight from Chicago, PRO {pro}", "Inbound freight, PRO {pro}"),
    ),
    Vendor(
        "Michiana Courier",
        "MCR",
        "Freight and Delivery",
        usd(60),
        usd(280),
        weight=1.5,
        terms=15,
        ref_style="plain",
        memos=("Same-day courier deliveries, {mon}",),
    ),
    Vendor(
        "Lincolnway Fuel Center",
        "",
        "Vehicle Fuel and Maintenance",
        usd(90),
        usd(330),
        kind="expense",
        method="Card",
        weight=3,
        weekend_ok=True,
        memos=("Diesel, delivery truck {truck}", "Fuel, delivery truck {truck}"),
    ),
    Vendor(
        "Tri-County Fleet Parts",
        "",
        "Vehicle Fuel and Maintenance",
        usd(120),
        usd(900),
        kind="expense",
        method="Card",
        memos=(
            "Brake pads for delivery truck {truck}, Operations Manager card",
            "Oil change and filters, truck {truck}",
            "Wiper blades and bulbs, truck {truck}",
        ),
    ),
    Vendor(
        "Bendix Facility Services",
        "BFS",
        "Repairs and Maintenance",
        usd(140),
        usd(650),
        memos=("Dock door repair", "Warehouse lighting repair", "Plumbing repair, restroom"),
    ),
    Vendor(
        "Allpoint Forklift Service",
        "AFS",
        "Repairs and Maintenance",
        usd(180),
        usd(700),
        ref_style="plain",
        memos=("Forklift service, unit {truck}", "Forklift tire replacement"),
    ),
    Vendor(
        "Paperclip Office Supply",
        "",
        "Office Supplies",
        usd(25),
        usd(220),
        kind="expense",
        method="Card",
        memos=("Printer paper and toner", "Labels and folders"),
    ),
    Vendor(
        "Bulk Breakroom Co.",
        "",
        "Office Supplies",
        usd(40),
        usd(180),
        kind="expense",
        method="Card",
        memos=("Breakroom coffee and supplies",),
    ),
    Vendor(
        "Riverbank Print and Signs",
        "RPS",
        "Marketing",
        usd(180),
        usd(950),
        memos=("Catalog printing", "Trade show banners", "Truck decals and flyers"),
    ),
    Vendor(
        "Michiana Business Journal",
        "MBJ",
        "Marketing",
        usd(300),
        usd(750),
        round_amounts=True,
        ref_style="plain",
        memos=("Print ad, {mon} issue",),
    ),
    Vendor(
        "Searchlight Digital",
        "",
        "Marketing",
        usd(150),
        usd(600),
        kind="expense",
        method="Card",
        start=date(2026, 4, 6),
        memos=("Online ads, {mon}",),
    ),
    Vendor(
        "Bremen Street Law",
        "BSL",
        "Professional Fees",
        usd(300),
        usd(900),
        weight=0.6,
        round_amounts=True,
        memos=("Contract review, {mon}", "Lease review, {mon}"),
    ),
)

# Recurring vendors: one transaction a month on a fixed schedule.
RENT = Vendor("Lakeshore Property Group", "LPG", "Rent", usd(12500), usd(12500), round_amounts=True)
POWER = Vendor("Michiana Power and Gas", "MPG", "Utilities", usd(1150), usd(2050), terms=21)
WATER = Vendor(
    "South Bend Water Works",
    "SBW",
    "Utilities",
    usd(180),
    usd(320),
    method="Check",
    terms=21,
    ref_style="plain",
)
INTERNET = Vendor(
    "Hoosier Fiber Internet",
    "",
    "Utilities",
    usd(289.99),
    usd(289.99),
    kind="expense",
    method="Card",
    weekend_ok=True,
)
RETAINER = Vendor(
    "Hartwell & Associates CPAs",
    "HAC",
    "Professional Fees",
    usd(1250),
    usd(1250),
    round_amounts=True,
    terms=15,
)
INSURER = Vendor(
    "Great Lakes Mutual Insurance",
    "GLM",
    "Insurance",
    usd(18600),
    usd(18600),
    round_amounts=True,
    terms=14,
    ref_style="plain",
)
PAYROLL = Vendor("QuickBooks Payroll", "", "Payroll", 0, 0, kind="expense", method="ACH")

# (vendor, day of month charged)
SUBSCRIPTIONS = (
    (
        Vendor(
            "LedgerCloud Online",
            "",
            "Software Subscriptions",
            usd(275),
            usd(275),
            kind="expense",
            method="Card",
            weekend_ok=True,
        ),
        3,
    ),
    (
        Vendor(
            "Northwind Office Cloud",
            "",
            "Software Subscriptions",
            usd(264),
            usd(264),
            kind="expense",
            method="Card",
            weekend_ok=True,
        ),
        7,
    ),
    (
        Vendor(
            "RouteWise Dispatch",
            "",
            "Software Subscriptions",
            usd(189),
            usd(189),
            kind="expense",
            method="Card",
            weekend_ok=True,
        ),
        14,
    ),
    (
        Vendor(
            "Shieldline Security",
            "",
            "Software Subscriptions",
            usd(79.99),
            usd(79.99),
            kind="expense",
            method="Card",
            weekend_ok=True,
        ),
        21,
    ),
    (
        Vendor(
            "DocuVault Storage",
            "",
            "Software Subscriptions",
            usd(129),
            usd(129),
            kind="expense",
            method="Card",
            weekend_ok=True,
        ),
        26,
    ),
)

# One-off suppliers for the "new vendor, large first payment" anomaly.
NEW_VENDOR_NAMES = (
    ("Apex Industrial Wholesale", "AIW"),
    ("Cardinal Equipment Brokers", "CEB"),
    ("Harbor Point Distributors", "HPD"),
    ("Granite Ridge Supply", "GRS"),
    ("Meridian Trade Partners", "MTP"),
    ("Silverline Sanitation Wholesale", "SSW"),
    ("Northgate Commercial Supply", "NCS"),
    ("Pinnacle Facility Goods", "PFG"),
    ("Bluewater Import Co.", "BIC"),
    ("Copperfield Supply Group", "CSG"),
    ("Westfield Jan-San Direct", "WJD"),
    ("Oakline Distribution", "OLD"),
)


@dataclass(frozen=True)
class Customer:
    name: str
    low: int
    high: int
    rate: float  # invoices a month on average
    pay_min: int = 15  # days from invoice to payment
    pay_max: int = 40
    methods: tuple[str | None, ...] = ("ACH", "Check", None)


def _c(name, low, high, rate, slow=False):
    if slow:
        return Customer(name, usd(low), usd(high), rate, 30, 60, ("ACH", "Check"))
    return Customer(name, usd(low), usd(high), rate)


CUSTOMERS = (
    _c("Riverside Unified Schools", 3000, 9500, 2.5, slow=True),
    _c("Northfield Dental Group", 600, 1900, 1.5),
    _c("St. Joseph County Library", 900, 3200, 1.5, slow=True),
    _c("Lakeview Medical Center", 4000, 11000, 2.5, slow=True),
    _c("Mishawaka Office Park", 1200, 3800, 1.5),
    _c("Elkhart Community Schools", 2500, 8000, 2, slow=True),
    _c("Penn-Harris Fitness", 500, 1600, 1.5),
    _c("Cardinal Senior Living", 1800, 5200, 1.5),
    _c("Granger Family Dentistry", 400, 1300, 1.5),
    _c("Notch Hill Apartments", 900, 2800, 1.5),
    _c("Harborline Hotels", 1500, 4800, 1.5),
    _c("Michiana Auto Mall", 700, 2200, 1.5),
    _c("Westbrook Community Church", 300, 900, 1),
    _c("Ironwood Golf Club", 600, 2000, 1),
    _c("Portage Township Offices", 1000, 3500, 1.5, slow=True),
    _c("Ridgecrest Veterinary Clinic", 350, 1100, 1),
    _c("Tri-State Logistics Center", 2200, 6500, 1.5),
    _c("Maplewood Elementary", 800, 2600, 1.5, slow=True),
    _c("Hillcrest Property Management", 1500, 4400, 1.5),
    _c("Sunrise Daycare Centers", 500, 1500, 1.5),
    _c("Fairview Plaza Mall", 2000, 5800, 1.5),
    _c("Oakmont Country Club", 700, 2100, 1),
    _c("Kingsley Law Offices", 300, 950, 1),
    _c("Brookside Assisted Living", 1400, 4100, 1.5),
    _c("Valley Credit Union", 400, 1200, 1),
    _c("Prairie View Restaurant Group", 900, 2700, 1.5),
    _c("Silver Lake Manufacturing", 2500, 7000, 1.5),
    _c("Eastgate Cinemas", 600, 1800, 1),
    _c("Northpointe Business Center", 1100, 3300, 1.5),
    _c("Lincoln Park Recreation", 500, 1700, 1, slow=True),
    _c("Heritage Dental Partners", 450, 1400, 1),
    _c("Union Street Coffee", 200, 600, 1),
    _c("Cedar Ridge University", 3500, 10000, 1.5, slow=True),
    _c("Bayview Regional Hospital", 4500, 12000, 1.5, slow=True),
)
COUNTER_SALES = "Walk-in Counter Sales"

INVOICE_MEMOS = (
    "Paper and janitorial supplies, {mon} order",
    "Floor care and paper supplies, {mon} order",
    "Restroom supplies, {mon} order",
    "Can liners and cleaning chemicals, {mon} order",
)


def all_vendors() -> list[Vendor]:
    return [
        *VARIABLE_VENDORS,
        RENT,
        POWER,
        WATER,
        INTERNET,
        RETAINER,
        INSURER,
        PAYROLL,
        *(v for v, _ in SUBSCRIPTIONS),
    ]


def weekend_ok_vendors() -> set[str]:
    return {v.name for v in all_vendors() if v.weekend_ok}


def round_vendors() -> set[str]:
    return {v.name for v in all_vendors() if v.round_amounts}
