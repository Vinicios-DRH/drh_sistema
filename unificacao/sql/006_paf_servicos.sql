-- Abrir/fechar os serviços do PAF (meses de pagamento, datas de usufruto e
-- validação da chefia) pelo super usuário em /paf/servicos.
-- O SIGDP cria e preenche sozinho na primeira vez que sobe; use este arquivo SÓ
-- se o usuário do banco não puder criar tabela. MySQL 5.7. Pode rodar de novo.
CREATE TABLE IF NOT EXISTS sigdp_paf_servico (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ano_referencia INT NOT NULL,
  servico VARCHAR(20) NOT NULL,
  aberto TINYINT(1) NOT NULL DEFAULT 0,
  fecha_em DATETIME NULL,
  atualizado_por_user_id INT NULL,
  atualizado_em DATETIME NULL,
  UNIQUE KEY uq_paf_servico_ano (ano_referencia, servico)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sigdp_paf_servico_historico (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ano_referencia INT NOT NULL,
  servico VARCHAR(20) NOT NULL,
  acao VARCHAR(20) NOT NULL,
  fecha_em DATETIME NULL,
  user_id INT NULL,
  em DATETIME NOT NULL,
  KEY ix_sigdp_paf_servico_historico_ano_referencia (ano_referencia)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Situação de quando o painel entrou, para o PAF do ano seguinte: meses de
-- pagamento fechado, datas de usufruto e validação da chefia abertos.
INSERT INTO sigdp_paf_servico (ano_referencia, servico, aberto, atualizado_em)
SELECT YEAR(NOW()) + 1, s.servico, s.aberto, NOW()
FROM (SELECT 'pagamento' AS servico, 0 AS aberto
      UNION ALL SELECT 'usufruto', 1
      UNION ALL SELECT 'validacao', 1) s
WHERE NOT EXISTS (SELECT 1 FROM sigdp_paf_servico);
