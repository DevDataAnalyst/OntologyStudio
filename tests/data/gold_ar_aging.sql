CREATE OR REPLACE TABLE cnfinance.gold.ar_aging
AS
SELECT MAX(i.snapshot_date) AS snapshot_date, cu.customer_id, cu.customer_name, cu.industry, cu.is_key_account,
       cu.payment_terms_days, cu.credit_limit,
       COUNT(*) AS open_invoice_count, SUM(i.open_amount) AS ar_open_balance,
       COALESCE(SUM(i.open_amount) FILTER (WHERE i.aging_bucket = 'Current'), 0) AS ar_current_balance,
       COALESCE(SUM(i.open_amount) FILTER (WHERE i.aging_bucket = '1-30 days'), 0) AS ar_past_due_1_30,
       COALESCE(SUM(i.open_amount) FILTER (WHERE i.aging_bucket = '31-60 days'), 0) AS ar_past_due_31_60,
       COALESCE(SUM(i.open_amount) FILTER (WHERE i.aging_bucket = '61-90 days'), 0) AS ar_past_due_61_90,
       COALESCE(SUM(i.open_amount) FILTER (WHERE i.aging_bucket = 'Over 90 days'), 0) AS ar_past_due_over_90,
       COALESCE(SUM(i.open_amount) FILTER (WHERE i.days_past_due > 0), 0) AS ar_overdue_balance,
       CAST(COALESCE(SUM(i.open_amount) FILTER (WHERE i.days_past_due > 0), 0) / NULLIF(SUM(i.open_amount), 0)
            AS DECIMAL(9,4)) AS ar_overdue_share,
       COALESCE(SUM(i.open_amount) FILTER (WHERE i.is_disputed), 0) AS ar_disputed_balance,
       CAST(SUM(i.open_amount) / NULLIF(cu.credit_limit, 0) AS DECIMAL(9,4)) AS credit_utilisation,
       MIN(i.invoice_date) AS oldest_open_invoice_date, MAX(i.days_past_due) AS max_days_past_due
FROM cnfinance.silver.ar_invoices i JOIN cnfinance.silver.customers cu ON i.customer_id = cu.customer_id
WHERE i.open_amount > 0
GROUP BY cu.customer_id, cu.customer_name, cu.industry, cu.is_key_account, cu.payment_terms_days, cu.credit_limit