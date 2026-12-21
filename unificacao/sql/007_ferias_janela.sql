-- Janela de alteração de férias (dias do mês em que a chefia altera o PAF),
-- mantida pelo super usuário em /ferias/janela.
-- O SIGDP cria e preenche sozinho no primeiro acesso; use este arquivo SÓ se o
-- usuário do banco não puder criar tabela. MySQL 5.7. Pode rodar de novo.
CREATE TABLE IF NOT EXISTS sigdp_ferias_janela (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ano INT NOT NULL,
  mes INT NOT NULL,
  dia_inicio INT NOT NULL,
  dia_fim INT NOT NULL,
  motivo VARCHAR(255) NULL,
  atualizado_por_user_id INT NULL,
  atualizado_em DATETIME NULL,
  UNIQUE KEY uq_ferias_janela_mes (ano, mes)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sigdp_ferias_janela_historico (
  id INT AUTO_INCREMENT PRIMARY KEY,
  ano INT NOT NULL,
  mes INT NOT NULL,
  acao VARCHAR(20) NOT NULL,
  dia_inicio INT NOT NULL,
  dia_fim INT NOT NULL,
  motivo VARCHAR(255) NULL,
  user_id INT NULL,
  em DATETIME NOT NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ano = mes = 0 é o padrão de todo mês (10 a 20); dezembro/2026 vai até o dia 23.
INSERT INTO sigdp_ferias_janela (ano, mes, dia_inicio, dia_fim, motivo, atualizado_em)
SELECT j.ano, j.mes, j.dia_inicio, j.dia_fim, j.motivo, NOW()
FROM (SELECT 0 AS ano, 0 AS mes, 10 AS dia_inicio, 20 AS dia_fim, NULL AS motivo
      UNION ALL SELECT 2026, 12, 10, 23, 'Prorrogação de dezembro/2026') j
WHERE NOT EXISTS (SELECT 1 FROM (SELECT id FROM sigdp_ferias_janela) t);
