-- =============================================================================
-- PAF — preencher as datas de usufruto de quem NÃO enviou (militares e civis)
-- MySQL 5.7 (phpMyAdmin do Plesk). Rodar o arquivo inteiro de uma vez.
--
-- Regra:
--   * Mês de recebimento = o mesmo que o sistema mostra: mês homologado pela DP
--     (sigdp_novo_paf.mes_definido) e, se não houver, a 1ª opção do militar.
--   * 30 dias: 30 dias corridos a partir do dia 1 do mês de recebimento.
--     Quem não mandou mês de recebimento: a partir de 01/03.
--   * 40 dias (raio-X, lista /paf/40-dias): 20 + 20, um em cada semestre
--     (regra do sistema). 20 dias no dia 1 do mês de recebimento e os outros
--     20 no dia 1 do mês "espelho" do outro semestre (mês +6 ou -6).
--     Ex.: recebimento em abril -> 01/04 (20d) e 01/10 (20d).
--          recebimento em setembro -> 01/03 (20d) e 01/09 (20d).
--     Sem mês de recebimento -> 01/03 e 01/09.
--   * As datas já entram VALIDADAS (status 'aprovado_chefe', igual ao botão
--     Validar da chefia) e são gravadas também na tabela sigdp_paf do ano,
--     como o sistema faz quando a chefia valida.
--
-- Quem fica de fora (não é mexido):
--   * quem já tem pedido de usufruto no ano (qualquer situação, inclusive
--     indeferido ou homologado);
--   * quem já tem datas lançadas na tabela antiga sigdp_paf do ano;
--   * inativos.
--
-- Antes de rodar: troque o CPF abaixo pelo CPF do seu usuário do SIGDP (só
-- números). É quem fica registrado como "validado por". Se o CPF não for
-- encontrado, o script NÃO grava nada e avisa na conferência.
-- =============================================================================

SET @ano      = 2027;
SET @cpf      = '00000000000';   -- <<< TROQUE PELO SEU CPF (só números)
SET @status   = 'aprovado_chefe';
SET @motivo   = 'Não enviou as datas de usufruto; lançado pela DP a partir do mês de recebimento (sem mês de recebimento: a partir de 01/03).';
SET @agora    = NOW();
SET @usuario_id = (SELECT id FROM sigdp_user
                   WHERE cpf_norm = @cpf OR REPLACE(REPLACE(cpf, '.', ''), '-', '') = @cpf
                   ORDER BY id LIMIT 1);


-- -----------------------------------------------------------------------------
-- 1) Quem não enviou, com o mês de recebimento e o direito (30 ou 40)
-- -----------------------------------------------------------------------------
DROP TEMPORARY TABLE IF EXISTS tmp_usufruto_auto;
CREATE TEMPORARY TABLE tmp_usufruto_auto (
    militar_id      INT PRIMARY KEY,
    nome            VARCHAR(255),
    civil           TINYINT(1),
    mes_recebimento SMALLINT NULL,
    mes_base        SMALLINT NULL,
    direito         INT,
    qtd_dias_p1     INT NULL, inicio_p1 DATE NULL, fim_p1 DATE NULL,
    qtd_dias_p2     INT NULL, inicio_p2 DATE NULL, fim_p2 DATE NULL,
    erro            VARCHAR(255) NULL
);

INSERT INTO tmp_usufruto_auto (militar_id, nome, civil, mes_recebimento, direito)
SELECT sp.id,
       sp.nome,
       CASE WHEN sp.tipo_servidor_id = 2 THEN 1 ELSE 0 END,
       (SELECT COALESCE(np.mes_definido, np.opcao_1)
          FROM sigdp_novo_paf np
         WHERE np.militar_id = sp.id AND np.ano_referencia = @ano
         ORDER BY np.id DESC LIMIT 1),
       CASE WHEN EXISTS (SELECT 1 FROM sigdp_ferias_40_dias f
                          WHERE f.militar_id = sp.id AND f.ativo = 1) THEN 40 ELSE 30 END
FROM servidor_publico sp
JOIN sigdp_militar sm ON sm.id = sp.id
WHERE sp.ativo = 1
  AND NOT EXISTS (SELECT 1 FROM sigdp_paf_ferias_plano p
                   WHERE p.militar_id = sp.id AND p.ano_referencia = @ano)
  AND NOT EXISTS (SELECT 1 FROM sigdp_paf x
                   WHERE x.militar_id = sp.id AND x.ano_referencia = @ano
                     AND (x.primeiro_periodo_ferias IS NOT NULL
                          OR x.segundo_periodo_ferias IS NOT NULL
                          OR x.terceiro_periodo_ferias IS NOT NULL));

-- Mês base: o de recebimento; sem mês (ou mês inválido) = março.
UPDATE tmp_usufruto_auto
   SET mes_base = CASE WHEN mes_recebimento BETWEEN 1 AND 12 THEN mes_recebimento ELSE 3 END;


