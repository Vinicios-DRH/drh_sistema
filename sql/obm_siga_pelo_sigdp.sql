-- =====================================================================
-- OBM do SIGA (servidor_publico.obm_id) = OBM 1 do SIGDP (/militares)
-- MySQL 5.7. Rodar DEPOIS de sql/obm_reverter_sincronizacao.sql.
--
-- Por enquanto o SIGDP é o mais atualizado; o SIGA (banco principal, que
-- depois vira o oficial) passa a ter as OBMs dele. Daqui pra frente a troca
-- de OBM 1 em /militares já grava no SIGA sozinha (hook em models.py) e as
-- contas seguem o /militares (src/services/sync_obm_contas.py).
--
-- Rode um passo por vez no phpMyAdmin. Os SELECT só mostram; os
-- UPDATE/DELETE mudam. Faça backup antes de:
--   sigdp_militar_obm_funcao, servidor_publico, sigdp_user
-- =====================================================================


-- ---------------------------------------------------------------------
-- PASSO A: desfazer também o que a reversão deixou com o SIGA
-- ---------------------------------------------------------------------
-- A reversão manteve o vínculo da rotina onde havia transferência no SIGA
-- mais nova que o /militares. Como o SIGDP é o mais atualizado, esses
-- também voltam para a OBM que estava no /militares.
SET @momento = '2026-12-15 13:31:00.529523';

DROP TABLE IF EXISTS rev_sync_obm_resto;
CREATE TABLE rev_sync_obm_resto (
    novo_id    INT PRIMARY KEY,
    militar_id INT NOT NULL,
    momento    DATETIME(6) NOT NULL,
    KEY (militar_id)
);
INSERT INTO rev_sync_obm_resto (novo_id, militar_id, momento)
SELECT novo.id, novo.militar_id, novo.data_criacao
FROM sigdp_militar_obm_funcao novo
WHERE novo.tipo = 1
  AND novo.data_fim IS NULL
  AND novo.militar_id IS NOT NULL
  AND novo.data_criacao = @momento
  AND EXISTS (SELECT 1 FROM sigdp_militar_obm_funcao a
              WHERE a.militar_id = novo.militar_id AND a.tipo = 1
                AND a.data_fim = novo.data_criacao AND a.id < novo.id);

-- CONFERIR (os que tinham ficado com o SIGA)
SELECT sp.nome, o_rot.sigla AS obm_da_rotina, o_ant.sigla AS volta_para
FROM rev_sync_obm_resto t
JOIN servidor_publico sp ON sp.id = t.militar_id
JOIN sigdp_militar_obm_funcao novo ON novo.id = t.novo_id
JOIN sigdp_militar_obm_funcao a
  ON a.militar_id = t.militar_id AND a.tipo = 1
 AND a.data_fim = t.momento AND a.id < t.novo_id
LEFT JOIN obm o_rot ON o_rot.id = novo.obm_id
LEFT JOIN obm o_ant ON o_ant.id = a.obm_id
ORDER BY sp.nome;

START TRANSACTION;
UPDATE sigdp_militar_obm_funcao a
JOIN rev_sync_obm_resto t
  ON a.militar_id = t.militar_id AND a.tipo = 1
 AND a.data_fim = t.momento AND a.id < t.novo_id
SET a.data_fim = NULL;

DELETE a
FROM sigdp_militar_obm_funcao a
JOIN rev_sync_obm_resto t ON t.novo_id = a.id;
COMMIT;

DROP TABLE IF EXISTS rev_sync_obm_resto;


-- ---------------------------------------------------------------------
-- PASSO B: SIGA recebe a OBM 1 do /militares
-- ---------------------------------------------------------------------
DROP TABLE IF EXISTS rev_obm1_sigdp;
CREATE TABLE rev_obm1_sigdp (
    militar_id INT PRIMARY KEY,
    obm_sigdp INT NOT NULL
);
INSERT INTO rev_obm1_sigdp (militar_id, obm_sigdp)
SELECT m.militar_id, m.obm_id
FROM sigdp_militar_obm_funcao m
JOIN (SELECT MAX(id) AS mof_id
      FROM sigdp_militar_obm_funcao
      WHERE tipo = 1 AND data_fim IS NULL AND militar_id IS NOT NULL
      GROUP BY militar_id) ult ON ult.mof_id = m.id
WHERE m.obm_id IS NOT NULL;

-- CONFERIR: quem muda de OBM no SIGA
SELECT sp.id, sp.nome, o_siga.sigla AS obm_siga_hoje, o_sigdp.sigla AS obm_siga_fica
FROM servidor_publico sp
JOIN rev_obm1_sigdp v ON v.militar_id = sp.id
LEFT JOIN obm o_siga  ON o_siga.id  = sp.obm_id
LEFT JOIN obm o_sigdp ON o_sigdp.id = v.obm_sigdp
WHERE NOT (sp.obm_id <=> v.obm_sigdp)
ORDER BY sp.nome;

UPDATE servidor_publico sp
JOIN rev_obm1_sigdp v ON v.militar_id = sp.id
SET sp.obm_id = v.obm_sigdp
WHERE NOT (sp.obm_id <=> v.obm_sigdp);


-- ---------------------------------------------------------------------
-- PASSO C: contas (OBM 1 = /militares). O SIGDP publicado já faz isso
-- sozinho a cada 5 minutos; este passo só adianta.
-- ---------------------------------------------------------------------
UPDATE sigdp_user u
JOIN servidor_publico sp
  ON sp.id = u.militar_id
  OR (u.militar_id IS NULL AND sp.cpf = u.cpf_norm)
JOIN rev_obm1_sigdp v ON v.militar_id = sp.id
SET u.obm_id_1 = v.obm_sigdp
WHERE (u.tipo_perfil IS NULL OR u.tipo_perfil <> 'EXTERNO')
  AND NOT (u.obm_id_1 <=> v.obm_sigdp);

DROP TABLE IF EXISTS rev_obm1_sigdp;
