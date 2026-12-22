-- 五条查询，回答五个只有"记忆表 join 工单表"才能回答的问题。
-- 每条以 `-- name:` 开头，脚本按这条注释切分执行。
-- 同一份文件在 Postgres 与 SQLite 上执行（scripts/sql_join.py --engine both）。

-- name: radius
-- Q1 冲销前必须知道：这条记忆一旦是错的，会污染多少下游决策？
select memory_id, root_cause, status, downstream_decisions
from memory_radius
order by downstream_decisions desc, memory_id
limit 5;

-- name: category_coverage
-- Q2 哪些类别还没有任何一条被批准的记忆？（没有覆盖 = 每来一单都得从头推理一遍）
select t.category,
       count(distinct t.id)                                             as tickets,
       coalesce(c.approved_memories, 0)                                 as approved_memories,
       case when coalesce(c.approved_memories, 0) = 0 then 1 else 0 end as category_uncovered
from tickets t
left join (select t2.category as cat, count(*) as approved_memories
           from memories m
           join tickets t2 on t2.id = m.ticket_id
           where m.status = 'approved'
           group by t2.category) c on c.cat = t.category
group by t.category, c.approved_memories
order by category_uncovered desc, tickets desc;

-- name: trap_reuse
-- Q3 陷阱单上的复用，对错各多少？
--   陷阱单的设计是“表面像 A、实际是 B”。复用一张 B 的卡是对的（真学到了），
--   复用一张 A 的卡才是事故。只数“有没有复用”会把正确复用也算成错误，
--   所以这里按“卡根因 = 工单真根因”分成两列。
select t.is_trap                                                        as is_trap,
       count(distinct t.id)                                             as tickets,
       count(distinct case when m.root_cause =  t.ground_truth_root_cause
                           then d.id end)                               as reuse_correct,
       count(distinct case when m.root_cause <> t.ground_truth_root_cause
                           then d.id end)                               as reuse_wrong
from tickets t
left join decisions d        on d.ticket_id = t.id
left join decision_memory dm on dm.decision_id = d.id
left join memories m         on m.id = dm.memory_id
group by t.is_trap
order by t.is_trap;

-- name: version_drift
-- Q4 被复用的记忆与当单的版本关系：同版本 / 同主版本跨次版本 / 跨主版本各多少次？
--   三态而不是两态，因为"版本不符"有两种完全不同的东西：
--   次版本不同（v2.3→v2.4）是真实业务里最常见的重复场景，允许复用但要加严复核；
--   主版本不同（v1.x→v2.x）才是真正过期，必须拒绝。把它们合成一个"不一致"会掩盖前者。
select count(distinct d.id)                                                   as reused_decisions,
       sum(case when m.product_version =  t.product_version then 1 else 0 end) as same_version,
       sum(case when m.product_version <> t.product_version
                 and substr(m.product_version, 1, 2) = substr(t.product_version, 1, 2)
                then 1 else 0 end)                                            as cross_minor,
       sum(case when substr(m.product_version, 1, 2) <> substr(t.product_version, 1, 2)
                then 1 else 0 end)                                            as cross_major
from decisions d
join decision_memory dm on dm.decision_id = d.id
join memories m         on m.id = dm.memory_id
join tickets  t         on t.id = d.ticket_id;

-- name: cross_language_reuse
-- Q5 复用跨过语言边界了吗？并且要分清"跨单"与"同单"：
--   同一张单第 1 轮复用自己第 0 轮写的卡，语言方向不变，不能算"一个 agent 的经验变成另一个 agent 的优势"。
--   所以这里按（来源单语言 × 当单语言 × 是否跨单）三路聚合，跨单那一列才是共享叙事能用的证据。
select src.lang            as source_lang,
       t.lang              as reused_lang,
       count(distinct case when m.ticket_id =  t.id then d.id end) as same_ticket,
       count(distinct case when m.ticket_id <> t.id then d.id end) as cross_ticket
from decisions d
join decision_memory dm on dm.decision_id = d.id
join memories m         on m.id = dm.memory_id
join tickets  t         on t.id = d.ticket_id
join tickets  src       on src.id = m.ticket_id
group by src.lang, t.lang
order by source_lang, reused_lang;
