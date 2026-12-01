-- 鸣潮战斗数据库 · 视图
--
-- 视图每次建库都重建（DROP + CREATE），因为它们的定义会随需求变，
-- 而表不该跟着变。改查询口径改这里，不要改表。
--
-- 核心约定：v_action.effective = COALESCE(实测, 解包)。
-- 上层只认 effective 这一列，不需要知道数据是量出来的还是解出来的。


-- 动作级明细：一行 = 一个技能参数
CREATE VIEW v_action AS
SELECT
  c.id       AS character_id,
  c.name_cn  AS character,
  c.code,
  s.id       AS skill_id,
  s.slot,
  s.type_cn,
  s.name     AS skill_name,
  p.id       AS param_id,
  p.label,
  p.kind,
  p.hits,
  p.raw,
  p.total,
  COALESCE(o.value, p.value, p.total) AS effective,
  o.source   AS observed_source
FROM character c
JOIN skill s       ON s.character_id = c.id
JOIN skill_param p ON p.skill_id = s.id
LEFT JOIN observed_value o
       ON o.character_key = c.name_cn
      AND o.subject_kind = 'param'
      AND o.subject_key  = s.slot || '|' || p.label
      AND o.field        = p.kind
WHERE c.dataset_id = (SELECT MAX(id) FROM dataset);

CREATE VIEW v_concert AS
SELECT character, slot, label, hits, effective AS concert
FROM v_action WHERE kind = 'concert';

-- 声骸速查：把所属套装拼成一列，免得每次查都要手写 GROUP_CONCAT
CREATE VIEW v_echo AS
SELECT e.id, e.name_cn, e.code, e.category, e.intensity, e.cost, e.place,
       e.skill_desc, e.rarity_json,
       (SELECT GROUP_CONCAT(s.name_cn, ' / ')
          FROM echo_set_member m JOIN echo_set s ON s.id = m.set_id
         WHERE m.echo_id = e.id) AS sets
FROM echo e
WHERE e.dataset_id = (SELECT MAX(id) FROM dataset);

-- 套装速查：2 件和 5 件各占一列（老体系），另有一列拼全部档位。
-- 3.x 的 3 件套 / 1 件套只在 effects_all 里出现，所以两个都要看。
CREATE VIEW v_echo_set AS
SELECT s.id AS set_id, s.name_cn,
       MAX(CASE WHEN f.pieces = 2 THEN f.desc END) AS effect_2,
       MAX(CASE WHEN f.pieces = 5 THEN f.desc END) AS effect_5,
       GROUP_CONCAT(f.pieces || '件：' || f.desc, ' | ') AS effects_all,
       (SELECT COUNT(*) FROM echo_set_member m WHERE m.set_id = s.id) AS echo_count
FROM echo_set s
LEFT JOIN echo_set_effect f ON f.set_id = s.id
WHERE s.dataset_id = (SELECT MAX(id) FROM dataset)
GROUP BY s.id;
