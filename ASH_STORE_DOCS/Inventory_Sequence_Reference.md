# Inventory Sequence Reference

How inventory works in the ASH System, step by step, written so the same design can be rebuilt in or connected to another system. It describes the code as of December 30, 2026.

The diagrams are Mermaid. GitHub draws them automatically; in VS Code, use a Markdown preview with Mermaid support.

## 1. The whole sequence

```mermaid
flowchart LR
    A[Set up lists<br/>category, brand, supplier, location] --> B[Register product<br/>single or variations]
    B --> C[Receive stock<br/>creates a batch]
    C --> D[Print labels<br/>per batch]
    D --> E[Sell<br/>oldest batch first]
    E --> F[Void, return<br/>or exchange]
    F -->|good items| C2[Back into the<br/>original batch]
    E --> G[Low stock alert]
    G -->|reorder| C
    B --> T[Trash]
    T -->|restore| B
    T -->|no records| X[Deleted permanently]
```

Registering a product never adds stock. Stock only enters through **Receive stock**, or comes back through a void or return.

## 2. Rules to keep in any system

1. **One delivery is one batch.** A batch keeps its own cost, supplier, date, expiry and location.
2. **Oldest stock leaves first (FIFO).** The order is date received, then time recorded, then ID.
3. **Stock on hand is the sum of what remains in the batches.** It is stored on the product for speed, recalculated after every movement, and never typed in.
4. **One module changes stock.** Pages and other modules call it; none of them edits quantities.
5. **All or nothing.** Stock, sale, accounting entry and log are saved in one database transaction. If one fails, none is saved.
6. **Lock before reading.** The product row is locked first, so two cashiers can't sell the same last unit. A sale locks its products in ID order to avoid deadlocks.
7. **The server decides the price.** The browser sends only product IDs and quantities.
8. **Every movement is logged**, with who, when, and the quantity before and after. Log rows are never edited or deleted.
9. **Sale lines keep copies** of the name, SKU, price and cost, so old receipts don't change when a product does.

## 3. Main data

```mermaid
erDiagram
    MAIN_PRODUCT |o--o{ PRODUCT : "has variations"
    CATEGORY ||--o{ PRODUCT : groups
    PRODUCT ||--o{ STOCK_BATCH : "received as"
    SUPPLIER |o--o{ STOCK_BATCH : delivers
    LOCATION |o--o{ STOCK_BATCH : stores
    STOCK_BATCH ||--o{ BATCH_CONSUMPTION : "used by"
    SALE ||--|{ SALE_ITEM : contains
    PRODUCT ||--o{ SALE_ITEM : "sold as"
    SALE ||--o{ SALE_RETURN : "voided or returned"
    PRODUCT |o--o{ ACTIVITY_LOG : "logged in"
```

| Record | Purpose | Key fields |
|---|---|---|
| Main product (`ProductVariationGroup`) | Shared name and pictures of variations | name |
| `Product` | One sellable item; each variation is a full product | sku, barcode_number, selling_price, quantity_on_hand, reorder_level, is_active, deleted_at |
| `StockBatch` | One delivery | batch_number, quantity_received, quantity_remaining, unit_cost, date_received, expiry_date, location |
| `BatchConsumption` | Units taken from one batch by one movement | batch, quantity, unit_cost, movement_type, reference, quantity_returned |
| `InventoryActivityLog` | Audit trail | action, user, quantity_before, quantity_changed, quantity_after, reference_id |

`BatchConsumption.reference` is the receipt number. This is how a return finds the exact batches a sale used.

**Number formats**

| Number | Format | Example |
|---|---|---|
| SKU, when left blank | CATEGORY-BRAND-00000 | `BOLT-BOS-00001` |
| Barcode, when left blank | Same as the SKU | `BOLT-BOS-00001` |
| Batch | BATCH-date received-sequence | `BATCH-20261230-000001` |
| Receipt | OR-date-sale ID | `OR-20261230-000042` |
| Void / return | VD- or RT-date-ID | `RT-20261230-000007` |

## 4. Register a product

```mermaid
sequenceDiagram
    actor U as Inventory staff
    participant P as Product page
    participant S as Product service
    participant DB as Database
    U->>P: Enter name, category, brand
    P->>S: Is this name already registered?
    S-->>P: Warn and show the existing product
    U->>P: Enter price, specs and pictures<br/>(per variation if there are several)
    P->>S: Save
    S->>S: Check duplicates, SKU, barcode, part number
    alt Something is already used
        S-->>U: Show the error, nothing saved
    else All good
        S->>S: Fill in a blank SKU and barcode
        S->>DB: Save product(s), price history, activity log
        S-->>U: Registered with 0 stock
    end
```

