-- =====================================================================
-- REVERTER a sincronização automática de OBM (PR 25) e MESCLAR com o SIGA
-- MySQL 5.7. Rode DEPOIS de publicar o PR 26 (que desliga a rotina),
-- senão ela desfaz tudo de novo em até 5 minutos.
--
-- O que a rotina fez (só no SIGDP; servidor_publico do SIGA não foi tocado):
--   * pôs data_fim nos vínculos de OBM 1 (sigdp_militar_obm_funcao tipo 1)
--     que eram diferentes da lotação do SIGA;
--   * criou um vínculo novo na OBM do SIGA, função MILITAR/CIVIL, com
--     data_criacao = o mesmo instante do data_fim acima;
--   * trocou o obm_id_1 das contas (sigdp_user) pela lotação do SIGA.
--
-- Rode um passo por vez (cada passo funciona sozinho no phpMyAdmin; as
-- tabelas rev_* guardam o que um passo passa pro outro e são apagadas no
-- fim). Os SELECT só mostram; os UPDATE/DELETE mudam.
-- Antes de tudo, faça backup das 3 tabelas:
--   sigdp_militar_obm_funcao, sigdp_user, servidor_publico
-- =====================================================================

-- ---------------------------------------------------------------------
-- PASSO 1 (inclui a linha SET abaixo)
-- ---------------------------------------------------------------------
-- Instante EXATO da rodada da rotina, com microssegundos (as colunas são
-- DATETIME(6)). Ela grava o mesmo instante no data_fim dos vínculos que
-- encerrou e no data_criacao dos que criou. Para achar:
--   SELECT data_criacao, COUNT(*) qtd FROM sigdp_militar_obm_funcao
--   WHERE tipo = 1 AND data_criacao >= '2026-12-15' GROUP BY data_criacao
--   ORDER BY qtd DESC;
-- Em produção foi uma rodada só: 321 criados e 295 encerrados às 13:31:00.529523.
SET @momento = '2026-12-15 13:31:00.529523';

-- Achar os vínculos criados pela rotina (ainda vigentes).
DROP TABLE IF EXISTS rev_sync_obm;
CREATE TABLE rev_sync_obm (
    novo_id    INT PRIMARY KEY,
    militar_id INT NOT NULL,
    obm_siga   INT NULL,
    momento    DATETIME(6) NOT NULL,
    tinha_antigo TINYINT(1) NOT NULL DEFAULT 0,
    antigo_desde DATETIME(6) NULL,  -- desde quando valia o vínculo do /militares
    ultima_mov_siga DATE NULL,      -- última transferência válida no SIGA
    reverter TINYINT(1) NOT NULL DEFAULT 0,
    KEY (militar_id)
);

INSERT INTO rev_sync_obm (novo_id, militar_id, obm_siga, momento)
SELECT novo.id, novo.militar_id, novo.obm_id, novo.data_criacao
FROM sigdp_militar_obm_funcao novo
WHERE novo.tipo = 1
  AND novo.data_fim IS NULL
  AND novo.militar_id IS NOT NULL
  AND novo.data_criacao = @momento;

-- Marca quem tinha um vínculo antigo encerrado pela rotina naquele instante.
UPDATE rev_sync_obm t
JOIN sigdp_militar_obm_funcao a
  ON a.militar_id = t.militar_id AND a.tipo = 1
 AND a.data_fim = t.momento AND a.id < t.novo_id
SET t.tinha_antigo = 1,
    t.antigo_desde = a.data_criacao;

-- Data real da última transferência no SIGA (data_movimentacao/BG, não
-- criado_em: as importadas do legado têm criado_em = dia da importação).
UPDATE rev_sync_obm t
JOIN (SELECT militar_id, MAX(COALESCE(data_movimentacao, data_bg, DATE(criado_em))) AS em
      FROM movimentacao WHERE cancelada = 0 GROUP BY militar_id) mv
  ON mv.militar_id = t.militar_id
