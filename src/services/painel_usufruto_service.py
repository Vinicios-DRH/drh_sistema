"""Painel do PAF: quem já mandou as datas de usufruto e em que pé está.

Pensado para ficar aberto o dia todo, atualizando a cada 10 s, sem pesar no
servidor (IIS + waitress + MySQL 5.7):

- Uma consulta só, sem N+1: ficha do SIGA (`servidor_publico` + `militar`)
  com LEFT JOIN no plano do ano (`sigdp_paf_ferias_plano`, chave única
  militar+ano). Nada de ORM carregando objetos.
- O resultado fica em cache no processo por `CACHE_SEGUNDOS`: com 1 ou 30
  telas abertas, o banco é consultado no máximo uma vez a cada 10 s. Um lock
  impede que várias requisições refaçam a consulta ao mesmo tempo.
- O JSON é serializado e comprimido (gzip, ~10x menor) uma vez por versão.
- Cada resultado tem uma `versao` (hash do conteúdo). A tela manda a versão
  que já tem; se nada mudou, a resposta é um 304 sem corpo.
"""
from __future__ import annotations

import gzip
import hashlib
import json
import threading
import time
from datetime import datetime

from sqlalchemy import inspect, text

from src import database
from src.models import now_manaus_naive

CACHE_SEGUNDOS = 10

# Categorias do painel (status do plano -> categoria).
CAT_AGUARDANDO = "aguardando_chefia"
CAT_DEFERIDO = "deferido_chefia"
CAT_HOMOLOGADO = "homologado_dp"
CAT_INDEFERIDO = "indeferido"
CAT_NAO_PREENCHEU = "nao_preencheu"

STATUS_PARA_CATEGORIA = {
    "pendente": CAT_AGUARDANDO, "enviado": CAT_AGUARDANDO, "aguardando": CAT_AGUARDANDO,
    "em_analise": CAT_AGUARDANDO,
    "aprovado_chefe": CAT_DEFERIDO, "aprovado": CAT_DEFERIDO,
    "validado": CAT_HOMOLOGADO,
    "indeferido": CAT_INDEFERIDO, "indeferido_chefe": CAT_INDEFERIDO, "reprovado_chefe": CAT_INDEFERIDO,
}

ROTULOS = {
    CAT_AGUARDANDO: "Aguardando a chefia",
    CAT_DEFERIDO: "Deferido pela chefia",
    CAT_HOMOLOGADO: "Homologado pela DP",
    CAT_INDEFERIDO: "Indeferido",
    CAT_NAO_PREENCHEU: "Não preencheu",
}

# Hierarquia (ids de posto_graduacao do SIGA): CEL primeiro, civil por último.
ORDEM_POSTO = {14: 1, 13: 2, 12: 3, 11: 4, 10: 5, 9: 6, 18: 7, 8: 8, 7: 9, 6: 10,
               5: 11, 4: 12, 3: 13, 16: 14, 2: 15, 1: 16, 17: 17}
TIPO_CIVIL = 2

_SQL = text("""
    SELECT sp.id, sp.nome, sp.telefone_celular AS telefone, sp.tipo_servidor_id AS tipo,
           m.posto_graduacao_id AS pg_id, pg.sigla AS posto, q.sigla AS quadro, o.sigla AS obm,
           p.id AS plano_id, p.status, p.updated_at, p.created_at
    FROM servidor_publico sp
    JOIN sigdp_militar sm ON sm.id = sp.id
    LEFT JOIN militar m ON m.id = sp.id
    LEFT JOIN posto_graduacao pg ON pg.id = m.posto_graduacao_id
    LEFT JOIN quadro q ON q.id = m.quadro_id
    LEFT JOIN obm o ON o.id = sp.obm_id
    LEFT JOIN sigdp_paf_ferias_plano p ON p.militar_id = sp.id AND p.ano_referencia = :ano
    WHERE sp.ativo = 1
""")

_cache: dict[int, tuple[float, "Pacote"]] = {}
_lock = threading.Lock()
_indice_verificado = False


