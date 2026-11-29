CREATE OR REPLACE TABLE cnfinance.gold.kpi_summary
AS
WITH gl AS (
  SELECT fiscal_year, COUNT(DISTINCT period_id) AS months_covered, SUM(revenue_amount) AS total_revenues,
         SUM(revenue_amount) FILTER (WHERE account_number BETWEEN 4500 AND 4999) AS other_revenues,
         SUM(expense_amount) AS operating_expenses,
         SUM(expense_amount) FILTER (WHERE account_number BETWEEN 5000 AND 5099) AS labour_and_fringe_benefits,
         SUM(expense_amount) FILTER (WHERE account_number BETWEEN 5100 AND 5199) AS purchased_services_and_material,
         SUM(expense_amount) FILTER (WHERE account_number BETWEEN 5200 AND 5299) AS fuel_expense,
         SUM(expense_amount) FILTER (WHERE account_number BETWEEN 5300 AND 5399) AS depreciation_and_amortization,
         SUM(expense_amount) FILTER (WHERE account_number BETWEEN 5400 AND 5499) AS equipment_rents,
         SUM(expense_amount) FILTER (WHERE account_number BETWEEN 5500 AND 5599) AS casualty_and_other
  FROM cnfinance.silver.gl_journal_lines GROUP BY fiscal_year),
fr AS (SELECT fiscal_year,
         SUM(linehaul_revenue) AS linehaul_revenues, SUM(fuel_surcharge_revenue) AS fuel_surcharge_revenues,
         SUM(accessorial_revenue) AS accessorial_revenues, SUM(line_revenue) AS freight_revenues,
         SUM(carloads) AS total_carloads, SUM(net_tons) AS total_net_tons,
         SUM(revenue_ton_miles) AS total_revenue_ton_miles, COUNT(DISTINCT customer_id) AS active_customers
  FROM cnfinance.silver.freight_billing GROUP BY fiscal_year),
b AS (SELECT fiscal_year, SUM(revenue_budget) AS budget_revenues, SUM(expense_budget) AS budget_operating_expenses
      FROM cnfinance.silver.budget_lines GROUP BY fiscal_year),
bal AS (
  SELECT y.fiscal_year,
         SUM(l.debit_amount - l.credit_amount) FILTER (WHERE l.account_number = 1200) AS accounts_receivable_balance,
         SUM(l.credit_amount - l.debit_amount) FILTER (WHERE l.account_number = 2010) AS accounts_payable_balance
  FROM (SELECT DISTINCT fiscal_year FROM cnfinance.silver.fiscal_periods) y
  JOIN cnfinance.silver.gl_journal_lines l ON l.fiscal_year <= y.fiscal_year
  GROUP BY y.fiscal_year),
ap AS (SELECT fiscal_year, SUM(invoice_amount) AS ap_invoiced_amount FROM cnfinance.silver.ap_invoices GROUP BY fiscal_year),
d AS (SELECT fiscal_year, SUM(days_in_period) AS days_in_year FROM cnfinance.silver.fiscal_periods GROUP BY fiscal_year)
SELECT gl.fiscal_year, gl.months_covered,
       gl.total_revenues, fr.freight_revenues, fr.linehaul_revenues, fr.fuel_surcharge_revenues,
       fr.accessorial_revenues, gl.other_revenues,
       gl.operating_expenses, gl.labour_and_fringe_benefits, gl.purchased_services_and_material, gl.fuel_expense, gl.depreciation_and_amortization, gl.equipment_rents, gl.casualty_and_other,
       gl.total_revenues - gl.operating_expenses AS operating_income,
       CAST(gl.operating_expenses / NULLIF(gl.total_revenues, 0) AS DECIMAL(9,4)) AS operating_ratio,
       CAST(gl.operating_expenses / NULLIF(gl.total_revenues, 0)
            - LAG(gl.operating_expenses / NULLIF(gl.total_revenues, 0)) OVER (ORDER BY gl.fiscal_year)
            AS DECIMAL(9,4)) AS operating_ratio_yoy_change,
       CAST((gl.total_revenues - LAG(gl.total_revenues) OVER (ORDER BY gl.fiscal_year)) / NULLIF(LAG(gl.total_revenues) OVER (ORDER BY gl.fiscal_year), 0) AS DECIMAL(9,4)) AS total_revenues_yoy_growth,
       CAST((gl.operating_expenses - LAG(gl.operating_expenses) OVER (ORDER BY gl.fiscal_year)) / NULLIF(LAG(gl.operating_expenses) OVER (ORDER BY gl.fiscal_year), 0) AS DECIMAL(9,4)) AS operating_expenses_yoy_growth,
       fr.total_carloads, fr.total_net_tons, fr.total_revenue_ton_miles,
       CAST(fr.freight_revenues / NULLIF(fr.total_carloads, 0) AS DECIMAL(18,2)) AS revenue_per_carload,
       CAST(100 * fr.freight_revenues / NULLIF(fr.total_revenue_ton_miles, 0) AS DECIMAL(9,3)) AS revenue_per_rtm_cents,
       CAST(1.0 * fr.total_revenue_ton_miles / NULLIF(fr.total_net_tons, 0) AS DECIMAL(9,1)) AS average_length_of_haul,
       CAST(fr.fuel_surcharge_revenues / NULLIF(gl.fuel_expense, 0) AS DECIMAL(9,4)) AS fuel_surcharge_recovery_rate,
       fr.active_customers,
       CAST(fr.freight_revenues / NULLIF(fr.active_customers, 0) AS DECIMAL(18,2)) AS revenue_per_customer,
       b.budget_revenues, gl.total_revenues - b.budget_revenues AS revenue_variance,
       CAST((gl.total_revenues - b.budget_revenues) / NULLIF(b.budget_revenues, 0) AS DECIMAL(9,4)) AS revenue_variance_pct,
       b.budget_operating_expenses, gl.operating_expenses - b.budget_operating_expenses AS opex_variance,
       CAST((gl.operating_expenses - b.budget_operating_expenses) / NULLIF(b.budget_operating_expenses, 0)
            AS DECIMAL(9,4)) AS opex_variance_pct,
       CAST(b.budget_operating_expenses / NULLIF(b.budget_revenues, 0) AS DECIMAL(9,4)) AS budget_operating_ratio,
       CAST(gl.operating_expenses / NULLIF(gl.total_revenues, 0) - b.budget_operating_expenses / NULLIF(b.budget_revenues, 0)
            AS DECIMAL(9,4)) AS operating_ratio_vs_budget,
       bal.accounts_receivable_balance,
       CAST(bal.accounts_receivable_balance / NULLIF(fr.freight_revenues, 0) * d.days_in_year AS DECIMAL(9,1))
         AS days_sales_outstanding,
       bal.accounts_payable_balance,
       CAST(bal.accounts_payable_balance / NULLIF(ap.ap_invoiced_amount, 0) * d.days_in_year AS DECIMAL(9,1))
         AS days_payable_outstanding
FROM gl
JOIN fr ON gl.fiscal_year = fr.fiscal_year
JOIN b ON gl.fiscal_year = b.fiscal_year
JOIN bal ON gl.fiscal_year = bal.fiscal_year
JOIN ap ON gl.fiscal_year = ap.fiscal_year
JOIN d ON gl.fiscal_year = d.fiscal_year