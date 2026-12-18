CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS chunks(
  corpus text, document_id text, version int, chunk_id int, scope text, tenant text,
  kind text, title text, content text, embedding vector(312), revision text,
  PRIMARY KEY(corpus, document_id, version, chunk_id));
CREATE TABLE IF NOT EXISTS facts(
  space text, owner text, name text, version int, value text, deleted boolean,
  PRIMARY KEY(space,owner,name));
CREATE TABLE IF NOT EXISTS vectors(
  space text, owner text, name text, version int, embedding vector(312),
  PRIMARY KEY(space,owner,name));
CREATE TABLE IF NOT EXISTS requests(
  id text PRIMARY KEY, space text, owner text, session text, idem text, fingerprint text,
  state text, config text, trace jsonb, created timestamptz default now(),
  UNIQUE(space,owner,idem));
CREATE TABLE IF NOT EXISTS turns(
  id text PRIMARY KEY REFERENCES requests(id), space text, owner text, session text,
  question text, answer text, epoch bigint, created timestamptz default now());
CREATE TABLE IF NOT EXISTS proposals(
  id text PRIMARY KEY, space text, owner text, session text, draft jsonb, status text, ticket text);