def garantir_indice_plano() -> None:
    """O LEFT JOIN usa (militar_id, ano_referencia). O banco do SIGDP já tem o
    índice único `idx_paf_ferias_plano_militar_ano`; se faltar, cria uma vez."""
    global _indice_verificado
    if _indice_verificado:
        return
    _indice_verificado = True
    try:
        indices = inspect(database.engine).get_indexes("sigdp_paf_ferias_plano")
        if not any([c.lower() for c in (i.get("column_names") or [])][:2] == ["militar_id", "ano_referencia"]
                   for i in indices):
            database.session.execute(text(
                "ALTER TABLE sigdp_paf_ferias_plano ADD INDEX idx_painel_usufruto (militar_id, ano_referencia)"))
            database.session.commit()
    except Exception:
        database.session.rollback()


def _fmt_data(valor) -> str:
    return valor.strftime("%d/%m/%Y %H:%M") if isinstance(valor, datetime) else ""


def _montar(ano: int) -> dict:
    garantir_indice_plano()
    linhas = database.session.execute(_SQL, {"ano": ano}).mappings().all()

    por_id: dict[int, dict] = {}
    for l in linhas:
        atual = por_id.get(l["id"])
        # chave única militar+ano: só por garantia, vale o plano mais novo
        if atual is not None and (l["plano_id"] or 0) <= (atual["_plano_id"] or 0):
            continue
        civil = l["tipo"] == TIPO_CIVIL
        cat = (STATUS_PARA_CATEGORIA.get((l["status"] or "pendente").strip().lower(), CAT_AGUARDANDO)
               if l["plano_id"] else CAT_NAO_PREENCHEU)
        por_id[l["id"]] = {
            "_plano_id": l["plano_id"],
            "id": l["id"],
            "posto": "CIVIL" if civil else (l["posto"] or "—"),
            "quadro": l["quadro"] or ("—" if not civil else ""),
            "nome": l["nome"] or "",
            "obm": l["obm"] or "",
            "telefone": l["telefone"] or "",
            "status": cat,
            "atualizado": _fmt_data(l["updated_at"] or l["created_at"]),
            "_ordem": 99 if civil else ORDEM_POSTO.get(l["pg_id"], 50),
        }

    itens = sorted(por_id.values(), key=lambda i: (i["_ordem"], i["nome"]))
    contagem = {c: 0 for c in ROTULOS}
    for i in itens:
        contagem[i["status"]] += 1
        i.pop("_plano_id")
        i.pop("_ordem")

    total = len(itens)
    civis = sum(1 for i in itens if i["posto"] == "CIVIL")
    enviaram = total - contagem[CAT_NAO_PREENCHEU]

    def pct(n):
        return round(100.0 * n / total, 1) if total else 0.0

    corpo = {
        "ano": ano,
        "efetivo": {"total": total, "militares": total - civis, "civis": civis},
        "contagem": contagem,
        "percentual": {c: pct(n) for c, n in contagem.items()},
        "enviaram": {"total": enviaram, "percentual": pct(enviaram)},
        "rotulos": ROTULOS,
        "itens": itens,
    }
    versao = hashlib.sha1(json.dumps(corpo, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]
    corpo["versao"] = versao
    corpo["gerado_em"] = now_manaus_naive().strftime("%d/%m/%Y %H:%M:%S")
    return corpo


class Pacote:
    """O JSON pronto (e já comprimido) de um ano, para não refazer a cada tela."""
    __slots__ = ("versao", "corpo", "json", "gzip")

    def __init__(self, corpo: dict):
        self.versao = corpo["versao"]
        self.corpo = corpo
        self.json = json.dumps(corpo, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.gzip = gzip.compress(self.json, compresslevel=6)


def dados_painel(ano: int) -> Pacote:
    """Dados do painel do ano, do cache se tiver menos de CACHE_SEGUNDOS."""
    em_cache = _cache.get(ano)
    if em_cache and time.monotonic() - em_cache[0] < CACHE_SEGUNDOS:
        return em_cache[1]
    with _lock:
        em_cache = _cache.get(ano)  # outra requisição pode ter acabado de montar
        if em_cache and time.monotonic() - em_cache[0] < CACHE_SEGUNDOS:
            return em_cache[1]
        corpo = _montar(ano)
        if em_cache and em_cache[1].versao == corpo["versao"]:
            pacote = em_cache[1]  # nada mudou: reaproveita o JSON já comprimido
        else:
            pacote = Pacote(corpo)
        _cache[ano] = (time.monotonic(), pacote)
        return pacote
