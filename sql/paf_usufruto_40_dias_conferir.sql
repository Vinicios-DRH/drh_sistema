-- MySQL 5.7 — SÓ CONSULTA (não altera nada).
-- Pedidos de usufruto do PAF gravados com um direito diferente do atual:
-- ex.: o militar enviou 30 dias e depois entrou na lista dos 40 dias (raio-X).
-- As datas não dá para converter sozinhas (40 = 20 + 20, um em cada semestre):
-- o militar reenvia em /paf/usufruto ou a chefia usa "Alterar período".
-- Os que já estão 'validado' (homologados pela DP) se corrigem no SIGA.

SELECT p.id                       AS plano_id,
       p.militar_id,
       sp.nome                   AS nome,
       p.ano_referencia,
       p.direito_total_dias       AS direito_gravado,
       CASE WHEN f40.militar_id IS NULL THEN 30 ELSE 40 END AS direito_atual,
       p.qtd_dias_p1, p.inicio_p1, p.qtd_dias_p2, p.inicio_p2, p.qtd_dias_p3, p.inicio_p3,
       p.status
FROM sigdp_paf_ferias_plano p
JOIN servidor_publico sp ON sp.id = p.militar_id
LEFT JOIN (SELECT DISTINCT militar_id FROM sigdp_ferias_40_dias WHERE ativo = 1) f40
       ON f40.militar_id = p.militar_id
WHERE p.ano_referencia >= 2027
  AND (COALESCE(p.direito_total_dias, 30) <> CASE WHEN f40.militar_id IS NULL THEN 30 ELSE 40 END
       OR COALESCE(p.qtd_dias_p1, 0) + COALESCE(p.qtd_dias_p2, 0) + COALESCE(p.qtd_dias_p3, 0)
          <> CASE WHEN f40.militar_id IS NULL THEN 30 ELSE 40 END)
ORDER BY p.ano_referencia, sp.nome;
