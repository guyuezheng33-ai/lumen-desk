-- 重跑前的清场。两个引擎都支持 `drop ... if exists`。
-- 先删视图再删表，避免依赖顺序报错。
drop view  if exists memory_radius;
drop table if exists decision_memory;
drop table if exists decisions;
drop table if exists memories;
drop table if exists tickets;
