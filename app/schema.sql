create table if not exists config_versions (
  id serial primary key, settings jsonb not null, standing_note text not null default '',
  note text not null default '', email_id text, created_at timestamptz not null default now());
create table if not exists news (
  id serial primary key, feed text not null, url text not null unique, headline text not null,
  summary text not null default '', published_at timestamptz not null, symbols text[] not null default '{}');
create table if not exists signals (
  id serial primary key, news_id int not null unique references news(id), ticker text, event_type text,
  sector text, direction text, materiality int, confidence numeric, reason text, source_key text,
  trust numeric, score numeric, decision text not null default 'pending', decision_reason text,
  created_at timestamptz not null default now());
create table if not exists trades (
  id serial primary key, signal_id int not null unique references signals(id), ticker text not null,
  qty int not null, entry_order_id text, entry_px numeric, opened_at timestamptz not null default now(),
  due_at timestamptz not null, exit_px numeric, closed_at timestamptz, exit_reason text, pnl numeric not null default 0);
create table if not exists sources (key text primary key, wins int not null default 0, losses int not null default 0);
create table if not exists emails (
  message_id text primary key, from_addr text, subject text, received_at timestamptz not null default now(),
  auth text, intent text, action text);
create table if not exists costs (
  id serial primary key, at timestamptz not null default now(), kind text not null, usd numeric not null,
  tokens_in int not null default 0, tokens_out int not null default 0);
create table if not exists reports (ist_date date primary key, sent_at timestamptz not null default now(), body text);
-- positions: {ticker: {"qty":..,"price":..,"value":..}} snapshot so the web process never calls the broker
create table if not exists equity (at timestamptz primary key, equity numeric not null, cash numeric not null,
  positions jsonb not null default '{}');
create table if not exists ticks (id serial primary key, at timestamptz not null default now(), ok bool not null, error text);
create table if not exists families (id int primary key, name text not null, share_pct numeric not null);
create table if not exists tick_lock (id int primary key, locked_until timestamptz not null);
alter table signals add column if not exists conflicts bool not null default false;
alter table signals add column if not exists quote text;
alter table equity add column if not exists spy numeric;
create table if not exists benchmark (day date primary key, spy_open numeric not null);
