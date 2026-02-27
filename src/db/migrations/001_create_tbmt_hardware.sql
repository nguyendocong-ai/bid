CREATE TABLE IF NOT EXISTS tbmt_hardware (
  id BIGSERIAL PRIMARY KEY,
  ma_tbmt VARCHAR(128) UNIQUE NOT NULL,
  title TEXT NOT NULL,
  product_type VARCHAR(255) NOT NULL,
  technical_spec_text TEXT NOT NULL,
  matched_product_name VARCHAR(255) NULL,
  datasheet_url TEXT NULL,
  source_url TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