- The same name, category and brand can't be registered twice. A different country or manufacturer is added as a **variation**.
- A variation is identified by its name, country and manufacturer together.
- The codes of products in the Trash stay reserved.

## 5. Receive stock

```mermaid
sequenceDiagram
    actor U as Inventory staff
    participant F as Stock service
    participant DB as Database
    participant A as Accounting
    participant N as Notifications
    U->>F: Quantity, unit cost, date, supplier, location, payment terms
    F->>F: Check the quantity, cost and dates
    rect rgb(235, 243, 255)
    Note over F,N: One transaction
    F->>DB: Lock the product
    F->>F: Is the selling price higher than the unit cost?
    F->>DB: Create the batch (remaining = received)
    F->>DB: Recalculate stock on hand
    F->>DB: Log STOCK_ADDED
    F->>A: Post the receipt
    F->>N: Stock received, cost and expiry alerts
    end
    F-->>U: Batch number
```

It is refused when:

- the quantity is zero or less, or the cost is negative;
- the date received is in the future, or the expiry date is before it;
- the selling price is not higher than the unit cost;
- it is received on account without a supplier.

## 6. Print labels

1. Labels are printed from a batch, one per unit received at most.
2. The first print fixes the selling price on that batch, so all its stickers match.
3. A reprint needs its own permission and a reason, and is limited to the units still in stock.
4. If a scanned sticker's price is out of date, the POS warns the cashier.

## 7. Sell

```mermaid
sequenceDiagram
    actor C as Cashier
    participant S as Sales service
    participant F as Stock service
    participant DB as Database
    participant A as Accounting
    participant N as Notifications
    C->>S: Product IDs, quantities, payment
    rect rgb(235, 243, 255)
    Note over S,N: One transaction
    S->>DB: Lock the products in ID order
    S->>S: Check active, price, stock, discount, payment
    S->>DB: Create the sale and receipt number
    loop Each item
        S->>F: Take out the quantity (SALE, receipt number)
        F->>DB: Lock the batches, oldest first
        loop Until the quantity is filled
            F->>DB: Reduce the batch, save a consumption row
        end
        F->>DB: Recalculate stock on hand, log STOCK_DEDUCTED
        F->>N: Low stock or out of stock, if reached
        F-->>S: FIFO cost
        S->>DB: Save the sale line with price and cost
    end
    S->>A: Post the sale and its cost
    S->>N: Sale completed
    end
    S-->>C: Receipt
```

**FIFO example.** A customer buys 7 units:

| Batch | Remaining before | Unit cost | Taken | Remaining after | Cost |
|---|---|---|---|---|---|
| Dec 1 | 5 | ₱40 | 5 | 0 | ₱200 |
| Dec 15 | 10 | ₱45 | 2 | 8 | ₱90 |
| **Total** | **15** | | **7** | **8** | **₱290** |

If there is not enough stock, the whole sale is refused.

**Shop orders.** An order from the public Shop page **does not reserve stock**. Stock and price are checked again when the cashier completes the sale. Orders left unpaid expire after their day.

## 8. Void, return and exchange

```mermaid
sequenceDiagram
    actor C as Cashier
    participant R as Returns service
    participant F as Stock service
    participant DB as Database
    participant A as Accounting
    C->>R: Receipt, items, reason
    rect rgb(235, 243, 255)
    Note over R,A: One transaction
    R->>DB: Lock the sale, check what can still be returned
    R->>F: Return the quantity under this receipt number
    F->>DB: Find the batches this sale used
    alt Good item
        F->>DB: Add the units back to those batches
    else Damaged item
        F->>F: Leave the stock as it is
    end
    F->>DB: Recalculate stock on hand, log CUSTOMER_RETURN
    F-->>R: Original cost
    opt Exchange
        R->>F: Take out the replacement (FIFO)
    end
    R->>A: Reverse the sale (void) or post the return
    end
    R-->>C: Void or return number
```

| | Void | Return or exchange |
|---|---|---|
| When | Same day, before the cashier's drawer is closed | Any time |
| What | The whole sale | Chosen items and quantities |
| Stock | Everything goes back | Good items go back; damaged items don't |
| Limit | Not after a return on the same sale | Never more than was sold |

