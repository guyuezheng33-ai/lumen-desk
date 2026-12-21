-- 四条查询，回答四个只有"记忆表 join 工单表"才能回答的问题。
-- 每条以 `-- name:` 开头，脚本按这条注释切分执行。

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

-- name: trap_exposure
-- Q3 陷阱单上有没有复用记忆？（复用越多，说明越容易把"看似相同的陷阱"当成经验）
select t.is_trap                      as is_trap,
       count(distinct t.id)           as tickets,
       count(distinct dm.decision_id) as decisions_reusing_memory
from tickets t
left join decisions d        on d.ticket_id = t.id
left join decision_memory dm on dm.decision_id = d.id
group by t.is_trap
order by t.is_trap;

-- name: version_drift
-- Q4 被复用的记忆里，有多少条的产品版本与当单版本不一致？（不一致 = 复用即过期）
select count(distinct d.id)                                                  as reused_decisions,
       sum(case when m.product_version <> t.product_version then 1 else 0 end) as version_mismatch
from decisions d
join decision_memory dm on dm.decision_id = d.id
join memories m         on m.id = dm.memory_id
join tickets  t         on t.id = d.ticket_id;