SET t.ultima_mov_siga = mv.em;

-- Mesclagem: volta o /militares, a não ser que a transferência no SIGA
-- seja mais nova que o vínculo do /militares (aí o SIGA estava certo).
UPDATE rev_sync_obm
SET reverter = 1
WHERE tinha_antigo = 1
  AND (ultima_mov_siga IS NULL
       OR ultima_mov_siga <= DATE(COALESCE(antigo_desde, '1900-01-01')));

-- CONFERIR: obm_do_militares = OBM que estava no /militares.
-- fica = o que vai valer depois do passo 2.
SELECT sp.nome,
       o_ant.sigla   AS obm_do_militares,
       t.antigo_desde AS vinculo_desde,
       o_siga.sigla  AS obm_do_siga,
       t.ultima_mov_siga,
       IF(t.reverter = 1, 'volta /militares', 'fica SIGA (transferência mais nova)') AS fica,
       t.novo_id, a.id AS antigo_id
FROM rev_sync_obm t
JOIN servidor_publico sp ON sp.id = t.militar_id
JOIN sigdp_militar_obm_funcao a
  ON a.militar_id = t.militar_id AND a.tipo = 1
 AND a.data_fim = t.momento AND a.id < t.novo_id
LEFT JOIN obm o_siga ON o_siga.id = t.obm_siga
LEFT JOIN obm o_ant  ON o_ant.id  = a.obm_id
ORDER BY t.reverter, sp.nome;

-- Quantos: total; revertidos; mantidos porque o SIGA é mais novo; e os que
-- não tinham vínculo nenhum no SIGDP (só ganharam o do SIGA; ficam).
SELECT COUNT(*) AS total,
       SUM(reverter) AS revertidos,
       SUM(tinha_antigo - reverter) AS siga_mais_novo_ficam,
       SUM(1 - tinha_antigo) AS sem_vinculo_antes_ficam
FROM rev_sync_obm;


-- ---------------------------------------------------------------------
-- PASSO 2: reverter (reabre o antigo e apaga o criado pela rotina)
-- ---------------------------------------------------------------------
START TRANSACTION;

UPDATE sigdp_militar_obm_funcao a
JOIN rev_sync_obm t
  ON a.militar_id = t.militar_id AND a.tipo = 1
 AND a.data_fim = t.momento AND a.id < t.novo_id
SET a.data_fim = NULL
WHERE t.reverter = 1;

DELETE a
FROM sigdp_militar_obm_funcao a
JOIN rev_sync_obm t ON t.novo_id = a.id
WHERE t.reverter = 1;

COMMIT;


-- ---------------------------------------------------------------------
-- PASSO 3: mesclar a lotação no SIGA (o /militares vale, salvo
-- transferência registrada no SIGA depois do vínculo do SIGDP)
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS rev_obm_vigente;
CREATE TABLE rev_obm_vigente (
    militar_id INT PRIMARY KEY,
    mof_id INT NOT NULL,
    obm_sigdp INT NULL,
    desde DATETIME(6) NULL
);
INSERT INTO rev_obm_vigente (militar_id, mof_id, obm_sigdp, desde)
SELECT m.militar_id, m.id, m.obm_id, m.data_criacao
FROM sigdp_militar_obm_funcao m
JOIN (SELECT militar_id, MAX(id) AS mof_id
      FROM sigdp_militar_obm_funcao
      WHERE tipo = 1 AND data_fim IS NULL AND militar_id IS NOT NULL
      GROUP BY militar_id) ult ON ult.mof_id = m.id;

DROP TABLE IF EXISTS rev_ultima_mov;
-- Data real da transferência (data_movimentacao/BG), não criado_em: as
-- movimentações importadas do legado têm criado_em = dia da importação.
CREATE TABLE rev_ultima_mov (militar_id INT PRIMARY KEY, em DATE NULL);
INSERT INTO rev_ultima_mov (militar_id, em)
SELECT militar_id, MAX(COALESCE(data_movimentacao, data_bg, DATE(criado_em)))
FROM movimentacao
WHERE cancelada = 0 GROUP BY militar_id;

