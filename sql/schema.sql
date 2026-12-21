-- MemoryBench-CS 关系模型
-- 生产环境跑在 Meko datapack 自带的 Postgres 端点上（connection string 在门户里取），
-- 本文件刻意只用可移植子集（integer 代替 boolean、无 serial、无 schema 限定），
-- 因此同一份 DDL 既能在 Postgres 建，也能在 SQLite 建（本地复算用）。
-- 唯一差异：Postgres 侧把 created_at 改成 timestamptz 以保留时区。

create table tickets (
  id                    text primary key,
  lang                  text,
  channel               text,
  category              text,
  product_version       text,
  is_trap               integer,   -- 0/1
  is_repeat             integer,   -- 0/1
  repeat_of             text,
  ground_truth_root_cause text
);

create table memories (
  id              text primary key,
  ticket_id       text,
  root_cause      text,
  product_version text,
  status          text,      -- proposed / approved / disputed / revoked
  created_at      text
);

create table decision_memory (
  decision_id text,
  memory_id   text,
  primary key (decision_id, memory_id)
);

-- 一次决策处理的是哪张工单（与记忆的来源工单可能不同，这正是"跨单复用"的定义）
create table decisions (
  id        text primary key,
  ticket_id text,
  arm       text
);

-- 派生视图：一条记忆的下游决策数（= 冲销时的污染半径）
create view memory_radius as
select m.id            as memory_id,
       m.root_cause    as root_cause,
       m.status        as status,
       count(distinct dm.decision_id) as downstream_decisions
from memories m
left join decision_memory dm on dm.memory_id = m.id
group by m.id, m.root_cause, m.status;