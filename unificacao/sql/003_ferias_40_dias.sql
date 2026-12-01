-- Direito a 40 dias de férias no banco (tabela + a lista que estava no código).
-- O SIGDP cria e preenche sozinho na primeira vez que sobe; use este arquivo SÓ
-- se o usuário do banco não puder criar tabela. MySQL 5.7. Pode rodar de novo.
CREATE TABLE IF NOT EXISTS sigdp_ferias_40_dias (
  id INT AUTO_INCREMENT PRIMARY KEY,
  militar_id INT NOT NULL,
  ativo TINYINT(1) NOT NULL DEFAULT 1,
  motivo VARCHAR(255) NULL,
  incluido_por_user_id INT NULL,
  incluido_em DATETIME NOT NULL,
  removido_por_user_id INT NULL,
  removido_em DATETIME NULL,
  motivo_remocao VARCHAR(255) NULL,
  KEY ix_sigdp_ferias_40_dias_militar_id (militar_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

INSERT INTO sigdp_ferias_40_dias (militar_id, ativo, motivo, incluido_em)
SELECT sp.id, 1, 'Lista anterior (estava fixa no código do SIGDP)', NOW()
FROM servidor_publico sp
WHERE sp.id IN (1, 251, 356, 387, 410, 463, 506, 513, 612, 676, 702, 749, 768, 798, 888, 902, 946, 948, 1026)
  AND NOT EXISTS (SELECT 1 FROM sigdp_ferias_40_dias);
