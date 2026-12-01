"""O militar do SIGDP é a ficha do SIGA: leitura e gravação vão para as tabelas do SIGA.
Rodar na raiz do SIGDP com DATABASE_URL apontando para o banco unificado.
Tudo é desfeito no fim (rollback)."""
import logging, os, sys, warnings
logging.disable(logging.CRITICAL); warnings.filterwarnings("ignore")
sys.path.insert(0, os.getcwd())
from sqlalchemy import text
from src import app, database
from src.models import Militar, Paf
ok = True
def checa(cond, msg):
    global ok; ok &= bool(cond); print(("OK   " if cond else "FALHA"), msg)
q = lambda sql, **p: database.session.execute(text(sql), p).scalar()

with app.app_context():
    m = database.session.get(Militar, 821)
    sp_nome = q("select nome from servidor_publico where id=821")
    checa(m.nome_completo == sp_nome, "nome vem da ficha do SIGA")
    m.celular = "92900000000"; m.email = "teste@unificacao.local"
    database.session.flush()
    checa(q("select telefone_celular from servidor_publico where id=821") == "92900000000",
          "atualização cadastral do SIGDP grava o celular na ficha do SIGA")
    checa(q("select email from servidor_publico where id=821") == "teste@unificacao.local", "e-mail idem")
    m.inativo = True; database.session.flush()
    checa(q("select ativo from servidor_publico where id=821") == 0, "inativar no SIGDP inativa a ficha do SIGA")
    m.inativo = False; database.session.flush()

    # dados pessoais que agora moram na servidor_publico (modelo do SIGA)
    from datetime import date
    m.estado_civil = 2; m.bigode = True; m.medida_calca = "44"; m.medida_cabeca = "57"
    m.medida_camisa = "G"; m.tipo_sanguineo = "O+"; m.altura = 1.8; m.local_nascimento = "Manaus"
    m.inclusao = date(2010, 5, 3); m.efetivo_servico = date(2010, 5, 3)
    database.session.flush()
    linha = database.session.execute(text(
        "select estado_civil, bigode, calca, `medida_cabeça`, camisa, tipo_sanguineo, altura, cidade_nascimento, "
        "date(data_inclusao), data_efetivo_servico from servidor_publico where id=821")).first()
    checa(tuple(linha[:8]) == ("CASADO (A)", "Sim", 44, 57.0, "G", "O+", 1.8, "Manaus"),
          f"estado civil, físicos e naturalidade gravados na servidor_publico: {tuple(linha[:8])}")
    checa(str(linha[8]) == "2010-05-03" and str(linha[9]) == "2010-05-03", "inclusão e efetivo serviço na servidor_publico")
    database.session.expire(m)
    checa(m.estado_civil == 2 and m.bigode is True and m.medida_calca == "44" and m.inclusao == date(2010, 5, 3),
          "SIGDP lê de volta no formato de sempre (id, booleano, texto, data)")
    m.inclusao = None; database.session.flush()
    checa(q("select date(data_inclusao) from servidor_publico where id=821") is not None,
          "inclusão vazia no SIGDP não apaga a do SIGA (é obrigatória lá)")
    checa(Militar.query.filter_by(cpf=m.cpf).count() == 1 and Militar.query.filter(Militar.cpf == m.cpf_siga).count() == 1,
          "busca por CPF funciona com e sem máscara")
    checa(m.localidade is not None and m.localidade.__tablename__ == "localidade",
          "localidade vem da tabela do SIGA")

    novo = Militar(nome_completo="NOVO PELO SIGDP", cpf="000.000.002-72", posto_grad_id=1, quadro_id=1,
                   nome_guerra="NOVO", inativo=False)
    database.session.add(novo); database.session.flush()
    checa(q("select cpf from servidor_publico where id=:i", i=novo.id) == "00000000272",
          f"militar criado no SIGDP nasce na ficha do SIGA (id {novo.id}, CPF só números)")
    checa(q("select posto_graduacao_id from militar where id=:i", i=novo.id) == 1, "posto gravado no militar do SIGA")
    checa(q("select count(*) from sigdp_militar where id=:i", i=novo.id) == 1, "e ganha a linha em sigdp_militar")
    checa(Militar.query.filter(Militar.inativo == False).filter(Militar.id == novo.id).count() == 1,
          "filtro por inativo funciona")
    try:
        database.session.delete(novo); database.session.flush(); checa(False, "exclusão de militar bloqueada")
    except RuntimeError:
        checa(True, "exclusão de militar bloqueada")
    database.session.rollback()
    p = Paf.query.first()
    checa(p.militar is not None and p.militar.id == p.militar_id, "PAF aponta para o militar certo")
print("TUDO OK" if ok else "HOUVE FALHA")
