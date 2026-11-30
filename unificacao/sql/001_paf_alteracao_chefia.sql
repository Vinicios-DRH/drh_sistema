-- Colunas novas para a chefia alterar o período de férias (PAF usufruto).
-- O sistema cria sozinho ao subir; use este arquivo SÓ se o usuário do banco não puder alterar tabela.
-- Rodar UMA vez, no banco unificado (MySQL 5.7). Se der "Duplicate column", já existe: pode ignorar.
ALTER TABLE sigdp_paf_ferias_plano ADD COLUMN alterado_pela_chefia TINYINT(1) NOT NULL DEFAULT 0;
ALTER TABLE sigdp_paf_ferias_plano ADD COLUMN motivo_alteracao TEXT NULL;
ALTER TABLE sigdp_paf_ferias_plano ADD COLUMN periodos_originais TEXT NULL;
