CREATE OR REPLACE TABLE cnfinance.gold.revenue_by_region
AS
WITH fr AS (
  SELECT f.fiscal_year, o.region AS origin_region, d.destination_region,
         o.country <> d.destination_country AS is_cross_border,
         SUM(f.linehaul_revenue) AS linehaul_revenues, SUM(f.fuel_surcharge_revenue) AS fuel_surcharge_revenues,
         SUM(f.accessorial_revenue) AS accessorial_revenues, SUM(f.line_revenue) AS freight_revenues,
         SUM(f.carloads) AS total_carloads, SUM(f.net_tons) AS total_net_tons,
         SUM(f.revenue_ton_miles) AS total_revenue_ton_miles, COUNT(DISTINCT f.customer_id) AS active_customers
  FROM cnfinance.silver.freight_billing f
  JOIN cnfinance.silver.stations o ON f.origin_station_code = o.station_code
  JOIN cnfinance.silver.destination_stations d ON f.destination_station_code = d.destination_station_code
  GROUP BY f.fiscal_year, o.region, d.destination_region, o.country <> d.destination_country)
SELECT fr.fiscal_year, fr.origin_region, fr.destination_region, fr.is_cross_border,
       fr.total_carloads, fr.total_net_tons, fr.total_revenue_ton_miles, fr.freight_revenues,
       CAST(fr.freight_revenues / NULLIF(fr.total_carloads, 0) AS DECIMAL(18,2)) AS revenue_per_carload,
       CAST(100 * fr.freight_revenues / NULLIF(fr.total_revenue_ton_miles, 0) AS DECIMAL(9,3)) AS revenue_per_rtm_cents,
       CAST(1.0 * fr.total_revenue_ton_miles / NULLIF(fr.total_net_tons, 0) AS DECIMAL(9,1)) AS average_length_of_haul,
       fr.active_customers,
       CAST(fr.freight_revenues / NULLIF(SUM(fr.freight_revenues) OVER (PARTITION BY fr.fiscal_year), 0)
            AS DECIMAL(9,4)) AS revenue_share_of_total,
       CAST((fr.freight_revenues - LAG(fr.freight_revenues) OVER (PARTITION BY fr.origin_region, fr.destination_region ORDER BY fr.fiscal_year)) / NULLIF(LAG(fr.freight_revenues) OVER (PARTITION BY fr.origin_region, fr.destination_region ORDER BY fr.fiscal_year), 0) AS DECIMAL(9,4)) AS freight_revenues_yoy_growth
FROM fr