-- 20270102_qq_force_bind.sql | MySQL 8.0+ | 幂等迁移
-- 说明：按计划 3.9，User 增加 qqBindRequired 标记；只加列，默认 0，不重写历史数据。
SET @col_exists := (
  SELECT COUNT(*) FROM information_schema.COLUMNS
  WHERE TABLE_SCHEMA = DATABASE()
    AND TABLE_NAME = 'User'
    AND COLUMN_NAME = 'qqBindRequired'
);
SET @sql := IF(@col_exists = 0,
  'ALTER TABLE `User` ADD COLUMN `qqBindRequired` TINYINT(1) NOT NULL DEFAULT 0 COMMENT ''1=新注册用户须完成 QQ 绑定'' AFTER `qq`',
  'SELECT 1');
PREPARE stmt FROM @sql; EXECUTE stmt; DEALLOCATE PREPARE stmt;

-- 验收：发布前应为 0；发布并打开开关后，新注册用户应 > 0
SELECT COUNT(*) AS flagged_users FROM `User` WHERE qqBindRequired = 1;
