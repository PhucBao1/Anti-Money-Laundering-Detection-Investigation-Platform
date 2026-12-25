-- The Iceberg catalog Spark also uses. Credentials belong here and never in a table's WITH clause:
-- Flink stores those options in the table metadata, readable by anyone who can read the bucket.
-- The S3 keys come from AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY.
CREATE CATALOG lakehouse WITH (
    'type' = 'iceberg',
    -- Not 'catalog-type' = 'jdbc': Iceberg's Flink module does not accept that value.
    'catalog-impl' = 'org.apache.iceberg.jdbc.JdbcCatalog',
    'uri' = 'jdbc:postgresql://postgres-catalog:5432/iceberg_metadata',
    'jdbc.user' = '${POSTGRES_ICEBERG_USER}',
    'jdbc.password' = '${POSTGRES_ICEBERG_PASSWORD}',
    'warehouse' = 's3a://warehouse/',
    'io-impl' = 'org.apache.iceberg.aws.s3.S3FileIO',
    's3.endpoint' = '${S3_ENDPOINT}',
    's3.path-style-access' = 'true'
);
