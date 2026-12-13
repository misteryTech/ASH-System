"""The system's version and release notes, shown to Administrators only
(footer and Administration -> System Version).

When you release changes, add a new entry at the TOP of RELEASES; the first
entry is the current version. Use MAJOR.MINOR.PATCH: raise PATCH for fixes,
MINOR for new features, MAJOR for big changes.
"""

RELEASES = [
    {
        "version": "2.0.0",
        "date": "2026-12-13",
        "title": "Point of Sale, accounting and the public Shop",
        "changes": [
            "Point of Sale with discounts, store credit, VIP customers and keyboard shortcuts.",
            "Roles and permissions, including the CEO role and per-role permission settings.",
            "Accounting module, with the Customer Credit report.",
            "Customer logs, demo customers and store-credit payment history.",
            "Credit-limit requests: cashiers request them, the Owner or Accounting approves.",
            "Public Shop front page with banners, brands, pages and accepted payments.",
            "Counter orders: printable order slips with barcodes, live status and cashier alerts.",
            "Queue display board with waiting-area videos, and a staff Queue Dashboard.",
            "Other devices on the network can open only the Shop and the queue board.",
            "Shop QR code generator with a printable poster.",
        ],
    },
    {
        "version": "1.3.0",
        "date": "2026-11-12",
        "title": "Stock batches, cost monitor and password requests",
        "changes": [
            "Incoming stock list, stock batch details and the cost monitor.",
            "Password reset requests that Administrators approve.",
            "Notifications page and updated dashboards.",
        ],
    },
    {
        "version": "1.2.0",
        "date": "2026-09-22",
        "title": "Session and security settings",
        "changes": [
            "One active login per user.",
            "Stricter settings and server start-up script.",
            "Product registration guide.",
        ],
    },
    {
        "version": "1.1.0",
        "date": "2026-09-03",
        "title": "Inventory activity and barcodes",
        "changes": [
            "Inventory activity log and stock tracking.",
            "Barcode print options.",
            "Revised dashboards.",
        ],
    },
    {
        "version": "1.0.0",
        "date": "2026-08-23",
        "title": "First release",
        "changes": ["User accounts, products and inventory."],
    },
]

VERSION = RELEASES[0]["version"]
