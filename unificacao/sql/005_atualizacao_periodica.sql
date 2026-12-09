-- Atualização cadastral obrigatória a cada 4 meses (SIGDP). MySQL 5.7.
-- Pode rodar de novo (IF NOT EXISTS / INSERT IGNORE).
--
-- O SIGDP cria esta tabela sozinho no primeiro acesso; use este arquivo se o
-- usuário do banco não puder criar tabela, ou para fixar a data de início.
--
-- Como funciona: a última atualização de cada pessoa vem da auditoria que a
-- tela de atualização cadastral já grava (sigdp_auditoria_atualizacao_cadastral,
-- acao = 'ATUALIZACAO_CADASTRAL'). Só contam as feitas a partir de inicio_ciclo,
-- então todo mundo começa pendente quando a regra entra no ar.

CREATE TABLE IF NOT EXISTS sigdp_atualizacao_periodica_config (
  id INT NOT NULL PRIMARY KEY,        -- sempre 1
  inicio_ciclo DATETIME NOT NULL,     -- quando a cobrança começou a valer
  meses INT NOT NULL DEFAULT 4,       -- intervalo entre atualizações
  ativo TINYINT(1) NOT NULL DEFAULT 1 -- 0 desliga a cobrança sem publicar código
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- Hora de Manaus (o SIGDP grava a auditoria em hora local de Manaus, UTC-4).
INSERT IGNORE INTO sigdp_atualizacao_periodica_config (id, inicio_ciclo, meses, ativo)
VALUES (1, DATE_SUB(UTC_TIMESTAMP(), INTERVAL 4 HOUR), 4, 1);

-- Ajuda a consulta feita a cada login (última atualização da pessoa).
-- Se já existir, o MySQL 5.7 dá erro 1061 "Duplicate key name": pode ignorar.
ALTER TABLE sigdp_auditoria_atualizacao_cadastral
  ADD INDEX ix_auditoria_atualizacao_militar_acao (militar_id, acao, criado_em);

-- Consultas úteis:
-- Desligar:            UPDATE sigdp_atualizacao_periodica_config SET ativo = 0 WHERE id = 1;
-- Mudar para 6 meses:  UPDATE sigdp_atualizacao_periodica_config SET meses = 6 WHERE id = 1;
-- (o SIGDP relê a configuração a cada 5 minutos)
--
-- Quem já atualizou neste ciclo:
-- SELECT a.militar_id, MAX(a.criado_em) AS ultima
--   FROM sigdp_auditoria_atualizacao_cadastral a
--   JOIN sigdp_atualizacao_periodica_config c ON c.id = 1
--  WHERE a.acao = 'ATUALIZACAO_CADASTRAL'
--    AND a.criado_em >= GREATEST(c.inicio_ciclo, DATE_SUB(UTC_TIMESTAMP(), INTERVAL 4 HOUR) - INTERVAL c.meses MONTH)
--  GROUP BY a.militar_id;
