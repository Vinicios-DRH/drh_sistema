-- Configuração de e-mail do SIGDP (tela Administração > E-mail, só super usuário)
-- e log de envios. MySQL 5.7. Pode rodar de novo (IF NOT EXISTS).
--
-- O SIGDP cria estas tabelas sozinho no primeiro envio/acesso à tela; use este
-- arquivo se o usuário do banco não puder criar tabela.
--
-- A senha NÃO vai neste script: ela é digitada na tela e gravada criptografada
-- com a chave EMAIL_CONFIG_KEY do .env do SIGDP. Defina essa chave no .env do
-- servidor ANTES de abrir a tela.

CREATE TABLE IF NOT EXISTS sigdp_email_config (
  id INT NOT NULL PRIMARY KEY,                 -- sempre 1 (uma configuração só)
  metodo VARCHAR(20) NOT NULL DEFAULT 'smtp',  -- smtp | gateway
  smtp_host VARCHAR(255) NULL,
  smtp_porta INT NULL,
  seguranca VARCHAR(20) NULL,                  -- starttls | ssl | nenhuma
  autenticacao VARCHAR(20) NULL,               -- senha | oauth2 | nenhuma
  usuario VARCHAR(255) NULL,
  senha_cript TEXT NULL,                       -- Fernet, chave EMAIL_CONFIG_KEY
  oauth_tenant_id VARCHAR(100) NULL,
  oauth_client_id VARCHAR(100) NULL,
  oauth_secret_cript TEXT NULL,                -- Fernet, chave EMAIL_CONFIG_KEY
  remetente_email VARCHAR(255) NULL,
  remetente_nome VARCHAR(255) NULL,
  timeout INT NULL,
  atualizado_por_user_id INT NULL,
  atualizado_em DATETIME NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

CREATE TABLE IF NOT EXISTS sigdp_email_envio_log (
  id INT AUTO_INCREMENT PRIMARY KEY,
  criado_em DATETIME NOT NULL,
  finalidade VARCHAR(50) NULL,                 -- reset_senha_militar, reset_senha_admin, teste_admin...
  destinatario VARCHAR(255) NULL,
  assunto VARCHAR(255) NULL,
  metodo VARCHAR(20) NULL,
  ok TINYINT(1) NOT NULL DEFAULT 0,
  erro TEXT NULL,
  duracao_ms INT NULL,
  user_id INT NULL,
  KEY ix_sigdp_email_envio_log_criado_em (criado_em)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- Já deixa a conta bm6 preenchida (sem senha), mas com o método 'gateway'
-- (o mesmo de hoje), para nada mudar até alguém salvar a senha. Depois:
-- abrir /sigdp/admin/email, trocar o Método para SMTP, digitar a senha,
-- salvar e clicar em "Enviar teste".
INSERT INTO sigdp_email_config
  (id, metodo, smtp_host, smtp_porta, seguranca, autenticacao, usuario,
   remetente_email, remetente_nome, timeout, atualizado_em)
SELECT 1, 'gateway', 'smtp.office365.com', 587, 'starttls', 'senha', 'bm6@cbm.am.gov.br',
       'bm6@cbm.am.gov.br', 'CBMAM | BM-6 Setor de Tecnologia da Informação', 30, NOW()
FROM DUAL
WHERE NOT EXISTS (SELECT 1 FROM sigdp_email_config WHERE id = 1);