-- CONFERIR: onde SIGDP e SIGA discordam e quem vence.
SELECT sp.nome,
       o_sigdp.sigla AS obm_sigdp, v.desde AS vinculo_sigdp_desde,
       o_siga.sigla  AS obm_siga,  um.em  AS ultima_movimentacao_siga,
       CASE WHEN um.em IS NOT NULL AND um.em > DATE(COALESCE(v.desde, '1900-01-01'))
            THEN 'SIGA (transferência mais nova)' ELSE 'SIGDP' END AS vence
FROM rev_obm_vigente v
JOIN servidor_publico sp ON sp.id = v.militar_id
LEFT JOIN rev_ultima_mov um ON um.militar_id = v.militar_id
LEFT JOIN obm o_sigdp ON o_sigdp.id = v.obm_sigdp
LEFT JOIN obm o_siga  ON o_siga.id  = sp.obm_id
WHERE v.obm_sigdp IS NOT NULL
  AND NOT (sp.obm_id <=> v.obm_sigdp)
ORDER BY vence, sp.nome;

-- Aplica onde o SIGDP vence: a lotação do SIGA passa a ser a do /militares.
UPDATE servidor_publico sp
JOIN rev_obm_vigente v ON v.militar_id = sp.id
LEFT JOIN rev_ultima_mov um ON um.militar_id = sp.id
SET sp.obm_id = v.obm_sigdp
WHERE v.obm_sigdp IS NOT NULL
  AND NOT (sp.obm_id <=> v.obm_sigdp)
  AND (um.em IS NULL OR um.em <= DATE(COALESCE(v.desde, '1900-01-01')));

-- Onde o SIGA vence (transferência no SIGA mais nova que o vínculo do
-- SIGDP) nada muda aqui: a lista acima mostra esses casos para conferir
-- e, se for o caso, trocar a OBM pela ficha do militar no SIGDP.


-- ---------------------------------------------------------------------
-- PASSO 4: OBM 1 das contas = vínculo de OBM 1 do /militares
-- (usa rev_obm_vigente do passo 3)
-- ---------------------------------------------------------------------
-- CONFERIR
SELECT u.id, u.nome, u.tipo_perfil, o_conta.sigla AS obm1_hoje, o_mil.sigla AS obm1_fica
FROM sigdp_user u
JOIN servidor_publico sp
  ON sp.id = u.militar_id
  OR (u.militar_id IS NULL AND sp.cpf = u.cpf_norm)
JOIN rev_obm_vigente v ON v.militar_id = sp.id
LEFT JOIN obm o_conta ON o_conta.id = u.obm_id_1
LEFT JOIN obm o_mil   ON o_mil.id   = v.obm_sigdp
WHERE (u.tipo_perfil IS NULL OR u.tipo_perfil <> 'EXTERNO')
  AND v.obm_sigdp IS NOT NULL
  AND NOT (u.obm_id_1 <=> v.obm_sigdp)
ORDER BY u.nome;

UPDATE sigdp_user u
JOIN servidor_publico sp
  ON sp.id = u.militar_id
  OR (u.militar_id IS NULL AND sp.cpf = u.cpf_norm)
JOIN rev_obm_vigente v ON v.militar_id = sp.id
SET u.obm_id_1 = v.obm_sigdp
WHERE (u.tipo_perfil IS NULL OR u.tipo_perfil <> 'EXTERNO')
  AND v.obm_sigdp IS NOT NULL
  AND NOT (u.obm_id_1 <=> v.obm_sigdp);


-- ---------------------------------------------------------------------
-- PASSO 5: limpeza
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS rev_sync_obm;
DROP TABLE IF EXISTS rev_obm_vigente;
DROP TABLE IF EXISTS rev_ultima_mov;
