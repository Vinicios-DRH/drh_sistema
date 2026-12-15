-- Conferência (só leitura): OBM do SIGDP x lotação do SIGA.
-- Depois do deploy a sincronização roda sozinha (a cada 5 min e ao abrir
-- /usuarios); as duas consultas devem voltar vazias em seguida.

-- 1) Militares cuja OBM 1 vigente no SIGDP é diferente da lotação no SIGA
SELECT sp.id, sp.nome, o_siga.sigla AS lotacao_siga, o_sigdp.sigla AS obm1_sigdp
FROM servidor_publico sp
JOIN sigdp_militar sm ON sm.id = sp.id
LEFT JOIN (
    SELECT militar_id, MAX(id) AS mof_id
    FROM sigdp_militar_obm_funcao
    WHERE tipo = 1 AND data_fim IS NULL
    GROUP BY militar_id
) ult ON ult.militar_id = sp.id
LEFT JOIN sigdp_militar_obm_funcao mof ON mof.id = ult.mof_id
LEFT JOIN obm o_siga ON o_siga.id = sp.obm_id
LEFT JOIN obm o_sigdp ON o_sigdp.id = mof.obm_id
WHERE sp.obm_id IS NOT NULL
  AND (mof.obm_id IS NULL OR mof.obm_id <> sp.obm_id)
ORDER BY sp.nome;

-- 2) Contas (ligadas pela ficha) com OBM 1 diferente da lotação no SIGA
SELECT u.id, u.nome, u.tipo_perfil, o_conta.sigla AS obm1_conta, o_siga.sigla AS lotacao_siga
FROM sigdp_user u
JOIN servidor_publico sp ON sp.id = u.militar_id
LEFT JOIN obm o_conta ON o_conta.id = u.obm_id_1
LEFT JOIN obm o_siga ON o_siga.id = sp.obm_id
WHERE sp.obm_id IS NOT NULL
  AND (u.tipo_perfil IS NULL OR u.tipo_perfil <> 'EXTERNO')
  AND (u.obm_id_1 IS NULL OR u.obm_id_1 <> sp.obm_id)
ORDER BY u.nome;
