"""Aponta os models do SIGDP para as tabelas do banco do SIGA (uma vez só).

- tabelas próprias do SIGDP: prefixo `sigdp_` (ex.: paf -> sigdp_paf);
  model sem `__tablename__` ganha o nome explícito (sigdp_ + nome padrão);
- FKs: militar -> servidor_publico (o militar é a ficha do SIGA),
  posto_grad -> posto_graduacao, user -> sigdp_user, obm/quadro ficam
  (são as tabelas do SIGA com o mesmo nome).

Idempotente: rodar de novo não prefixa duas vezes.
Uso: python unificacao/renomear_tabelas.py [src/models.py]
"""
import re
import sys

CAMINHO = sys.argv[1] if len(sys.argv) > 1 else "src/models.py"
DO_SIGA = {"obm", "quadro", "posto_grad", "posto_graduacao", "militar", "user", "usuario",
           "servidor_publico"}
FK_DESTINO = {
    "militar": "servidor_publico",
    "posto_grad": "posto_graduacao",
    "user": "sigdp_user",
    "obm": "obm",
    "quadro": "quadro",
    "usuario": "usuario",
    "servidor_publico": "servidor_publico",
    "posto_graduacao": "posto_graduacao",
}

s = open(CAMINHO, encoding="utf-8").read()


def tabela(m):
    nome = m.group(2)
    if nome in DO_SIGA or nome.startswith("sigdp_"):
        return m.group(0)
    return f"__tablename__ = {m.group(1)}sigdp_{nome}{m.group(1)}"


s = re.sub(r"__tablename__\s*=\s*(['\"])([a-z_0-9]+)\1", tabela, s)


def snake(nome):
    # mesma regra do Flask-SQLAlchemy para o nome padrão da tabela
    return re.sub(r"((?<=[a-z0-9])[A-Z]|(?!^)[A-Z](?=[a-z]))", r"_\1", nome).lower()


def sem_nome(m):
    corpo = s[m.end():]
    proxima = corpo.find("\nclass ")
    bloco = corpo if proxima < 0 else corpo[:proxima]
    if "__tablename__" in bloco or "__table__" in bloco:
        return m.group(0)
    return m.group(0) + f'    __tablename__ = "sigdp_{snake(m.group(1))}"\n'


s = re.sub(r"class (\w+)\(database\.Model[^)]*\):\n", sem_nome, s)


def fk(m):
    aspas, nome, coluna = m.group(2), m.group(3), m.group(4)
    if nome.startswith("sigdp_"):
        return m.group(0)
    novo = FK_DESTINO.get(nome, "sigdp_" + nome)
    return f"{m.group(1)}{aspas}{novo}.{coluna}{aspas}"


s = re.sub(r"(ForeignKey\(\s*)(['\"])([a-z_0-9]+)\.([a-z_0-9]+)\2", fk, s)
open(CAMINHO, "w", encoding="utf-8", newline="\n").write(s)
print("ok")