-- -----------------------------------------------------------------------------
-- 2) Calcula as datas
-- -----------------------------------------------------------------------------
-- 30 dias: um período só, do dia 1 do mês base.
UPDATE tmp_usufruto_auto
   SET qtd_dias_p1 = 30,
       inicio_p1   = MAKEDATE(@ano, 1) + INTERVAL (mes_base - 1) MONTH,
       fim_p1      = MAKEDATE(@ano, 1) + INTERVAL (mes_base - 1) MONTH + INTERVAL 29 DAY
 WHERE direito = 30;

-- 40 dias: 20 no 1º semestre + 20 no 2º semestre (mês base e o mês espelho).
UPDATE tmp_usufruto_auto
   SET qtd_dias_p1 = 20,
       inicio_p1   = MAKEDATE(@ano, 1) + INTERVAL (IF(mes_base <= 6, mes_base, mes_base - 6) - 1) MONTH,
       fim_p1      = MAKEDATE(@ano, 1) + INTERVAL (IF(mes_base <= 6, mes_base, mes_base - 6) - 1) MONTH + INTERVAL 19 DAY,
       qtd_dias_p2 = 20,
       inicio_p2   = MAKEDATE(@ano, 1) + INTERVAL (IF(mes_base <= 6, mes_base + 6, mes_base) - 1) MONTH,
       fim_p2      = MAKEDATE(@ano, 1) + INTERVAL (IF(mes_base <= 6, mes_base + 6, mes_base) - 1) MONTH + INTERVAL 19 DAY
 WHERE direito = 40;


-- -----------------------------------------------------------------------------
-- 3) Valida as datas com as mesmas regras do sistema. Quem tiver erro NÃO é
--    gravado e aparece na conferência com o motivo.
-- -----------------------------------------------------------------------------
UPDATE tmp_usufruto_auto
   SET erro = CASE
       WHEN @usuario_id IS NULL
            THEN 'CPF do usuário não encontrado em sigdp_user: troque o @cpf no topo do script'
       WHEN inicio_p1 IS NULL OR fim_p1 IS NULL
            THEN 'Sem data calculada'
       WHEN YEAR(inicio_p1) <> @ano OR YEAR(fim_p1) <> @ano
         OR (inicio_p2 IS NOT NULL AND (YEAR(inicio_p2) <> @ano OR YEAR(fim_p2) <> @ano))
            THEN CONCAT('Datas fora de ', @ano)
       WHEN DATEDIFF(fim_p1, inicio_p1) + 1 <> qtd_dias_p1
         OR (inicio_p2 IS NOT NULL AND DATEDIFF(fim_p2, inicio_p2) + 1 <> qtd_dias_p2)
            THEN 'Quantidade de dias não bate com as datas'
       WHEN COALESCE(qtd_dias_p1, 0) + COALESCE(qtd_dias_p2, 0) <> direito
            THEN 'Soma dos dias diferente do direito'
       WHEN direito = 30 AND qtd_dias_p2 IS NOT NULL
            THEN 'Período a mais para 30 dias'
       WHEN direito = 40 AND (MONTH(inicio_p1) > 6 OR MONTH(inicio_p2) < 7 OR inicio_p2 <= fim_p1)
            THEN '40 dias: tem de ser um período em cada semestre, em ordem'
       ELSE NULL
   END;


-- -----------------------------------------------------------------------------
-- 4) Grava (pedido já validado) e sincroniza na tabela sigdp_paf
-- -----------------------------------------------------------------------------
START TRANSACTION;

INSERT INTO sigdp_paf_ferias_plano
    (militar_id, usuario_id, ano_referencia, direito_total_dias,
     qtd_dias_p1, inicio_p1, fim_p1, mes_usufruto_p1,
     qtd_dias_p2, inicio_p2, fim_p2, mes_usufruto_p2,
     qtd_dias_p3, inicio_p3, fim_p3, mes_usufruto_p3,
     status, motivo_indeferimento, observacao_militar,
     avaliado_por_user_id, avaliado_em,
     alterado_pela_chefia, motivo_alteracao, periodos_originais,
     created_at, updated_at)
SELECT t.militar_id, @usuario_id, @ano, t.direito,
       t.qtd_dias_p1, t.inicio_p1, t.fim_p1, MONTH(t.inicio_p1),
       t.qtd_dias_p2, t.inicio_p2, t.fim_p2, IF(t.inicio_p2 IS NULL, NULL, MONTH(t.inicio_p2)),
       NULL, NULL, NULL, NULL,
       @status, NULL, NULL,
       @usuario_id, @agora,
       1, @motivo, NULL,
       @agora, @agora
FROM tmp_usufruto_auto t
WHERE t.erro IS NULL;

-- sigdp_paf: atualiza a linha do ano se existir (só existem linhas sem datas,
-- as com datas ficaram de fora no passo 1) ...
UPDATE sigdp_paf x
JOIN tmp_usufruto_auto t ON t.militar_id = x.militar_id AND t.erro IS NULL
   SET x.mes_usufruto              = ELT(MONTH(t.inicio_p1), 'Janeiro','Fevereiro','Março','Abril','Maio','Junho',
                                         'Julho','Agosto','Setembro','Outubro','Novembro','Dezembro'),
       x.qtd_dias_primeiro_periodo = t.qtd_dias_p1,
       x.primeiro_periodo_ferias   = t.inicio_p1,
       x.fim_primeiro_periodo      = t.fim_p1,
       x.qtd_dias_segundo_periodo  = t.qtd_dias_p2,
       x.segundo_periodo_ferias    = t.inicio_p2,
       x.fim_segundo_periodo       = t.fim_p2,
       x.qtd_dias_terceiro_periodo = NULL,
       x.terceiro_periodo_ferias   = NULL,
       x.fim_terceiro_periodo      = NULL,
       x.usuario_id                = @usuario_id,
       x.data_alteracao            = @agora
 WHERE x.ano_referencia = @ano;

