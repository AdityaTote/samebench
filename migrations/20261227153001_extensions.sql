-- migrate:up
-- Provision pgvector and use UTF-8. Retrieval profile gemini-embedding-2:768:search:v1.
-- Index and Tutor both request output_dimensionality=768 from gemini-embedding-2.
-- Application queries must resolve the authenticated owner and workspace.
-- Database grants and service roles are deployment-specific and intentionally omitted.
CREATE EXTENSION IF NOT EXISTS vector;

-- migrate:down
DROP EXTENSION IF EXISTS vector;
