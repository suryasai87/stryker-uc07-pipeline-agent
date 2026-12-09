"""Descriptions (Unity Catalog COMMENTs) for the silver / gold tables the migrated SQL creates.

``scripts/build_estate.py`` applies them after running ``migrated/*.sql``; the app's synthetic fallback and the
data-model endpoint use the same text, so the ER explorer and Unity Catalog say the same thing.
"""
from __future__ import annotations

# table -> (layer, project, artifact id, table comment, {column: comment})
MIGRATED_TABLES: dict[str, tuple[str, str, str, str, dict[str, str]]] = {
    "silver_customer": ("silver", "O2C", "ART-DBX-001",
        "Cleansed SAP customer master, one row per CDC change (migrated from the cleanse step of m_O2C_W_CUSTOMER_D).",
        {"customer_number": "Customer number, trimmed (natural key)", "customer_name": "Customer name in initial caps",
         "country_code": "ISO country code, upper case", "region_code": "Region / state, NA when missing",
         "account_group": "SAP account group", "sales_org": "Sales organisation",
         "valid_from": "When this version of the customer landed (CDC ingest time)"}),
    "silver_sales_order_line": ("silver", "O2C", "ART-DBX-001",
        "Sales order items joined to their header (migrated from SQ_VBAK_VBAP of m_O2C_W_SALES_ORDER_F).",
        {"order_number": "Sales document number", "line_number": "Item number", "order_type": "ZOR order, ZRE return",
         "order_date": "Order creation date", "customer_number": "Sold-to customer number, trimmed",
         "material_number": "Material number", "plant_code": "Delivering plant", "quantity": "Order quantity (unsigned)",
         "net_value": "Net value in document currency (unsigned)", "currency_code": "Document currency",
         "rejection_status": "Header rejection status (C = cancelled)", "rejection_reason": "Item rejection reason",
         "ingested_at": "CDC ingest time of the item version"}),
    "gold_customer_dim": ("gold", "O2C", "ART-DBX-001",
        "Conformed customer dimension (replaces Oracle W_CUSTOMER_D). Consumed by Customer 360, bookings and backlog.",
        {"customer_key": "Surrogate key (row number)", "customer_number": "Customer number (natural key)",
         "customer_name": "Customer name", "country_code": "Country", "region_code": "Region / state",
         "account_group": "Account group", "sales_org": "Sales organisation", "valid_from": "Version timestamp"}),
    "gold_sales_order_fact": ("gold", "O2C", "ART-DBX-001",
        "Sales order line fact in document currency and USD (replaces Oracle W_SALES_ORDER_F). Feeds bookings, backlog and the AR-to-GL tie-out.",
        {"order_line_key": "Surrogate key (row number)", "order_number": "Sales document number", "line_number": "Item number",
         "order_date": "Order date", "customer_key": "Customer surrogate key from gold_customer_dim",
         "customer_number": "Customer number", "material_number": "Material number", "plant_code": "Delivering plant",
         "quantity": "Quantity, negative for returns", "net_value_doc": "Net value in document currency, negative for returns",
         "currency_code": "Document currency", "net_value_usd": "Net value in USD at the order-date daily rate",
         "order_type": "ZOR order, ZRE return", "is_return": "Y for returns"}),
    "silver_batch_stock": ("silver", "INV", "ART-DBX-002",
        "Batch stock per plant / storage location with the material type (migrated from JNR_STOCK_MATERIAL).",
        {"plant_code": "Plant", "material_number": "Material number", "storage_location": "Storage location",
         "batch_number": "Batch", "unrestricted_qty": "Unrestricted-use stock", "blocked_qty": "Blocked stock",
         "qi_qty": "Quality-inspection stock", "material_type": "SAP material type", "snapshot_date": "Snapshot business date"}),
    "gold_inventory_daily": ("gold", "INV", "ART-DBX-002",
        "Daily on-hand per plant / material / storage location (replaces Oracle W_INVENTORY_DAILY_F). Feeds Inventory Health and days of supply.",
        {"snapshot_date": "Snapshot business date", "plant_code": "Plant", "material_number": "Material number",
         "storage_location": "Storage location", "unrestricted_qty": "Unrestricted stock", "blocked_qty": "Blocked stock",
         "qi_qty": "Quality-inspection stock", "nettable_qty": "Nettable stock for MRP (unrestricted + quality inspection)"}),
    "silver_gl_line": ("silver", "FGL", "ART-DBX-003",
        "Signed accounting lines in local currency (migrated from EXP_SIGNED_AMOUNTS of m_FGL_W_GL_BALANCE_F).",
        {"company_code": "Company code", "document_number": "Accounting document", "fiscal_year": "Fiscal year",
         "line_item": "Line item", "posting_date": "Posting date", "fiscal_period": "Fiscal period", "gl_account": "G/L account",
         "dc_indicator": "S debit, H credit", "amount_lc": "Signed amount in local currency", "local_currency": "Local currency",
         "customer_number": "Customer on AR / revenue lines"}),
    "gold_gl_balance": ("gold", "FGL", "ART-DBX-003",
        "Monthly GL balance per company code and account in local currency and USD (replaces Oracle W_GL_BALANCE_F). Feeds the P&L and the tie-out.",
        {"company_code": "Company code", "fiscal_year": "Fiscal year", "fiscal_period": "Fiscal period", "gl_account": "G/L account",
         "balance_lc": "Signed balance in local currency", "balance_usd": "Signed balance in USD",
         "line_count": "Number of posted lines"}),
}

LINEAGE_TABLES = {
    "uc_table_lineage": "Snapshot of system.access.table_lineage for this schema (written by the lineage-sync job, deduplicated, latest event per edge).",
    "uc_column_lineage": "Snapshot of system.access.column_lineage for this schema (written by the lineage-sync job, deduplicated, latest event per edge).",
}

# Declared grain (natural key) of every migrated table, from the migration design of each pipeline.
MIGRATED_GRAIN: dict[str, list[str]] = {
    "silver_customer": ["customer_number"],
    "silver_sales_order_line": ["order_number", "line_number"],
    "gold_customer_dim": ["customer_number"],
    "gold_sales_order_fact": ["order_number", "line_number"],
    "silver_batch_stock": ["snapshot_date", "plant_code", "material_number", "storage_location", "batch_number"],
    "gold_inventory_daily": ["snapshot_date", "plant_code", "material_number", "storage_location"],
    "silver_gl_line": ["company_code", "document_number", "fiscal_year", "line_item"],
    "gold_gl_balance": ["company_code", "fiscal_year", "fiscal_period", "gl_account"],
}