-- ... e cria a linha para quem ainda não tem.
INSERT INTO sigdp_paf
    (militar_id, ano_referencia, mes_usufruto,
     qtd_dias_primeiro_periodo, primeiro_periodo_ferias, fim_primeiro_periodo,
     qtd_dias_segundo_periodo, segundo_periodo_ferias, fim_segundo_periodo,
     usuario_id, data_alteracao)
SELECT t.militar_id, @ano,
       ELT(MONTH(t.inicio_p1), 'Janeiro','Fevereiro','Março','Abril','Maio','Junho',
           'Julho','Agosto','Setembro','Outubro','Novembro','Dezembro'),
       t.qtd_dias_p1, t.inicio_p1, t.fim_p1,
       t.qtd_dias_p2, t.inicio_p2, t.fim_p2,
       @usuario_id, @agora
FROM tmp_usufruto_auto t
WHERE t.erro IS NULL
  AND NOT EXISTS (SELECT 1 FROM sigdp_paf x
                   WHERE x.militar_id = t.militar_id AND x.ano_referencia = @ano);

COMMIT;


-- -----------------------------------------------------------------------------
-- 5) CONFERÊNCIA (só leitura)
-- -----------------------------------------------------------------------------
-- 5a) Resumo: quantos foram lançados e quantos ficaram com erro.
SELECT CASE WHEN erro IS NULL THEN 'Lançado e validado' ELSE CONCAT('NÃO lançado: ', erro) END AS resultado,
       SUM(civil = 0) AS militares,
       SUM(civil = 1) AS civis,
       SUM(mes_recebimento IS NULL OR mes_recebimento NOT BETWEEN 1 AND 12) AS sem_mes_recebimento_marco,
       SUM(direito = 40) AS com_40_dias,
       COUNT(*) AS total
FROM tmp_usufruto_auto
GROUP BY resultado;

-- 5b) Lista de cada um, com as datas lançadas.
SELECT t.militar_id, t.nome, IF(t.civil = 1, 'CIVIL', 'MILITAR') AS tipo,
       t.mes_recebimento, t.direito,
       DATE_FORMAT(t.inicio_p1, '%d/%m/%Y') AS inicio_p1, DATE_FORMAT(t.fim_p1, '%d/%m/%Y') AS fim_p1,
       DATE_FORMAT(t.inicio_p2, '%d/%m/%Y') AS inicio_p2, DATE_FORMAT(t.fim_p2, '%d/%m/%Y') AS fim_p2,
       COALESCE(t.erro, 'OK') AS situacao
FROM tmp_usufruto_auto t
ORDER BY t.erro IS NULL, t.nome;

-- 5c) Ativos que continuam SEM pedido de usufruto no ano (devem ser só os
--     que já tinham datas na sigdp_paf ou os com erro acima).
SELECT sp.id, sp.nome
FROM servidor_publico sp
JOIN sigdp_militar sm ON sm.id = sp.id
WHERE sp.ativo = 1
  AND NOT EXISTS (SELECT 1 FROM sigdp_paf_ferias_plano p
                   WHERE p.militar_id = sp.id AND p.ano_referencia = @ano)
ORDER BY sp.nome;


-- -----------------------------------------------------------------------------
-- 6) DESFAZER (opcional) — tira os "-- " das 5 linhas abaixo e rode só elas.
--    Apaga só o que este script lançou (pelo motivo gravado) e limpa as datas
--    na sigdp_paf desses militares (antes elas estavam vazias).
-- -----------------------------------------------------------------------------
-- SET @ano = 2027; SET @motivo = 'Não enviou as datas de usufruto; lançado pela DP a partir do mês de recebimento (sem mês de recebimento: a partir de 01/03).';
-- START TRANSACTION;
-- UPDATE sigdp_paf x JOIN sigdp_paf_ferias_plano p ON p.militar_id = x.militar_id AND p.ano_referencia = @ano AND p.motivo_alteracao = @motivo AND p.status = 'aprovado_chefe' SET x.mes_usufruto = NULL, x.qtd_dias_primeiro_periodo = NULL, x.primeiro_periodo_ferias = NULL, x.fim_primeiro_periodo = NULL, x.qtd_dias_segundo_periodo = NULL, x.segundo_periodo_ferias = NULL, x.fim_segundo_periodo = NULL WHERE x.ano_referencia = @ano;
-- DELETE FROM sigdp_paf_ferias_plano WHERE ano_referencia = @ano AND motivo_alteracao = @motivo AND status = 'aprovado_chefe';
-- COMMIT;
