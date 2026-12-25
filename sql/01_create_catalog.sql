-- Doris 4.2 Lance demo: register the Lance warehouse as a catalog.
-- Filesystem Catalog discovers namespaces/tables from the warehouse directory.
CREATE CATALOG IF NOT EXISTS lance_demo PROPERTIES (
    "type" = "lance",
    "lance.catalog.type" = "filesystem",
    "warehouse" = "/data/lance/warehouse"
);

SWITCH lance_demo;

-- The dataset-builder writes `news.lance` at the warehouse root,
-- which maps to the `default` namespace.
SHOW DATABASES;
SHOW TABLES FROM `default`;
DESC `default`.news;

-- Inspect the indexes Doris discovered on the Lance dataset.
SHOW INDEX FROM `default`.news;
SELECT * FROM lance_index_entries("table" = "lance_demo.`default`.news");
