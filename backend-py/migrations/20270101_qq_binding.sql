-- 20270101_qq_binding.sql | MySQL 8.0+ | 幂等迁移
-- 说明：按计划 3.4，新表不建物理外键，由服务层保证引用完整性；
-- 应用启动时 qq_binding.ensure_schema() 也会幂等建表，本文件用于上线前预执行与审计。

CREATE TABLE IF NOT EXISTS qq_bind_codes (
  id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id       INT NOT NULL COMMENT 'cwfly.User.id（逻辑外键）',
  code_hash     CHAR(64) NOT NULL COMMENT 'SHA-256(pepper + code)',
  status        ENUM('active','used','expired','revoked') NOT NULL DEFAULT 'active',
  attempts      TINYINT UNSIGNED NOT NULL DEFAULT 0,
  max_attempts  TINYINT UNSIGNED NOT NULL DEFAULT 5,
  expires_at    DATETIME(3) NOT NULL,
  used_at       DATETIME(3) NULL,
  used_qq       VARCHAR(12) NULL,
  created_ip    VARCHAR(45) NULL,
  created_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_code_hash (code_hash),
  KEY idx_user_status (user_id, status),
  KEY idx_expires (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='QQ 绑定一次性验证码（只存哈希）';

CREATE TABLE IF NOT EXISTS qq_bindings (
  id              BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id         INT NOT NULL COMMENT 'cwfly.User.id（逻辑外键）',
  qq              VARCHAR(12) NOT NULL,
  bind_code_id    BIGINT UNSIGNED NULL COMMENT 'qq_bind_codes.id（逻辑外键）',
  bound_group_id  VARCHAR(20) NULL,
  method          ENUM('code','admin') NOT NULL DEFAULT 'code',
  bound_at        DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  UNIQUE KEY uk_user (user_id),
  UNIQUE KEY uk_qq (qq),
  KEY idx_bound_at (bound_at),
  KEY idx_bind_code (bind_code_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='账户与 QQ 一对一绑定';

CREATE TABLE IF NOT EXISTS qq_bind_audit (
  id          BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  user_id     INT NULL,
  qq          VARCHAR(12) NULL,
  action      VARCHAR(32) NOT NULL,
  result      VARCHAR(32) NOT NULL,
  actor_type  ENUM('user','bot','admin','system') NOT NULL DEFAULT 'system',
  actor_id    VARCHAR(64) NULL,
  group_id    VARCHAR(20) NULL,
  ip          VARCHAR(45) NULL,
  detail      VARCHAR(255) NULL,
  created_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (id),
  KEY idx_user_time (user_id, created_at),
  KEY idx_qq_time (qq, created_at),
  KEY idx_action_time (action, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci
  COMMENT='QQ 绑定审计（只追加）';

-- 历史 qq 回填预览（只读，不自动执行 UPDATE）：
-- SELECT qq, COUNT(*) AS n, GROUP_CONCAT(id ORDER BY id) AS user_ids
-- FROM `User` WHERE qq IS NOT NULL AND qq <> '' GROUP BY qq HAVING n > 1;
