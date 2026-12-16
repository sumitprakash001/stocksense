-- Sales questions. Tables: products (id, sku, name), sales (product_id, sold_on, quantity).
-- Write each query under its question, then run: python -m pytest -q --tb=short

-- name: q1
-- Which products sell the most in total?
-- Columns: name, total_sold. Highest first.
SELECT p.name, SUM(s.quantity) AS total_sold
FROM sales s
JOIN products p ON p.id = s.product_id
GROUP BY p.name
ORDER BY total_sold DESC;

-- name: q2
-- How many units are sold each month, for all products together?
-- Columns: month (like 2017-01), total_sold. Oldest month first.
-- Hint: SUBSTR(CAST(sold_on AS TEXT), 1, 7) turns 2017-01-25 into 2017-01
SELECT SUBSTR(CAST(sold_on AS TEXT), 1, 7) AS month,
       SUM(quantity) AS total_sold
FROM sales
GROUP BY month
ORDER BY month;

-- name: q3
-- Which products sold the least since 2017-10-01?
-- Columns: name, total_sold. Lowest first.
-- Hint: start from q1 and add a WHERE on sold_on
SELECT p.name, SUM(s.quantity) AS total_sold
FROM sales s
JOIN products p ON p.id = s.product_id
WHERE s.sold_on >= '2017-10-01'
GROUP BY p.name
ORDER BY total_sold ASC;

-- name: q4
-- How did each product's sales change from 2016 to 2017?
-- Columns: name, sold_2016, sold_2017. Order by name.
-- Hint: SUM(CASE WHEN sold_on BETWEEN '2016-01-01' AND '2016-12-31' THEN s.quantity ELSE 0 END)
SELECT p.name,
       SUM(CASE WHEN s.sold_on BETWEEN '2016-01-01' AND '2016-12-31' THEN s.quantity ELSE 0 END) AS sold_2016,
       SUM(CASE WHEN s.sold_on BETWEEN '2017-01-01' AND '2017-12-31' THEN s.quantity ELSE 0 END) AS sold_2017
FROM sales s
JOIN products p ON p.id = s.product_id
GROUP BY p.name
ORDER BY p.name;

-- name: q5
-- What is the best month for each product?
-- Columns: name, month, total_sold. One row per product, ordered by name.
-- Hint: first total each product by month, then use RANK() OVER (PARTITION BY ... ORDER BY ... DESC)
WITH monthly AS (
    SELECT p.name,
           SUBSTR(CAST(s.sold_on AS TEXT), 1, 7) AS month,
           SUM(s.quantity) AS total_sold
    FROM sales s
    JOIN products p ON p.id = s.product_id
    GROUP BY p.name, month
),
ranked AS (
    SELECT name, month, total_sold,
           RANK() OVER (PARTITION BY name ORDER BY total_sold DESC) AS place
    FROM monthly
)
SELECT name, month, total_sold
FROM ranked
WHERE place = 1
ORDER BY name;