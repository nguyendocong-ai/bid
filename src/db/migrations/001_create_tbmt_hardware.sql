CREATE TABLE IF NOT EXISTS tbmt_hardware (
  id BIGSERIAL PRIMARY KEY,
  ma_tbmt VARCHAR(128) UNIQUE NOT NULL,
  title TEXT NOT NULL,
  product_type VARCHAR(255) NOT NULL,
  raw_extracted_text TEXT NULL,
  technical_spec_text TEXT NOT NULL,
  spec_extractor_version INTEGER NOT NULL DEFAULT 0,
  matched_product_name VARCHAR(255) NULL,
  datasheet_url TEXT NULL,
  suppliers TEXT NULL,
  source_url TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS product_vector_index (
  id BIGSERIAL PRIMARY KEY,
  vector_key VARCHAR(255) UNIQUE NOT NULL,
  ma_tbmt VARCHAR(128) NOT NULL,
  device_index INTEGER NOT NULL,
  product_type VARCHAR(255) NOT NULL,
  supplier VARCHAR(255) NULL,
  product_name VARCHAR(255) NULL,
  datasheet_url TEXT NULL,
  content TEXT NOT NULL,
  embedding TEXT NOT NULL,
  created_at TIMESTAMP NOT NULL DEFAULT NOW()
);