## 9. Delete, restore, delete permanently

```mermaid
stateDiagram-v2
    [*] --> Active: Register
    Active --> Inactive: Deactivate
    Inactive --> Active: Activate
    Active --> Trash: Delete
    Inactive --> Trash: Delete
    Trash --> Active: Restore (was active)
    Trash --> Inactive: Restore (was inactive)
    Trash --> [*]: Delete permanently (no records)
```

- A product in the Trash is hidden and can't be sold. Its batches, sales and accounting entries stay.
- It can't be restored if the same product was registered again.
- It can't be deleted permanently if it has batches, sales, returns or shop orders.

## 10. Accounting entries

| Movement | Debit | Credit |
|---|---|---|
| Receive, paid now | Inventory | Cash on Hand |
| Receive, on account | Inventory | Accounts Payable |
| Sale: money | Payment account, Sales Discounts | Sales Revenue, Output VAT |
| Sale: cost | Cost of Goods Sold | Inventory |
| Return: money | Sales Returns, Output VAT | Refund account |
| Return: good item | Inventory | Cost of Goods Sold |
| Return: damaged item | Inventory Loss | Cost of Goods Sold |
| Void | The sale's own entry, reversed | |
| Damaged, expired or adjusted stock* | Inventory Loss | Inventory |
| Returned to supplier* | Accounts Payable | Inventory |

Costs always use the batch cost. Output VAT applies only when the store is VAT registered.

\* The stock service supports these movements, but **no page in the ASH System uses them yet** (see section 13).

## 11. Alerts

| Alert | When |
|---|---|
| Low stock | Stock drops to the reorder level or below |
| Out of stock | Stock reaches 0 |
| Expiring | A batch with stock left expires within 30 days, and again once expired |
| Cost went up | A delivery costs more than the previous one |
| Low margin | The margin is below the set limit (10% by default) |

Suggested order = the larger of (2 × reorder level) or (units sold in the last 30 days), minus stock on hand, and at least 1.

## 12. Who can do what

These are the default permissions. Administrators can do everything, and can change most of these for other roles.

| Action | Default role |
|---|---|
| Register, edit, receive stock, move to Trash | Inventory In-Charge |
| Restore from Trash | Inventory In-Charge, Owner |
| Delete permanently | Owner (fixed) |
| Reprint labels | Owner |
| Sell, void, return | Cashier |
| View the activity log | Owner, CEO |

## 13. Notes for another system

**To rebuild it,** build in this order: lists, products, batches and the stock service, activity log, sales, returns, accounting, alerts. Test these cases first:

- a sale that uses two batches;
- two sales of the last unit at the same time;
- a return that goes back to its original batches;
- a failure halfway through a sale, which must leave nothing changed.

**To connect to it,** note that the ASH System has no public API for inventory. An integration should add one that calls the functions below. **Never write to the stock tables directly**: this skips the locks, the log and the accounting.

| Function | Use |
|---|---|
| `receive_stock` | Add a delivery |
| `consume_stock_fifo` | Take stock out, oldest batch first |
| `consume_from_batch` | Take damaged, expired or supplier-return stock from one batch |
| `return_sold_stock` | Put back sold items; the caller posts the accounting |
| `create_sale` | Complete a sale: stock, receipt and accounting |
| `void_sale`, `process_return` | Cancel a sale, or return and exchange items |

Don't call `consume_stock_fifo` directly for a sale. Use `create_sale`, which also saves the receipt and the accounting.

**Not available yet:** a page for stock adjustments (after a physical count), damaged or expired stock, and returns to suppliers; and transfers of stock between locations.

**Where the code is**

| Part | File |
|---|---|
| Stock service | `apps/inventory/stock_fifo.py` |
| Product rules, SKU, activity log | `apps/inventory/services.py` |
| Data models | `apps/inventory/models.py` |
| Trash | `apps/inventory/trash.py` |
| Labels | `apps/inventory/label_printing.py` |
| Low stock | `apps/inventory/low_stock.py` |
| Sales | `apps/sales/services.py` |
| Voids and returns | `apps/sales/returns.py` |
| Shop orders | `apps/sales/counter_orders.py` |
| Accounting entries | `apps/accounting/services.py` |
| Alerts | `apps/notifications/services.py` |
