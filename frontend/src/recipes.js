export const WORKFLOW_RECIPES = [
  {
    id: "large-receipt-approval-and-save",
    label: "Large receipt approval + auto-save small receipts",
    name: "receipt-approval-and-save",
    description:
      "Receipts above 100000 require manager approval; all other receipts are saved idempotently to PostgreSQL.",
    definition: {
      rules: [
        {
          name: "needs_approval",
          condition: { field: "total", op: "gt", value: 100000 },
        },
        {
          name: "auto_save",
          condition: {
            not: { field: "total", op: "gt", value: 100000 },
          },
        },
      ],
      steps: [
        { key: "validate_receipt", type: "task" },
        {
          key: "manager_approval",
          type: "approval",
          rule: "needs_approval",
          config: {
            to: "manager@example.com",
            subject: "Approve receipt {{receipt_id}} from {{vendor}} ({{total}} {{currency}})",
            body: "Receipt {{receipt_id}} dated {{date}} from {{vendor}} totals {{total}} {{currency}} ({{item_count}} items) and needs your review.",
            expires_minutes: 60,
          },
        },
        {
          key: "save_receipt_to_db",
          type: "database",
          rule: "auto_save",
          config: {
            query:
              "INSERT INTO receipts (receipt_id, source, total, subtotal, tax, item_count, raw_fields) VALUES (:receipt_id, :source, :total, :subtotal, :tax, :item_count, CAST(:raw_fields AS jsonb)) ON CONFLICT (receipt_id) DO NOTHING",
            params: {
              receipt_id: "{{receipt_id}}",
              source: "{{source}}",
              total: "{{total}}",
              subtotal: "{{subtotal}}",
              tax: "{{tax}}",
              item_count: "{{item_count}}",
              raw_fields: "{{raw_json}}",
            },
          },
        },
      ],
    },
  },
  {
    id: "auto-save-small-receipts",
    label: "Auto-save small receipts only (<= 100000)",
    name: "auto-save-small-receipts",
    description: "Validates and saves receipts with total <= 100000 directly into PostgreSQL.",
    definition: {
      rules: [
        {
          name: "small_receipt",
          condition: { field: "total", op: "lte", value: 100000 },
        },
      ],
      steps: [
        { key: "validate_receipt", type: "task" },
        {
          key: "save_receipt_to_db",
          type: "database",
          rule: "small_receipt",
          config: {
            query:
              "INSERT INTO receipts (receipt_id, source, total, subtotal, tax, item_count, raw_fields) VALUES (:receipt_id, :source, :total, :subtotal, :tax, :item_count, CAST(:raw_fields AS jsonb)) ON CONFLICT (receipt_id) DO NOTHING",
            params: {
              receipt_id: "{{receipt_id}}",
              source: "{{source}}",
              total: "{{total}}",
              subtotal: "{{subtotal}}",
              tax: "{{tax}}",
              item_count: "{{item_count}}",
              raw_fields: "{{raw_json}}",
            },
          },
        },
      ],
    },
  },
  {
    id: "high-value-email-alert",
    label: "High-value SMTP email alert",
    name: "high-value-email-alert",
    description: "Emails finance when a receipt total exceeds 100000.",
    definition: {
      rules: [
        {
          name: "high_value",
          condition: { field: "total", op: "gt", value: 100000 },
        },
      ],
      steps: [
        { key: "validate_receipt", type: "task" },
        {
          key: "notify_finance",
          type: "smtp",
          rule: "high_value",
          config: {
            to: "finance@example.com",
            subject: "High-value receipt {{receipt_id}} ({{total}} {{currency}})",
            body: "Receipt {{receipt_id}} from {{vendor}} totaled {{total}} {{currency}}.",
          },
        },
      ],
    },
  },
  {
    id: "health-check-db-query",
    label: "Simple task + active workflows query",
    name: "active-workflows-report",
    description: "Runs a basic task followed by a read-only PostgreSQL query.",
    definition: {
      steps: [
        { key: "start_check", type: "task" },
        {
          key: "query_active_workflows",
          type: "database",
          config: {
            query: "SELECT name, version, is_active FROM workflows WHERE is_active = :active",
            params: { active: true },
            max_rows: 20,
          },
        },
      ],
    },
  },
];

export function buildDefaultRunPayload(kind = "large") {
  const uniqueId = `UI-${Date.now()}`;
  const isSmall = kind === "small";
  const subtotal = isSmall ? 35000 : 120000;
  const tax = isSmall ? 3500 : 12000;
  const total = subtotal + tax;
  const vendor = isSmall ? "Kopi Kenangan" : "Acme Supplies";
  const itemCount = isSmall ? 1 : 2;
  return JSON.stringify(
    {
      receipt_id: uniqueId,
      source: "admin_ui",
      vendor,
      date: new Date().toISOString().slice(0, 10),
      currency: "IDR",
      subtotal,
      tax,
      total,
      item_count: itemCount,
      raw_json: JSON.stringify({ vendor, total }),
    },
    null,
    2
  );
}

export const DEFAULT_RUN_PAYLOAD = buildDefaultRunPayload("large");
